"""The requests the old per-provider clients sent, now sent by PydanticAIClient (ADR 0005).

Each test names the model the way an operator's config does, lets the client
send it through a mock transport, and checks the fields that steer the model
against what 'llm/openai.py' and 'llm/anthropic.py' sent before they were removed.
"""

import json

import httpx
import httpx2
import pytest
from pydantic_ai.exceptions import ModelEmptyResponseError

from testbench_ai_service.llm.base import LLMProvider, RoutingFamily
from testbench_ai_service.llm.pydantic_ai import PydanticAIClient
from testbench_ai_service.models.prompt import Message

MESSAGES = [
    Message(role="system", content="You review tests."),
    Message(role="user", content="Review this."),
]

OPENAI_RESPONSE = {
    "id": "resp_1",
    "object": "response",
    "created_at": 0,
    "model": "m",
    "status": "completed",
    "output": [
        {
            "type": "message",
            "id": "msg_1",
            "status": "completed",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "ok", "annotations": []}],
        }
    ],
    "usage": {
        "input_tokens": 3,
        "output_tokens": 2,
        "total_tokens": 5,
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens_details": {"reasoning_tokens": 1},
    },
    "parallel_tool_calls": True,
    "tool_choice": "auto",
    "tools": [],
}

ANTHROPIC_RESPONSE = {
    "id": "msg_1",
    "type": "message",
    "role": "assistant",
    "model": "m",
    "content": [{"type": "text", "text": "ok"}],
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "usage": {"input_tokens": 3, "output_tokens": 2},
}


class Recorder:
    """A mock transport that answers like the API and keeps each request body."""

    def __init__(self, response: dict, http=httpx):
        self.response = response
        self.http = http
        self.bodies: list[dict] = []
        self.urls: list[str] = []

    def http_client(self):
        """An HTTP client of the library the SDK expects: 'httpx', or 'httpx2' for Anthropic."""
        return self.http.AsyncClient(transport=self.http.MockTransport(self._handle))

    def _handle(self, request):
        self.bodies.append(json.loads(request.content))
        self.urls.append(str(request.url))
        return self.http.Response(200, json=self.response)

    @property
    def body(self) -> dict:
        return self.bodies[-1]


@pytest.fixture
def openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    return Recorder(OPENAI_RESPONSE)


@pytest.fixture
def azure(monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "azure-test")
    return Recorder(OPENAI_RESPONSE)


@pytest.fixture
def anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    return Recorder(ANTHROPIC_RESPONSE, http=httpx2)


def client(recorder: Recorder, provider: LLMProvider, prefix: str, **kwargs) -> PydanticAIClient:
    providers = {prefix: {"http_client": recorder.http_client()}}
    if prefix == "azure-responses":
        providers[prefix].update(azure_endpoint="https://x.openai.azure.com", api_version="v1")
    return PydanticAIClient(provider=provider, providers=providers, **kwargs)


class TestOpenAI:
    async def test_chat_model(self, openai):
        text = await client(openai, LLMProvider.OPENAI, "openai").query_llm("gpt-4o", MESSAGES)

        assert text == "ok"
        assert openai.body["model"] == "gpt-4o"
        assert openai.body["temperature"] == 0
        assert openai.body["store"] is False
        assert "reasoning" not in openai.body
        assert openai.urls[-1].endswith("/responses")

    async def test_reasoning_model(self, openai):
        await client(openai, LLMProvider.OPENAI, "openai").query_llm("gpt-5", MESSAGES)

        assert openai.body["reasoning"]["effort"] == "medium"
        assert openai.body["store"] is False
        assert openai.body.get("temperature", 1) == 1

    async def test_unknown_model_gets_no_defaults(self, openai):
        await client(openai, LLMProvider.OPENAI, "openai").query_llm("gpt-9-preview", MESSAGES)

        assert "temperature" not in openai.body
        assert "reasoning" not in openai.body

    async def test_extra_models_family_gives_the_defaults(self, openai):
        families = {"gpt-9-preview": RoutingFamily.REASONING}
        c = client(openai, LLMProvider.OPENAI, "openai", families=families)

        await c.query_llm("gpt-9-preview", MESSAGES)

        assert openai.body["reasoning"]["effort"] == "medium"

    async def test_settings_change_the_effort(self, openai):
        c = client(openai, LLMProvider.OPENAI, "openai", settings={"thinking": "high"})

        await c.query_llm("gpt-5", MESSAGES)

        assert openai.body["reasoning"]["effort"] == "high"

    async def test_prefixed_model_gets_the_same_defaults(self, openai):
        c = client(openai, LLMProvider.PYDANTIC_AI, "openai")

        await c.query_llm("openai:gpt-4o", MESSAGES)

        assert openai.body["temperature"] == 0

    async def test_usage_is_reported(self, openai):
        result = await client(openai, LLMProvider.OPENAI, "openai").query_llm_with_usage(
            "gpt-5", MESSAGES
        )

        assert result.usage is not None
        assert (result.usage.input_tokens, result.usage.output_tokens) == (3, 2)
        assert result.usage.reasoning_tokens == 1


class TestAzure:
    async def test_mapped_deployment_gets_the_canonical_models_request(self, azure):
        c = client(
            azure,
            LLMProvider.AZURE_OPENAI,
            "azure-responses",
            deployment_mapping={"prod-reasoner": "gpt-5"},
        )

        await c.query_llm("prod-reasoner", MESSAGES)

        assert azure.body["model"] == "prod-reasoner"
        assert azure.body["reasoning"]["effort"] == "medium"
        assert azure.body["store"] is False
        assert azure.urls[-1].startswith("https://x.openai.azure.com/openai/")
        assert azure.urls[-1].split("?")[0].endswith("/responses")

    async def test_chat_model_by_name(self, azure):
        c = client(azure, LLMProvider.AZURE_OPENAI, "azure-responses")

        await c.query_llm("gpt-4o", MESSAGES)

        assert azure.body["temperature"] == 0
        assert azure.body["store"] is False


class TestAnthropic:
    async def test_budget_thinking_model(self, anthropic):
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic")

        await c.query_llm("claude-sonnet-4-5", MESSAGES)

        assert anthropic.body["thinking"] == {"type": "enabled", "budget_tokens": 4096}
        assert anthropic.body["max_tokens"] == 8192
        assert "temperature" not in anthropic.body

    async def test_adaptive_thinking_model(self, anthropic):
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic")

        await c.query_llm("claude-sonnet-4-6", MESSAGES)

        assert anthropic.body["thinking"] == {"type": "adaptive"}
        assert anthropic.body["output_config"]["effort"] == "high"
        assert anthropic.body["max_tokens"] == 16000
        assert "temperature" not in anthropic.body

    async def test_unknown_model(self, anthropic):
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic")

        await c.query_llm("claude-3-haiku-20240307", MESSAGES)

        assert anthropic.body["max_tokens"] == 4096
        assert "thinking" not in anthropic.body

    async def test_system_prompt_is_sent_as_system(self, anthropic):
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic")

        await c.query_llm("claude-sonnet-4-6", MESSAGES)

        system = anthropic.body["system"]
        text = system if isinstance(system, str) else " ".join(b["text"] for b in system)
        assert "You review tests." in text
        assert [m["role"] for m in anthropic.body["messages"]] == ["user"]

    async def test_thinking_level_picks_the_budget(self, anthropic):
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic", settings={"thinking": "low"})

        await c.query_llm("claude-sonnet-4-5", MESSAGES)

        assert anthropic.body["thinking"] == {"type": "enabled", "budget_tokens": 2048}

    async def test_model_settings_win_over_settings(self, anthropic):
        c = client(
            anthropic,
            LLMProvider.ANTHROPIC,
            "anthropic",
            settings={"max_tokens": 10000},
            model_settings={"claude-sonnet-4-6": {"max_tokens": 12000}},
        )

        await c.query_llm("claude-sonnet-4-6", MESSAGES)

        assert anthropic.body["max_tokens"] == 12000


async def test_empty_answer_is_an_error(openai):
    openai.response = {**OPENAI_RESPONSE, "output": []}

    # pydantic-ai refuses an answer without content itself; the client refuses empty text.
    with pytest.raises((RuntimeError, ModelEmptyResponseError)):
        await client(openai, LLMProvider.OPENAI, "openai").query_llm("gpt-4o", MESSAGES)


class TestExtraModelsOnAzure:
    """'extra_models' may name the deployment or the canonical model it stands for."""

    async def test_entry_for_the_deployment(self, azure):
        c = client(
            azure,
            LLMProvider.AZURE_OPENAI,
            "azure-responses",
            families={"prod-new": RoutingFamily.REASONING},
            deployment_mapping={"prod-new": "gpt-9"},
        )

        await c.query_llm("prod-new", MESSAGES)

        assert c.model_family("prod-new") is RoutingFamily.REASONING

    async def test_entry_for_the_canonical_model(self, azure):
        c = client(
            azure,
            LLMProvider.AZURE_OPENAI,
            "azure-responses",
            families={"gpt-9": RoutingFamily.CHAT},
            deployment_mapping={"prod-new": "gpt-9"},
        )

        await c.query_llm("prod-new", MESSAGES)

        assert azure.body["temperature"] == 0


class TestUsage:
    async def test_anthropic_cache_tokens_count_as_input(self, anthropic):
        anthropic.response = {
            **ANTHROPIC_RESPONSE,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 50,
                "cache_creation_input_tokens": 100,
                "cache_read_input_tokens": 1000,
            },
        }
        c = client(anthropic, LLMProvider.ANTHROPIC, "anthropic")

        result = await c.query_llm_with_usage("claude-sonnet-4-6", MESSAGES)

        assert result.usage is not None
        assert result.usage.input_tokens == 1110
        assert result.usage.output_tokens == 50

    async def test_openai_without_usage_reports_none(self, openai):
        openai.response = {key: value for key, value in OPENAI_RESPONSE.items() if key != "usage"}

        result = await client(openai, LLMProvider.OPENAI, "openai").query_llm_with_usage(
            "gpt-4o", MESSAGES
        )

        assert result.usage is None

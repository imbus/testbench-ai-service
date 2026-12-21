import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from openai import AsyncAzureOpenAI
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelHTTPError, UserError
from pydantic_ai.messages import ModelResponse, SystemPromptPart, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage

from testbench_ai_service.llm import pydantic_ai as pai_module
from testbench_ai_service.llm.base import AzureAuthMethod, LLMResult, TokenUsage, spent_usage
from testbench_ai_service.llm.job_log import JobLoggingClient
from testbench_ai_service.llm.pydantic_ai import (
    MissingAPIKeyError,
    PydanticAIClient,
    api_key_env_stem,
    provider_auth_method,
)
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.usage import UsageRecordingClient, UsageStore
from testbench_ai_service.utils.structured_output import StructuredOutputError, query_structured

_KEY_VARS = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "OLLAMA_API_KEY",
    "CAR_CONFIGURATOR_OPENAI_API_KEY",
    "CAR_CONFIGURATOR_ANTHROPIC_API_KEY",
    "CAR_CONFIGURATOR_AZURE_OPENAI_API_KEY",
    "CAR_CONFIGURATOR_OLLAMA_API_KEY",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in _KEY_VARS:
        monkeypatch.delenv(name, raising=False)


class TestApiKeyEnvStem:
    @pytest.mark.parametrize(
        ("prefix", "stem"),
        [
            ("openai", "OPENAI"),
            ("openai-chat", "OPENAI"),
            ("openai-responses", "OPENAI"),
            ("anthropic", "ANTHROPIC"),
            ("azure", "AZURE_OPENAI"),
            ("ollama", "OLLAMA"),
            ("groq", "GROQ"),
        ],
    )
    def test_prefix_maps_to_the_service_behind_it(self, prefix, stem):
        assert api_key_env_stem(prefix) == stem


class TestApiKeyLookup:
    def test_global_key_is_used_without_project(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "global")

        assert PydanticAIClient().provider_args("openai") == {"api_key": "global"}

    def test_project_key_takes_precedence(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "global")
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "project")

        client = PydanticAIClient(project_name="Car Configurator")

        assert client.provider_args("openai") == {"api_key": "project"}

    def test_missing_project_key_falls_back_per_provider(self, monkeypatch):
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "project-openai")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "global-anthropic")

        client = PydanticAIClient(project_name="Car Configurator")

        assert client.provider_args("openai") == {"api_key": "project-openai"}
        assert client.provider_args("anthropic") == {"api_key": "global-anthropic"}

    @pytest.mark.parametrize("prefix", ["openai", "openai-chat", "openai-responses"])
    def test_all_openai_prefixes_share_one_key(self, monkeypatch, prefix):
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "project")

        client = PydanticAIClient(project_name="Car Configurator")

        assert client.provider_args(prefix) == {"api_key": "project"}

    def test_azure_uses_the_existing_azure_openai_name(self, monkeypatch):
        monkeypatch.setenv("CAR_CONFIGURATOR_AZURE_OPENAI_API_KEY", "azure-project")
        client = PydanticAIClient(
            providers={"azure": {"azure_endpoint": "https://x.openai.azure.com"}},
            project_name="Car Configurator",
        )

        assert client.provider_args("azure") == {
            "azure_endpoint": "https://x.openai.azure.com",
            "api_key": "azure-project",
        }

    def test_key_of_one_provider_never_reaches_another(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "openai-only")
        client = PydanticAIClient(providers={"ollama": {"base_url": "http://localhost:11434/v1"}})

        assert client.provider_args("ollama") == {"base_url": "http://localhost:11434/v1"}

    def test_env_names_are_listed_project_first(self):
        client = PydanticAIClient(project_name="Car Configurator")

        assert client.api_key_env_names("openai-chat") == [
            "CAR_CONFIGURATOR_OPENAI_API_KEY",
            "OPENAI_API_KEY",
        ]


class TestConfigApiKeyIsIgnored:
    def test_api_key_in_config_is_dropped_with_one_warning(self, caplog):
        with caplog.at_level("WARNING", logger="testbench_ai_service"):
            client = PydanticAIClient(
                providers={"openai": {"api_key": "sk-from-config", "base_url": "https://gw"}}
            )
            client.with_request_config(model="openai:gpt-4o")

        assert client.providers == {"openai": {"base_url": "https://gw"}}
        warnings = [r.getMessage() for r in caplog.records if "api_key" in r.getMessage()]
        assert len(warnings) == 1
        assert "OPENAI_API_KEY" in warnings[0]
        assert "sk-from-config" not in warnings[0]

    def test_env_key_is_used_instead_of_config_key(self, monkeypatch):
        monkeypatch.setenv("OPENAI_API_KEY", "from-env")
        client = PydanticAIClient(providers={"openai": {"api_key": "from-config"}})

        assert client.provider_args("openai") == {"api_key": "from-env"}


class TestMissingApiKey:
    def test_missing_key_names_the_env_vars_to_set(self):
        client = PydanticAIClient(project_name="Car Configurator")

        with pytest.raises(MissingAPIKeyError) as excinfo:
            client.get_model("openai:gpt-4o")

        assert str(excinfo.value) == (
            "No API key found for provider 'openai'. Please set the environment variable "
            "'CAR_CONFIGURATOR_OPENAI_API_KEY' or 'OPENAI_API_KEY'."
        )

    def test_missing_azure_key_names_azure_openai_vars(self):
        client = PydanticAIClient(
            providers={
                "azure": {
                    "azure_endpoint": "https://x.openai.azure.com",
                    "api_version": "2024-10-21",
                }
            }
        )

        with pytest.raises(MissingAPIKeyError, match="'AZURE_OPENAI_API_KEY'"):
            client.get_model("azure:gpt-4o-prod")

    def test_provider_without_key_requirement_works_without_key(self):
        client = PydanticAIClient(providers={"ollama": {"base_url": "http://localhost:11434/v1"}})

        client.get_model("ollama:qwen3")

    def test_other_provider_errors_are_not_reported_as_missing_key(self, monkeypatch):
        monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)

        with pytest.raises(UserError, match="OLLAMA_BASE_URL") as excinfo:
            PydanticAIClient().get_model("ollama:qwen3")

        assert not isinstance(excinfo.value, MissingAPIKeyError)


class TestRequestCopies:
    def test_copy_shares_providers_but_not_settings(self):
        base = PydanticAIClient(model="ollama:qwen3", settings={"temperature": 0})

        derived = base.with_request_config(model="openai:gpt-4o", settings={"temperature": 1})

        assert derived._provider_cache is base._provider_cache
        assert derived.model == "openai:gpt-4o"
        assert derived.settings == {"temperature": 1}
        assert base.model == "ollama:qwen3"
        assert base.settings == {"temperature": 0}


class Review(BaseModel):
    verdict: str
    score: int


MESSAGES = [
    Message(role="system", content="You review tests."),
    Message(role="user", content="Review this."),
]
VALID = {"verdict": "ok", "score": 3}
INVALID = {"verdict": "ok", "score": "high"}


class TestQueryStructured:
    @pytest.fixture
    def scripted(self, monkeypatch):
        """Return a client whose model gives the scripted answers, and its recorded calls."""

        def build(*answers, settings=None, profile=None):
            client = PydanticAIClient(settings=settings)
            calls = []
            remaining = iter(answers)

            def respond(messages, info):
                calls.append((list(messages), info))
                answer = next(remaining)
                if isinstance(answer, Exception):
                    raise answer
                if isinstance(answer, str):
                    return ModelResponse(parts=[TextPart(answer)])
                return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, answer)])

            model = FunctionModel(respond, profile=profile)
            monkeypatch.setattr(client, "get_model", lambda _model=None: model)
            return client, calls

        return build

    async def test_returns_validated_model(self, scripted):
        client, calls = scripted(VALID)

        result = await client.query_structured("x:y", MESSAGES, Review)

        assert result == Review(verdict="ok", score=3)
        messages, info = calls[0]
        assert isinstance(messages[0].parts[0], SystemPromptPart)
        assert [part.content for part in messages[0].parts] == ["You review tests.", "Review this."]
        assert set(info.output_tools[0].parameters_json_schema["properties"]) == {
            "verdict",
            "score",
        }

    async def test_native_json_schema_is_used_where_the_model_prefers_it(self, scripted):
        profile = ModelProfile(
            supports_json_schema_output=True, default_structured_output_mode="native"
        )
        client, calls = scripted('{"verdict": "ok", "score": 3}', profile=profile)

        result = await client.query_structured("x:y", MESSAGES, Review)

        assert result == Review(verdict="ok", score=3)
        assert calls[0][1].output_tools == []

    async def test_invalid_answer_is_corrected_once(self, scripted):
        client, calls = scripted(INVALID, VALID)

        result = await client.query_structured("x:y", MESSAGES, Review)

        assert result.score == 3
        assert len(calls) == 2
        assert "score" in str(calls[1][0][-1])

    async def test_still_invalid_answer_raises(self, scripted):
        client, calls = scripted(INVALID, INVALID)

        with pytest.raises(
            StructuredOutputError, match="'x:y' returned no valid Review"
        ) as excinfo:
            await client.query_structured("x:y", MESSAGES, Review)

        assert len(calls) == 2
        assert json.loads(excinfo.value.raw_response) == INVALID

    async def test_output_retries_can_be_disabled(self, scripted):
        client, calls = scripted(INVALID)

        with pytest.raises(StructuredOutputError):
            await client.query_structured("x:y", MESSAGES, Review, output_retries=0)

        assert len(calls) == 1

    async def test_api_errors_are_passed_through(self, scripted):
        client, _ = scripted(ModelHTTPError(status_code=500, model_name="y"))

        with pytest.raises(ModelHTTPError):
            await client.query_structured("x:y", MESSAGES, Review)

    async def test_call_settings_override_client_settings(self, scripted):
        client, calls = scripted(VALID, settings={"temperature": 0, "max_tokens": 100})

        await client.query_structured("x:y", MESSAGES, Review, temperature=1, deployment_mapping={})

        assert calls[0][1].model_settings == {"temperature": 1, "max_tokens": 100}
        assert client.settings == {"temperature": 0, "max_tokens": 100}

    @pytest.mark.parametrize("messages", [[], [Message(role="assistant", content="Hi")]])
    async def test_prompt_must_not_end_with_an_assistant_message(self, scripted, messages):
        client, calls = scripted(VALID)

        with pytest.raises(ValueError, match="last message"):
            await client.query_structured("x:y", messages, Review)

        assert calls == []


async def test_query_llm_with_usage_reports_the_tokens(monkeypatch):
    client = PydanticAIClient()
    usage = RequestUsage(input_tokens=7, output_tokens=5, details={"reasoning_tokens": 2})
    model = FunctionModel(lambda _m, _i: ModelResponse(parts=[TextPart("Hi")], usage=usage))
    monkeypatch.setattr(client, "get_model", lambda _model=None: model)

    result = await client.query_llm_with_usage("x:y", MESSAGES)

    assert result == LLMResult(
        text="Hi", usage=TokenUsage(input_tokens=7, output_tokens=5, reasoning_tokens=2)
    )


class TestStructuredResult:
    """What the wrappers and the agents' last prompt step see of a structured query."""

    @pytest.fixture
    def scripted(self, monkeypatch):
        def build(*parts):
            client = PydanticAIClient()
            remaining = iter(parts)

            def respond(_messages, info):
                part = next(remaining)
                if isinstance(part, Exception):
                    raise part
                if not isinstance(part, TextPart):
                    part = ToolCallPart(info.output_tools[0].name, part)
                return ModelResponse(
                    parts=[part], usage=RequestUsage(input_tokens=10, output_tokens=2)
                )

            monkeypatch.setattr(client, "get_model", lambda _model=None: FunctionModel(respond))
            return client

        return build

    async def test_usage_sums_all_requests(self, scripted):
        client = scripted(INVALID, VALID)

        result = await client.query_structured_with_usage("x:y", MESSAGES, Review)

        assert (result.output.score, result.requests) == (3, 2)
        assert result.usage == TokenUsage(input_tokens=20, output_tokens=4)

    async def test_failure_carries_the_spent_tokens(self, scripted):
        client = scripted(INVALID, INVALID)

        with pytest.raises(StructuredOutputError) as excinfo:
            await client.query_structured_with_usage("x:y", MESSAGES, Review)

        assert spent_usage(excinfo.value) == TokenUsage(input_tokens=20, output_tokens=4)

    async def test_json_as_text_is_accepted_from_a_model_that_never_calls_the_tool(self, scripted):
        text = TextPart(f"```json\n{json.dumps(VALID)}\n```")
        client = scripted(text, text)

        assert (await client.query_structured("x:y", MESSAGES, Review)).score == 3

    async def test_the_agents_wrappers_pass_it_through_and_count_it(self, scripted, tmp_path):
        store = UsageStore(tmp_path / "usage.sqlite")
        inner = UsageRecordingClient(scripted(VALID, INVALID, INVALID), store, "pydantic_ai")
        client = JobLoggingClient(inner)

        assert (await query_structured(client, "x:y", MESSAGES, Review)).score == 3
        with pytest.raises(StructuredOutputError):
            await query_structured(client, "x:y", MESSAGES, Review)

        [row] = store.totals()
        assert (row.calls, row.input_tokens, row.output_tokens) == (2, 30, 6)

    async def test_tokens_count_when_the_correction_request_fails(self, scripted, tmp_path):
        store = UsageStore(tmp_path / "usage.sqlite")
        error = ModelHTTPError(status_code=500, model_name="y")
        client = UsageRecordingClient(scripted(INVALID, error), store, "pydantic_ai")

        with pytest.raises(ModelHTTPError):
            await query_structured(client, "x:y", MESSAGES, Review)

        [row] = store.totals()
        assert (row.calls, row.input_tokens, row.output_tokens) == (1, 10, 2)

    async def test_a_failed_first_request_is_not_counted(self, scripted, tmp_path):
        store = UsageStore(tmp_path / "usage.sqlite")
        error = ModelHTTPError(status_code=500, model_name="y")
        client = UsageRecordingClient(scripted(error), store, "pydantic_ai")

        with pytest.raises(ModelHTTPError):
            await query_structured(client, "x:y", MESSAGES, Review)

        assert store.totals() == []


@pytest.mark.parametrize("key", ["reasoning_tokens", "thoughts_tokens", "thinking_tokens"])
def test_reasoning_tokens_are_read_under_every_provider_name(key):
    usage = RequestUsage(input_tokens=7, output_tokens=5, details={key: 2})

    assert PydanticAIClient._token_usage(usage).reasoning_tokens == 2


_ENTRA_VARS = [
    f"{prefix}AZURE_{name}"
    for prefix in ("", "CAR_CONFIGURATOR_")
    for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET")
]
_AZURE_ENTRA = {
    "azure": {
        "azure_endpoint": "https://x.openai.azure.com",
        "api_version": "2024-10-21",
        "auth_method": "entra_id",
    }
}


def _set_entra(monkeypatch, prefix="", tenant="tenant-g"):
    monkeypatch.setenv(f"{prefix}AZURE_TENANT_ID", tenant)
    monkeypatch.setenv(f"{prefix}AZURE_CLIENT_ID", "client")
    monkeypatch.setenv(f"{prefix}AZURE_CLIENT_SECRET", "secret")


class TestProviderAuthMethod:
    def test_defaults_to_api_key(self):
        assert provider_auth_method(None, "azure") == AzureAuthMethod.API_KEY
        assert provider_auth_method({"azure": {}}, "azure") == AzureAuthMethod.API_KEY

    def test_entra_id_for_azure(self):
        assert provider_auth_method(_AZURE_ENTRA, "azure") == AzureAuthMethod.ENTRA_ID

    def test_entra_id_is_refused_for_other_providers(self):
        with pytest.raises(ValueError, match="not supported for provider 'openai'"):
            provider_auth_method({"openai": {"auth_method": "entra_id"}}, "openai")

    def test_unknown_method_names_the_allowed_ones(self):
        with pytest.raises(ValueError, match="'api_key', 'entra_id'"):
            provider_auth_method({"azure": {"auth_method": "oauth"}}, "azure")


class TestEntraId:
    @pytest.fixture(autouse=True)
    def _clean_entra_env(self, monkeypatch):
        for name in _ENTRA_VARS:
            monkeypatch.delenv(name, raising=False)

    @pytest.fixture
    def token_calls(self, monkeypatch):
        """Record which service principal each provider was built for."""
        calls = []

        def fake_create_token_provider(credentials):
            credential = MagicMock()
            credential.close = AsyncMock()
            calls.append((credentials, credential))
            return credential, AsyncMock(return_value="entra-token")

        monkeypatch.setattr(pai_module, "create_token_provider", fake_create_token_provider)
        return calls

    def test_azure_client_uses_the_token_provider_not_a_key(self, monkeypatch, token_calls):
        _set_entra(monkeypatch)
        monkeypatch.setenv("AZURE_OPENAI_API_KEY", "must-not-be-used")
        client = PydanticAIClient(providers=_AZURE_ENTRA)

        model = client.get_model("azure:gpt-4o-prod")

        openai_client = model.client
        assert isinstance(openai_client, AsyncAzureOpenAI)
        assert openai_client._azure_ad_token_provider is not None
        assert openai_client.api_key != "must-not-be-used"
        assert str(openai_client.base_url).startswith("https://x.openai.azure.com/openai")
        assert token_calls[0][0].tenant_id == "tenant-g"

    async def test_requests_send_the_entra_token(self, monkeypatch):
        _set_entra(monkeypatch)
        client = PydanticAIClient(providers=_AZURE_ENTRA)
        sent = {}

        def handler(request: httpx.Request) -> httpx.Response:
            sent["auth"] = request.headers.get("Authorization")
            return httpx.Response(
                200,
                json={
                    "id": "1",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "gpt-4o",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": "hi"},
                        }
                    ],
                },
            )

        def fake_create_token_provider(credentials):
            credential = MagicMock()
            credential.close = AsyncMock()
            return credential, AsyncMock(return_value="entra-token")

        monkeypatch.setattr(pai_module, "create_token_provider", fake_create_token_provider)

        def with_transport(**kwargs):
            http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
            return AsyncAzureOpenAI(**kwargs, http_client=http_client)

        # The client imports AsyncAzureOpenAI from 'openai' when it builds the provider.
        monkeypatch.setattr("openai.AsyncAzureOpenAI", with_transport)

        text = await client.query_llm("azure:gpt-4o-prod", [Message(role="user", content="Hi")])

        assert text == "hi"
        assert sent["auth"] == "Bearer entra-token"
        await client.close()

    def test_project_principal_takes_precedence(self, monkeypatch, token_calls):
        _set_entra(monkeypatch)
        _set_entra(monkeypatch, "CAR_CONFIGURATOR_", tenant="tenant-p")

        PydanticAIClient(providers=_AZURE_ENTRA, project_name="Car Configurator").get_model(
            "azure:gpt-4o-prod"
        )

        assert token_calls[0][0].tenant_id == "tenant-p"

    def test_project_without_principal_uses_the_global_one(self, monkeypatch, token_calls):
        _set_entra(monkeypatch)

        PydanticAIClient(providers=_AZURE_ENTRA, project_name="Car Configurator").get_model(
            "azure:gpt-4o-prod"
        )

        assert token_calls[0][0].tenant_id == "tenant-g"

    def test_missing_principal_names_the_env_vars(self, token_calls):
        client = PydanticAIClient(providers=_AZURE_ENTRA)

        with pytest.raises(ValueError, match="AZURE_TENANT_ID"):
            client.get_model("azure:gpt-4o-prod")

    def test_provider_is_built_once_and_shared_with_copies(self, monkeypatch, token_calls):
        _set_entra(monkeypatch)
        base = PydanticAIClient(providers=_AZURE_ENTRA)

        base.get_model("azure:a")
        base.with_request_config(model="azure:b").get_model("azure:b")

        assert len(token_calls) == 1

    async def test_close_closes_client_and_credential(self, monkeypatch, token_calls):
        _set_entra(monkeypatch)
        base = PydanticAIClient(providers=_AZURE_ENTRA)
        openai_client = base.with_request_config(model="azure:a").get_model().client

        await base.close()

        token_calls[0][1].close.assert_awaited_once()
        assert openai_client.is_closed()

    def test_other_providers_keep_their_api_keys(self, monkeypatch, token_calls):
        monkeypatch.setenv("OPENAI_API_KEY", "sk-openai")
        client = PydanticAIClient(providers=_AZURE_ENTRA)

        assert client.provider_args("openai") == {"api_key": "sk-openai"}
        assert "auth_method" not in client.provider_args("azure")
        assert token_calls == []


def test_pydantic_ai_shows_no_banner_and_checks_for_no_updates():
    """A console-started service must not log a banner or call info.pydantic.dev."""
    import pydantic_ai  # noqa: PLC0415

    from testbench_ai_service.llm import pydantic_ai as _client  # noqa: F401, PLC0415

    assert pydantic_ai.BANNER_ENABLED is False

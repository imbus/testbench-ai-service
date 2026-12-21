"""A prompt step with tools runs as a tool loop (ADR 0006)."""

import logging
import re
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.usage import RequestUsage

from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.llm.base import (
    LLMProvider,
    NoLLMClient,
    TokenUsage,
    ToolLimits,
    ToolLoopLimitError,
    ToolLoopResult,
    ToolsNotSupportedError,
    spent_usage,
)
from testbench_ai_service.llm.job_log import JobLoggingClient
from testbench_ai_service.llm.pydantic_ai import PydanticAIClient
from testbench_ai_service.models.agent import ExecutionContext
from testbench_ai_service.models.config import (
    LLMConfig,
    McpServerConfig,
    PromptConfig,
    ToolSettings,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.tools import run as run_module
from testbench_ai_service.tools import testbench as tb_tools
from testbench_ai_service.tools import toolsets as toolsets_module
from testbench_ai_service.tools.run import ToolItem, ToolRun, step_tools, tool_item, tool_run
from testbench_ai_service.tools.toolsets import cut, mcp_token, mcp_toolset
from testbench_ai_service.usage import UsageRecordingClient
from tests.unit.tools.test_testbench_tools import _details

MESSAGES = [Message(role="system", content="Review."), Message(role="user", content="TCS 77")]
OWN = ToolItem(test_case_set_key="77", test_case_set_uid="P-TC-77")
USAGE = RequestUsage(input_tokens=10, output_tokens=2)


def _context(**tools) -> ExecutionContext:
    return ExecutionContext(
        agent_key="test_case_set_reviewer",
        user_key="U1",
        project_key="P1",
        project_name="Car Configurator",
        tov_key="T1",
        language=LanguageOption.ENGLISH,
        llm_config=LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o"),
        prompt_config=PromptConfig(file="prompts/test.yaml"),
        templates_dir="templates",
        tools=ToolSettings(**tools),
    )


@pytest.fixture
def job(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite")
    store.create(
        "j1",
        agent_key="a",
        user_key="me",
        project_key="7",
        project_name="P",
        root_key="R",
        item_ids=[],
        warnings=[],
    )
    return JobHandle("j1", store)


@pytest.fixture(autouse=True)
def testbench(monkeypatch):
    asked = []

    def details(_conn, _project, key):
        asked.append(key)
        return _details(key)

    monkeypatch.setattr(tb_tools, "get_test_case_set_details", details)
    return asked


def _reading_model(reads: int = 1, answer: str = "Looks fine.") -> FunctionModel:
    """Calls read_test_case_set *reads* times, then answers."""

    def respond(messages, info: AgentInfo) -> ModelResponse:
        done = sum(
            isinstance(part, ToolReturnPart) for message in messages for part in message.parts
        )
        if done < reads:
            call = ToolCallPart("read_test_case_set", {"key": str(78 + done)})
            return ModelResponse(parts=[call], usage=USAGE)
        return ModelResponse(parts=[TextPart(answer)], usage=USAGE)

    return FunctionModel(respond)


def _client(monkeypatch, model) -> PydanticAIClient:
    client = PydanticAIClient()
    monkeypatch.setattr(client, "get_model", lambda _model=None: model)
    return client


def _tools(**settings):
    context = _context(**({"tools": ["read_test_case_set"]} | settings))
    with tool_run(ToolRun(context=context, conn=MagicMock())), tool_item(OWN):
        return step_tools(["read_test_case_set"])


async def _loop(client, tools, **kwargs):
    return await client.run_tool_loop(
        "x:y",
        MESSAGES,
        toolsets=tools.toolsets,
        deps=tools.deps,
        limits=tools.limits,
        **kwargs,
    )


class TestRunToolLoop:
    async def test_the_model_reads_with_a_tool_and_answers(self, monkeypatch, testbench):
        client = _client(monkeypatch, _reading_model(reads=2))

        result = await _loop(client, _tools())

        assert result.output == "Looks fine."
        assert testbench == ["78", "79"]
        assert (result.requests, result.tool_calls) == (3, 2)
        assert result.tools_called == ("read_test_case_set", "read_test_case_set")
        assert result.usage == TokenUsage(input_tokens=30, output_tokens=6)

    async def test_the_model_sees_only_the_tools_of_the_step(self, monkeypatch):
        seen = []

        def respond(_messages, info: AgentInfo) -> ModelResponse:
            seen.extend(tool.name for tool in info.function_tools)
            return ModelResponse(parts=[TextPart("ok")])

        await _loop(_client(monkeypatch, FunctionModel(respond)), _tools())

        assert seen == ["read_test_case_set"]

    async def test_a_model_without_native_output_answers_with_an_output_tool(self, monkeypatch):
        class Review(BaseModel):
            score: int

        def respond(messages, info: AgentInfo) -> ModelResponse:
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("read_test_case_set", {})])
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"score": 4})])

        model = FunctionModel(respond, profile=ModelProfile(supports_json_schema_output=False))
        result = await _loop(_client(monkeypatch, model), _tools(), output_type=Review)

        assert result.output == Review(score=4)
        # The agent's own output tool is not a tool the model called for context.
        assert result.tools_called == ("read_test_case_set",)

    async def test_a_model_with_native_output_answers_in_json_not_with_an_output_tool(
        self, monkeypatch
    ):
        # gpt-5.5 with reasoning mostly hung when it had to call an output tool after a
        # tool result; the answer's schema as the response format came back every time.
        class Review(BaseModel):
            score: int

        def respond(messages, info: AgentInfo) -> ModelResponse:
            assert info.output_tools == []
            assert info.model_request_parameters.output_mode == "native"
            if len(messages) == 1:
                return ModelResponse(parts=[ToolCallPart("read_test_case_set", {})])
            return ModelResponse(parts=[TextPart('{"score": 4}')])

        model = FunctionModel(respond, profile=ModelProfile(supports_json_schema_output=True))
        result = await _loop(_client(monkeypatch, model), _tools(), output_type=Review)

        assert result.output == Review(score=4)
        assert result.tools_called == ("read_test_case_set",)

    async def test_reaching_a_limit_fails_with_the_limit_and_the_spent_tokens(self, monkeypatch):
        client = _client(monkeypatch, _reading_model(reads=10))

        with pytest.raises(ToolLoopLimitError, match="max_tool_calls = 2") as caught:
            await _loop(client, _tools(max_tool_calls=2))

        assert spent_usage(caught.value) is not None

    async def test_a_model_without_tools_is_refused(self, monkeypatch):
        model = FunctionModel(
            lambda *_: ModelResponse(parts=[TextPart("x")]),
            profile=ModelProfile(supports_tools=False),
        )

        with pytest.raises(ToolsNotSupportedError, match="cannot call tools"):
            await _loop(_client(monkeypatch, model), _tools())

    async def test_an_old_custom_client_cannot_run_tools(self):
        with pytest.raises(ToolsNotSupportedError, match="NoLLMClient cannot call tools"):
            await NoLLMClient().run_tool_loop(
                "m", MESSAGES, toolsets=[], deps=None, limits=ToolLimits(1, 1)
            )


class TestToolResults:
    def test_a_long_result_is_cut_with_its_length(self):
        assert cut("abcdef", 4) == (
            "abcd\n[Cut: the result has 6 characters; the first 4 are shown.]"
        )
        assert cut("abc", 4) == "abc"
        assert cut({"a": 1}, 3).startswith('{"a')

    async def test_each_call_is_in_the_job_log_with_the_result_as_the_model_got_it(
        self, monkeypatch, job
    ):
        await job.step("run")
        client = _client(monkeypatch, _reading_model())

        with job_scope(job):
            await _loop(client, _tools(max_tool_result_chars=50))

        await job.end("succeeded")
        (line,) = job._steps[-1]["lines"]
        (shown,) = line["details"]
        assert (
            line["message"] == f'Tool read_test_case_set({{"key": "78"}}): {len(shown)} characters'
        )
        assert shown.startswith('{\n "key": "78"')
        assert re.search(
            r"\[Cut: the result has \d+ characters; the first 50 are shown\.\]$", shown
        )


class TestStepTools:
    def test_no_tools_outside_a_tool_run(self):
        assert step_tools(["read_test_case_set"]) is None

    def test_a_server_the_project_lacks_is_dropped_with_one_warning(self, caplog):
        """Another project's server passes the load check, but this project cannot reach it."""
        run_module._warned.clear()
        with (
            tool_run(ToolRun(context=_context(), conn=MagicMock())),
            caplog.at_level(logging.WARNING),
        ):
            assert step_tools(["wiki"]) is None
            assert step_tools(["wiki"]) is None

        warnings = [
            r for r in caplog.records if "not configured for this project" in r.getMessage()
        ]
        assert len(warnings) == 1

    def test_the_step_gets_the_tools_it_names_and_the_limits(self):
        context = _context(max_requests=3)
        with tool_run(ToolRun(context=context, conn=MagicMock())), tool_item(OWN):
            tools = step_tools(["read_requirement", "read_test_theme"])

        assert tools.names == ("read_requirement", "read_test_theme")
        assert tools.limits == ToolLimits(max_requests=3, max_tool_calls=20)
        assert tools.deps.item == OWN


class TestMcp:
    def test_the_project_token_wins(self, monkeypatch):
        monkeypatch.setenv("MCP_JIRA_TOKEN", "global")
        assert mcp_token("jira", "Car Configurator") == "global"
        monkeypatch.setenv("CAR_CONFIGURATOR_MCP_JIRA_TOKEN", "project")
        assert mcp_token("jira", "Car Configurator") == "project"

    async def test_only_allowed_tools_are_offered_with_the_server_prefix(self, monkeypatch):
        built = {}

        def fake_mcp(url, **kwargs):
            built.update(url=url, **kwargs)

            def get_issue(key: str) -> str:
                return f"issue {key}"

            def create_issue(title: str) -> str:
                return "created"

            return FunctionToolset([get_issue, create_issue])

        monkeypatch.setattr(toolsets_module, "MCPToolset", fake_mcp)
        monkeypatch.setenv("MCP_JIRA_TOKEN", "t0k3n")
        config = McpServerConfig(
            url="https://mcp.example/jira", allowed_tools=["get_issue"], headers={"X-A": "1"}
        )
        seen = []

        def respond(_messages, info: AgentInfo) -> ModelResponse:
            seen.extend(tool.name for tool in info.function_tools)
            return ModelResponse(parts=[TextPart("ok")])

        toolset = mcp_toolset("jira", config, "Car Configurator")
        client = _client(monkeypatch, FunctionModel(respond))
        await client.run_tool_loop(
            "x:y", MESSAGES, toolsets=[toolset], deps=None, limits=ToolLimits(3, 3)
        )

        assert seen == ["jira_get_issue"]
        assert built["headers"] == {"X-A": "1", "Authorization": "Bearer t0k3n"}
        assert built["tool_error_behavior"] == "failed"


class TestWrappers:
    async def test_a_loop_without_tool_calls_says_so(self, job):
        inner = MagicMock()
        inner.run_tool_loop = AsyncMock(return_value=ToolLoopResult(output="ok"))
        await job.step("run")

        with job_scope(job):
            await JobLoggingClient(inner).run_tool_loop("m", MESSAGES)

        await job.end("succeeded")
        _, answered = (line["message"] for line in job._steps[-1]["lines"])
        assert answered.endswith(", no tool called")

    async def test_the_loop_is_counted_once_with_all_its_tokens(self):
        inner = MagicMock()
        result = ToolLoopResult(output="ok", usage=TokenUsage(30, 6), requests=3, tool_calls=2)
        inner.run_tool_loop = AsyncMock(return_value=result)
        store = MagicMock()
        store.record_async = AsyncMock()

        await UsageRecordingClient(inner, store, "openai").run_tool_loop("m", MESSAGES)

        store.record_async.assert_awaited_once_with("openai", "m", TokenUsage(30, 6))

    async def test_the_loop_is_one_job_log_entry(self, job):
        inner = MagicMock()
        result = ToolLoopResult(
            output="ok",
            usage=TokenUsage(30, 6),
            requests=3,
            tool_calls=3,
            tools_called=("read_requirement", "read_test_theme", "read_requirement"),
        )
        inner.run_tool_loop = AsyncMock(return_value=result)
        await job.step("run")

        with job_scope(job):
            await JobLoggingClient(inner).run_tool_loop("m", MESSAGES)

        await job.end("succeeded")
        sent, answered = (line["message"] for line in job._steps[-1]["lines"])
        assert sent.startswith("Tool loop #1: sent to m")
        assert answered.endswith(
            "2 characters, 30 input / 6 output tokens, 3 requests, "
            "3 tool calls: read_requirement \u00d72, read_test_theme"
        )

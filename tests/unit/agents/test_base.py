from abc import ABC
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel

from testbench_ai_service.agents.base import Agent, ChainSteps
from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.models.agent import ExecutionContext
from testbench_ai_service.models.config import LLMConfig, PromptConfig, ToolSettings
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.tools.run import ToolRun, tool_run


class _ConcreteAgent(Agent):
    async def precheck(self, context, conn):
        return MagicMock(passed=True, warnings=[])

    async def run(self, context, conn, llm_client):
        pass


class TestAgentABC:
    def test_is_abstract(self):
        assert issubclass(Agent, ABC)

    def test_cannot_instantiate_directly(self):
        with pytest.raises(TypeError):
            Agent()  # type: ignore[abstract]

    def test_partial_subclass_raises_type_error(self):
        class _Partial(Agent):
            async def precheck(self, context, conn):
                pass

        with pytest.raises(TypeError):
            _Partial()

    def test_concrete_subclass_can_be_instantiated(self):
        uc = _ConcreteAgent()
        assert isinstance(uc, Agent)


class _Answer(BaseModel):
    value: str


def _llm_config(model=None):
    return SimpleNamespace(model=model, model_extra={})


SINGLE = """\
name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "default-m"
default_variant: "A"
variants:
  - name: "A"
    messages:
      - role: "user"
        text: "single {{ agent.x }}"
"""

CHAIN = """name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "default-m"
default_variant: "A"
variants:
  - name: "A"
    model: "variant-m"
    steps:
      - name: "draft"
        model: "cheap-m"
        messages:
          - role: "user"
            text: "draft {{ agent.x }}"
      - name: "critique"
        messages:
          - role: "user"
            text: "critique {{ steps.draft }}"
      - name: "final"
        messages:
          - role: "user"
            text: "final {{ steps.draft }} / {{ steps.critique }} / {{ agent.x }}"
"""


def _prompt(tmp_path, text):
    prompt = tmp_path / "prompt.yaml"
    prompt.write_text(text, encoding="utf-8")
    return PromptConfig(file=prompt)


def _replying(*replies):
    """A client answering each query with the next of *replies*, recording the queries."""
    queries = []
    pending = list(replies)

    async def query_llm(model, messages, **kwargs):
        queries.append((model, [message.content for message in messages]))
        reply = pending.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return SimpleNamespace(query_llm=query_llm), queries


async def test_a_single_prompt_is_one_structured_request(tmp_path):
    llm_client, queries = _replying('{"value": "ok"}')

    result = await _ConcreteAgent().get_structured_ai_response(
        llm_client, _llm_config(), _prompt(tmp_path, SINGLE), _Answer, {"x": "1"}
    )

    assert result.value == "ok"
    assert queries == [("default-m", ["single 1"])]


async def test_each_step_reads_the_outputs_of_the_steps_before_it(tmp_path):
    llm_client, queries = _replying("D", "C", '{"value": "done"}')

    result = await _ConcreteAgent().get_structured_ai_response(
        llm_client, _llm_config(), _prompt(tmp_path, CHAIN), _Answer, {"x": "1"}
    )

    assert result.value == "done"
    assert [contents for _, contents in queries] == [
        ["draft 1"],
        ["critique D"],
        ["final D / C / 1"],
    ]


async def test_a_step_is_sent_to_its_own_model_else_the_variants(tmp_path):
    llm_client, queries = _replying("D", "C", '{"value": "done"}')

    await _ConcreteAgent().get_structured_ai_response(
        llm_client, _llm_config(), _prompt(tmp_path, CHAIN), _Answer, {"x": "1"}
    )

    assert [model for model, _ in queries] == ["cheap-m", "variant-m", "variant-m"]


async def test_a_configured_model_wins_for_every_step(tmp_path):
    llm_client, queries = _replying("D", "C", '{"value": "done"}')

    await _ConcreteAgent().get_structured_ai_response(
        llm_client, _llm_config("config-m"), _prompt(tmp_path, CHAIN), _Answer, {"x": "1"}
    )

    assert [model for model, _ in queries] == ["config-m"] * 3


async def test_a_failing_step_ends_the_chain_before_the_answer_is_asked(tmp_path):
    llm_client, queries = _replying("D", RuntimeError("model down"), '{"value": "never"}')

    with pytest.raises(RuntimeError, match="model down"):
        await _ConcreteAgent().get_structured_ai_response(
            llm_client, _llm_config(), _prompt(tmp_path, CHAIN), _Answer, {"x": "1"}
        )

    assert len(queries) == 2


async def test_a_text_answer_is_the_last_steps_output(tmp_path):
    llm_client, _ = _replying("D", "C", "the answer")

    result = await _ConcreteAgent().get_ai_response(
        llm_client, _llm_config(), _prompt(tmp_path, CHAIN), {"x": "1"}
    )

    assert result.result == "the answer"


@pytest.fixture
def job(tmp_path):
    store = JobStore(tmp_path / "usage.sqlite")
    store.create(
        "j1",
        agent_key="x",
        user_key="u1",
        project_key="p",
        project_name="P",
        root_key="r",
        item_ids=["r"],
        warnings=[],
    )
    return SimpleNamespace(store=store, handle=JobHandle("j1", store))


async def _steps(job):
    await job.handle.flush()
    return job.store.get("j1", "u1").steps


def _chain_steps(**kwargs):
    return ChainSteps(title=lambda step: f"Step {step}", answer="Answer", **kwargs)


async def test_chain_steps_run_each_step_as_a_job_step_showing_its_answer(tmp_path, job):
    llm_client, _ = _replying("line 1\n\nline 2", "C", '{"value": "done"}')

    with job_scope(job.handle):
        await _ConcreteAgent().get_structured_ai_response(
            llm_client,
            _llm_config(),
            _prompt(tmp_path, CHAIN),
            _Answer,
            {"x": "1"},
            chain_steps=_chain_steps(),
        )

    steps = {step.name: step for step in await _steps(job)}
    assert list(steps) == ["Step draft", "Step critique", "Step final"]
    assert [line.details for line in steps["Step draft"].lines if line.message == "Answer"] == [
        ["line 1", "line 2"]
    ]
    final = [line.details for line in steps["Step final"].lines if line.message == "Answer"]
    assert final == [["{", '  "value": "done"', "}"]]


async def test_chain_steps_let_the_agent_log_the_last_answer_itself(tmp_path, job):
    llm_client, _ = _replying("D", "C", '{"value": "done"}')
    logged = []

    with job_scope(job.handle):
        await _ConcreteAgent().get_structured_ai_response(
            llm_client,
            _llm_config(),
            _prompt(tmp_path, CHAIN),
            _Answer,
            {"x": "1"},
            chain_steps=_chain_steps(log_last=logged.append),
        )

    assert logged == [_Answer(value="done")]
    final = (await _steps(job))[-1]
    assert final.name == "Step final"
    assert [line.message for line in final.lines if line.message == "Answer"] == []


async def test_without_chain_steps_the_chain_starts_no_job_step(tmp_path, job):
    llm_client, _ = _replying("D", "C", '{"value": "done"}')

    with job_scope(job.handle):
        await _ConcreteAgent().get_structured_ai_response(
            llm_client, _llm_config(), _prompt(tmp_path, CHAIN), _Answer, {"x": "1"}
        )

    assert await _steps(job) == []


TOOL_CHAIN = """name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "default-m"
default_variant: "A"
variants:
  - name: "A"
    steps:
      - name: "gather"
        tools: ["read_requirement", "jira"]
        messages:
          - role: "user"
            text: "gather {{ agent.x }}"
      - name: "final"
        tools: ["read_test_theme"]
        messages:
          - role: "user"
            text: "final {{ steps.gather }}"
"""


def _looping(*outputs):
    """A client whose tool loops answer *outputs* in turn; plain queries answer 'plain'."""
    loops = []
    pending = list(outputs)

    async def run_tool_loop(model, messages, *, toolsets, deps, limits, output_type=None, **kw):
        loops.append((model, [m.content for m in messages], toolsets, output_type))
        return SimpleNamespace(output=pending.pop(0))

    async def query_llm(model, messages, **kwargs):
        loops.append((model, [m.content for m in messages], None, None))
        return "plain"

    return SimpleNamespace(run_tool_loop=run_tool_loop, query_llm=query_llm), loops


class TestToolSteps:
    """A step that names tools runs as a tool loop (ADR 0006)."""

    def _run(self, **settings):

        context = ExecutionContext(
            agent_key="a",
            user_key="U",
            project_name="P",
            project_key="1",
            language=LanguageOption.ENGLISH,
            llm_config=LLMConfig(),
            prompt_config=PromptConfig(file="x.yaml"),
            templates_dir="t",
            tools=ToolSettings(**settings),
        )
        return ToolRun(context=context, conn=MagicMock())

    async def test_allowed_tools_make_each_step_a_loop(self, tmp_path):

        llm_client, loops = _looping("G", _Answer(value="done"))

        with tool_run(self._run(tools=["read_requirement", "read_test_theme"])):
            result = await _ConcreteAgent().get_structured_ai_response(
                llm_client, _llm_config(), _prompt(tmp_path, TOOL_CHAIN), _Answer, {"x": "1"}
            )

        assert result == _Answer(value="done")
        (_, first, first_tools, first_type), (_, last, last_tools, last_type) = loops
        assert (first, first_type) == (["gather 1"], None)
        assert (last, last_type) == (["final G"], _Answer)
        assert len(first_tools) == len(last_tools) == 1

    async def test_without_a_tool_run_the_steps_are_plain_calls(self, tmp_path):
        llm_client, loops = _looping()

        result = await _ConcreteAgent().get_ai_response(
            llm_client, _llm_config(), _prompt(tmp_path, TOOL_CHAIN), {"x": "1"}
        )

        assert result.result == "plain"
        assert [toolsets for *_, toolsets, _ in loops] == [None, None]

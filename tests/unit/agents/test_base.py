from abc import ABC
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.models.config import PromptConfig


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

import json
from abc import ABC
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.models.agent import Step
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


async def test_a_structured_response_is_built_from_the_given_step(tmp_path):
    prompt = tmp_path / "prompt.yaml"
    prompt.write_text(
        'name: "x"\ndefault_model: "m"\ndefault_variant: "A"\nvariants:\n'
        '  - name: "A"\n    messages: []\n    steps:\n      - name: "One"\n'
        '        messages:\n          - role: "user"\n            text: "step {{ agent.x }}"\n',
        encoding="utf-8",
    )
    llm_client = SimpleNamespace(query_llm=AsyncMock(return_value='{"value": "ok"}'))

    result = await _ConcreteAgent().get_structured_ai_response(
        llm_client,
        SimpleNamespace(model="m", model_extra={}),
        PromptConfig(file=prompt),
        _Answer,
        {"x": "1"},
        step=0,
    )

    assert result.value == "ok"
    assert llm_client.query_llm.call_args.kwargs["messages"][0].content == "step 1"


class _OtherAnswer(BaseModel):
    count: int


_FIRST = Step(dict, _Answer)
_SECOND = Step(dict, _OtherAnswer)


class _TwoStepAgent(_ConcreteAgent):
    STEPS = (_FIRST, _SECOND)


TWO_STEPS = (
    'name: "x"\ndefault_model: "m"\ndefault_variant: "A"\nvariants:\n'
    '  - name: "A"\n    messages: []\n    steps:\n'
    '      - name: "Erster"\n        messages:\n'
    '          - role: "user"\n            text: "first {{ agent.x }}"\n'
    '      - name: "Zweiter"\n        messages:\n'
    '          - role: "user"\n            text: "second {{ agent.x }}"\n'
)


async def test_ask_step_sends_the_step_at_its_position_and_validates_its_answer(tmp_path):
    prompt = tmp_path / "prompt.yaml"
    prompt.write_text(TWO_STEPS, encoding="utf-8")
    llm_client = SimpleNamespace(query_llm=AsyncMock(return_value='{"count": 3}'))
    context = SimpleNamespace(
        llm_config=SimpleNamespace(model="m", model_extra={}),
        prompt_config=PromptConfig(file=prompt),
    )

    result = await _TwoStepAgent().ask_step(
        _SECOND, {"x": "1"}, context=context, llm_client=llm_client
    )

    assert result == _OtherAnswer(count=3)
    assert llm_client.query_llm.call_args.kwargs["messages"][0].content == "second 1"


async def test_ask_step_refuses_a_step_the_agent_does_not_declare():
    with pytest.raises(ValueError, match="_TwoStepAgent does not declare this step"):
        await _TwoStepAgent().ask_step(
            Step(dict, _Answer), {}, context=SimpleNamespace(), llm_client=SimpleNamespace()
        )


async def test_ask_many_asks_once_per_input_and_keeps_a_failed_request_apart(tmp_path):
    prompt = tmp_path / "prompt.yaml"
    prompt.write_text(TWO_STEPS, encoding="utf-8")

    async def query_llm(model, messages, **kwargs):
        if messages[0].content == "second bad":
            raise RuntimeError("model down")
        return json.dumps({"count": len(messages[0].content)})

    context = SimpleNamespace(
        llm_config=SimpleNamespace(model="m", model_extra={}),
        prompt_config=PromptConfig(file=prompt),
    )
    reported = []

    async def on_done(done, total):
        reported.append((done, total))

    first, failed, last = await _TwoStepAgent().ask_many(
        _SECOND,
        [{"x": "a"}, {"x": "bad"}, {"x": "ccc"}],
        context=context,
        llm_client=SimpleNamespace(query_llm=query_llm),
        max_parallel=2,
        on_done=on_done,
    )

    assert (first, last) == (_OtherAnswer(count=8), _OtherAnswer(count=10))
    assert isinstance(failed, RuntimeError)
    assert reported == [(1, 3), (2, 3), (3, 3)]

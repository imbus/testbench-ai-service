"""The shipped prompts fit the agent: every step exists, uses only declared variables,
matches the schema and renders. Steps are matched by position, like the agent runs them."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from testbench_ai_service.agents.link_checker.agent import LinkChecker
from testbench_ai_service.agents.routes import validate_template_and_agent_vars
from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.prompt_utils import get_prompt_definition
from testbench_ai_service.validators import validate_yaml_to_schema

PROMPTS = Path(__file__).parents[4] / "testbench_ai_service" / "prompts"

#: One sample per step, in the order of ``LinkChecker.STEPS``. Each holds
#: the marker the step's user message must show.
SAMPLES = [
    ({"requirement": "REQ-42: Login", "max_aspects": "12"}, "REQ-42: Login"),
    (
        {
            "requirement": "REQ-42: Login",
            "aspects": "A1 [happy_path] Login succeeds",
            "test_case_set": "Login (/Auth/Login)",
            "test_cases": "Test case TC-1",
        },
        "Test case TC-1",
    ),
    (
        {
            "test_case_set": "Login (/Auth/Login)",
            "findings": "REQ-42: Login\n  verdict: partial",
        },
        "verdict: partial",
    ),
]


def _prompt(language: str) -> Path:
    return PROMPTS / language / "link_checker" / "prompt.yaml"


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_template_variable_is_declared_by_the_agent(language):
    context = SimpleNamespace(prompt_config=SimpleNamespace(file=_prompt(language), variant=None))

    validate_template_and_agent_vars(context, LinkChecker())


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_prompt_matches_the_schema(language):
    assert validate_yaml_to_schema(_prompt(language)) == _prompt(language)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("step", range(len(SAMPLES)))
def test_each_step_renders_a_system_and_a_user_message(language, step):
    sample, marker = SAMPLES[step]

    prompt = build_prompt(PromptConfig(file=_prompt(language)), sample, step=step)

    assert [message.role for message in prompt.messages] == ["system", "user"]
    assert all(message.content for message in prompt.messages)
    assert marker in prompt.messages[1].content


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_variant_has_the_steps_the_agent_runs(language):
    variants = get_prompt_definition(_prompt(language)).variants

    assert {len(variant.steps) for variant in variants} == {len(LinkChecker.STEPS)}
    assert len(SAMPLES) == len(LinkChecker.STEPS)

"""Guards the contract between the agent's data classes and its prompt templates.

``validate_template_and_agent_vars`` runs at request time, so a template referring to
an ``{{ agent.* }}`` variable the step's data class does not declare turns every trigger
into a 422 before ``run`` is ever reached. Checking it here fails in CI instead.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from testbench_ai_service.agents.generate_test_ideas.agent import IDEAS, RequirementAgent
from testbench_ai_service.agents.routes import validate_template_and_agent_vars
from testbench_ai_service.models.agent import step_data_classes
from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.prompt_utils import step_agent_variable_errors
from testbench_ai_service.validators import validate_yaml_to_schema

PROMPTS = Path(__file__).parents[4] / "testbench_ai_service" / "prompts"

#: One sample per step, in the order of ``RequirementAgent.STEPS``.
SAMPLES = [
    {"requirements": ["- REQ-42: Login", "- REQ-43: Logout"]},
    {
        "requirements": ["- REQ-42: Login"],
        "other_requirements": "- REQ-43: Logout",
        "existing_tests": "Test theme: Authentication",
    },
]
STEP_IDEAS = RequirementAgent.STEPS.index(IDEAS)


def _prompt(language: str) -> Path:
    return PROMPTS / language / "generate_test_ideas" / "prompt.yaml"


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_template_variable_is_declared_by_the_agent(language):
    context = SimpleNamespace(prompt_config=SimpleNamespace(file=_prompt(language), variant=None))

    validate_template_and_agent_vars(context, RequirementAgent())
    assert step_agent_variable_errors(_prompt(language), step_data_classes(RequirementAgent)) == []


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_prompt_matches_the_schema(language):
    assert validate_yaml_to_schema(_prompt(language)) == _prompt(language)


def test_the_samples_cover_every_step_of_the_agent():
    assert len(SAMPLES) == len(RequirementAgent.STEPS)


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("step", range(len(SAMPLES)))
def test_each_step_renders_a_system_and_a_user_message(language, step):
    prompt = build_prompt(PromptConfig(file=_prompt(language)), SAMPLES[step], step=step)

    assert [message.role for message in prompt.messages] == ["system", "user"]
    assert all(message.content for message in prompt.messages)
    assert "REQ-42: Login" in prompt.messages[1].content


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_ideas_step_names_the_other_requirements_only_when_there_are_some(language):
    with_others = build_prompt(
        PromptConfig(file=_prompt(language)), SAMPLES[STEP_IDEAS], step=STEP_IDEAS
    )
    alone = build_prompt(
        PromptConfig(file=_prompt(language)),
        {**SAMPLES[STEP_IDEAS], "other_requirements": ""},
        step=STEP_IDEAS,
    )

    assert "<other_requirements>\n- REQ-43: Logout\n</other_requirements>" in (
        with_others.messages[1].content
    )
    assert "other_requirements" not in alone.messages[1].content

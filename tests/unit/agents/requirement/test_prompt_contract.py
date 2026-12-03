"""Guards the contract between the agent's data class and its prompt's step chain.

``validate_template_and_agent_vars`` runs at request time, so a template referring to
an ``{{ agent.* }}`` variable the data class does not declare, or to a step output
that does not exist yet, turns every trigger into a 422 before ``run`` is ever
reached. Checking it here fails in CI instead.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from testbench_ai_service.agents.generate_test_ideas.agent import RequirementAgent
from testbench_ai_service.agents.routes import validate_template_and_agent_vars
from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.prompt_utils import (
    chain_reference_errors,
    get_prompt_definition,
    get_prompt_variant,
)
from testbench_ai_service.validators import validate_yaml_to_schema

PROMPTS = Path(__file__).parents[4] / "testbench_ai_service" / "prompts"

SAMPLE = {
    "requirements": ["- REQ-42: Login", "- REQ-43: Logout"],
    "existing_tests": "Test theme: Authentication",
}

#: The grouping step's name in each language, as the ideas step reads it.
GROUPING = {"en": "grouping", "de": "gruppierung"}


def _prompt(language: str) -> Path:
    return PROMPTS / language / "generate_test_ideas" / "prompt.yaml"


def _chain(language: str) -> list[str | None]:
    definition = get_prompt_definition(_prompt(language))
    return get_prompt_variant(definition, None).chain()


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_template_variable_is_declared_by_the_agent(language):
    context = SimpleNamespace(prompt_config=SimpleNamespace(file=_prompt(language), variant=None))

    validate_template_and_agent_vars(context, RequirementAgent())
    assert chain_reference_errors(_prompt(language)) == []


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_prompt_matches_the_schema(language):
    assert validate_yaml_to_schema(_prompt(language)) == _prompt(language)


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_default_variant_groups_first_and_derives_the_ideas_last(language):
    chain = _chain(language)

    assert len(chain) == 2
    assert chain[0] == GROUPING[language]


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("position", [0, 1])
def test_each_step_renders_a_system_and_a_user_message(language, position):
    step = _chain(language)[position]
    prompt = build_prompt(
        PromptConfig(file=_prompt(language)),
        SAMPLE,
        step=step,
        step_outputs={GROUPING[language]: "Group 1: REQ-42, REQ-43"},
    )

    assert [message.role for message in prompt.messages] == ["system", "user"]
    assert all(message.content for message in prompt.messages)
    assert "REQ-42: Login" in prompt.messages[1].content


@pytest.mark.parametrize("language", ["en", "de"])
def test_the_ideas_step_reads_the_grouping(language):
    last = _chain(language)[-1]
    prompt = build_prompt(
        PromptConfig(file=_prompt(language)),
        SAMPLE,
        step=last,
        step_outputs={GROUPING[language]: "Group 1: REQ-42, REQ-43"},
    )

    assert "<requirement_groups>\nGroup 1: REQ-42, REQ-43\n</requirement_groups>" in (
        prompt.messages[1].content
    )

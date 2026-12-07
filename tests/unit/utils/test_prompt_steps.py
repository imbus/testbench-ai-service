"""Building and checking the prompts of a step chain."""

import pytest
from pydantic import ValidationError

from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.models.prompt import PromptStep, PromptVariant
from testbench_ai_service.utils.build_prompt_utils import build_prompt, get_prompt_model
from testbench_ai_service.utils.prompt_utils import (
    chain_reference_errors,
    step_reference_errors,
    step_references,
    template_variables,
)

PROMPT = """\
name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "default-m"
default_variant: "A"
variants:
  - name: "A"
    model: "variant-m"
    steps:
      - name: "aspects"
        model: "cheap-m"
        messages:
          - role: "system"
            text: "Split {{ agent.requirement }}"
      - name: "gaps"
        messages:
          - role: "user"
            file: "gaps_user.jinja"
"""


@pytest.fixture
def prompt_file(tmp_path):
    path = tmp_path / "prompt.yaml"
    path.write_text(PROMPT, encoding="utf-8")
    (tmp_path / "gaps_user.jinja").write_text(
        "Gaps of {{ agent.gaps }} after {{ steps.aspects }}", encoding="utf-8"
    )
    return path


def test_a_step_renders_its_own_messages(prompt_file):
    prompt = build_prompt(PromptConfig(file=prompt_file), {"requirement": "REQ-1"}, step="aspects")

    assert [(m.role, m.content) for m in prompt.messages] == [("system", "Split REQ-1")]


def test_a_step_reads_the_outputs_of_earlier_steps(prompt_file):
    prompt = build_prompt(
        PromptConfig(file=prompt_file),
        {"gaps": "A2"},
        step="gaps",
        step_outputs={"aspects": "three aspects"},
    )

    assert prompt.messages[0].content == "Gaps of A2 after three aspects"


def test_a_step_has_its_own_model_else_the_variants(prompt_file):
    config = PromptConfig(file=prompt_file)

    assert build_prompt(config, step="aspects").model_name == "cheap-m"
    assert build_prompt(config, step="gaps").model_name == "variant-m"


def test_the_run_model_is_the_last_steps(prompt_file):
    assert get_prompt_model(PromptConfig(file=prompt_file)) == "variant-m"


def test_a_step_the_variant_lacks_raises(prompt_file):
    with pytest.raises(ValueError, match="Variant 'A' has no step 'later'"):
        build_prompt(PromptConfig(file=prompt_file), step="later")


def test_template_variables_cover_every_step(prompt_file):
    assert template_variables(prompt_file) == {"agent.requirement", "agent.gaps"}


def test_a_single_prompt_is_a_chain_of_one_unnamed_step():
    variant = PromptVariant(name="A", messages=[{"role": "user", "text": "hi"}])

    assert variant.chain() == [None]


@pytest.mark.parametrize("name", ["Aspects", "first step", "1st", "", "schritt-1"])
def test_a_step_name_must_be_an_identifier(name):
    with pytest.raises(ValidationError, match="not an identifier"):
        PromptStep(name=name, messages=[{"role": "user", "text": "hi"}])


def test_step_references_finds_attribute_and_subscript_reads():
    content = "{{ steps.draft }} {{ steps['critique'] }} {{ agent.steps }} {{ other.x }}"

    assert step_references(content) == {"draft", "critique"}


def test_a_template_that_does_not_parse_reads_no_step():
    assert step_references("{{ steps.draft ") == set()


def test_a_chain_reading_only_earlier_steps_is_sound(prompt_file):
    assert chain_reference_errors(prompt_file) == []


def test_reading_its_own_a_later_or_an_unknown_step_is_reported():
    errors = step_reference_errors(
        "A",
        [
            ("draft", ["{{ steps.draft }} {{ steps.final }}"]),
            ("final", ["{{ steps.draft }} {{ steps.nope }}"]),
        ],
    )

    assert errors == [
        (
            "Variant 'A', step 'draft' reads steps.draft: "
            "its own output, which does not exist before the step has run"
        ),
        (
            "Variant 'A', step 'draft' reads steps.final: "
            "the output of a later step, which has not run yet"
        ),
        (
            "Variant 'A', step 'final' reads steps.nope: "
            "the output of a step the variant does not have"
        ),
    ]


def test_a_single_prompt_reading_a_step_is_reported():
    assert step_reference_errors("A", [(None, ["{{ steps.draft }}"])]) == [
        "Variant 'A' reads steps.draft: the output of a step the variant does not have"
    ]

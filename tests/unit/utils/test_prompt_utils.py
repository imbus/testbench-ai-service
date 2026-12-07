from pathlib import Path

import pytest

from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.models.prompt import MessageTemplate
from testbench_ai_service.utils.build_prompt_utils import build_messages, build_prompt
from testbench_ai_service.utils.prompt_utils import get_prompt_definition

_DATA_DIR = Path(__file__).parent / "data"
_DUMMY_PROMPT_PATH = _DATA_DIR / "dummy_prompt.yaml"


class TestGetPromptDefinition:
    """get_prompt_definition loads an entry from a YAML prompt file."""

    def test_missing_file_raises_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            get_prompt_definition("nonexistent.yaml")


class TestBuildMessagesSandbox:
    """build_messages renders in a sandbox: the console lets an admin edit templates."""

    def test_python_internals_are_not_reachable(self):
        template = MessageTemplate(role="user", text="type=[{{ ''.__class__.__name__ }}]")

        messages = build_messages([template], {}, {}, _DATA_DIR)

        assert "type=[str]" not in messages[0].content

    def test_agent_and_vars_still_render(self):
        template = MessageTemplate(role="user", text="{{ agent.test_case_set }} / {{ vars.tone }}")

        messages = build_messages([template], {"test_case_set": "TCS"}, {"tone": "dry"}, _DATA_DIR)

        assert messages[0].content == "TCS / dry"


class TestBuildPrompt:
    """build_prompt assembles a Prompt (messages + model) from a PromptConfig."""

    def _make_config(self, **kwargs) -> PromptConfig:
        defaults = {
            "file": _DUMMY_PROMPT_PATH,
        }
        defaults.update(kwargs)
        return PromptConfig(**defaults)  # type: ignore[arg-type]

    def test_model_name_is_read_from_prompt_definition(self):
        prompt = build_prompt(
            prompt_config=self._make_config(), agent_data={"test_case_set": "Some test case set."}
        )
        assert prompt.model_name == "o4-mini-2025-04-16"

    def test_default_variant_produces_system_and_user_messages(self):
        prompt = build_prompt(
            prompt_config=self._make_config(), agent_data={"test_case_set": "Some test case set."}
        )
        messages = prompt.messages
        assert len(messages) == 2
        assert messages[0].role == "system"
        assert messages[1].role == "user"
        assert "You will receive a blueprint" in messages[0].content
        assert "Review the following test case" in messages[1].content

    def test_vars_are_substituted_in_messages(self):
        config = self._make_config(
            vars={
                "glossary": "Some glossary.",
                "test_case_set_description": "Some description.",
            },
        )
        prompt = build_prompt(
            prompt_config=config, agent_data={"test_case_set": "Some test case set."}
        )
        user_content = prompt.messages[1].content
        assert "Some glossary." in user_content
        assert "Some description." in user_content
        assert "Some test case set." in user_content

    def test_non_default_variant_produces_single_user_message(self):
        config = self._make_config(variant="DEU")
        prompt = build_prompt(
            prompt_config=config, agent_data={"test_case_set": "Some test case set."}
        )
        messages = prompt.messages
        assert len(messages) == 1
        assert messages[0].role == "user"
        assert "Prüfe den folgenden Testfall:" in messages[0].content

    def test_vars_with_special_characters_is_preserved(self):
        prompt = build_prompt(
            prompt_config=self._make_config(), agent_data={"test_case_set": "${robot_variable}"}
        )
        assert "${robot_variable}" in prompt.messages[1].content

    def test_unknown_variant_raises_value_error(self):
        with pytest.raises(ValueError, match="not found in prompt"):
            build_prompt(prompt_config=self._make_config(variant="SomethingSomething"))

    def test_missing_prompt_file_raises_file_not_found(self):
        with pytest.raises(FileNotFoundError):
            get_prompt_definition("nonexistent.yaml")


_WITH_DEFAULT = """\
name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "m"
default_variant: "A"
variants:
  - name: "A"
    vars:
      glossary:
        name: "Glossary"
        value_type: "text"
        default_value: "ABS"
    messages:
      - role: "user"
        text: "[{{ vars.glossary }}]"
"""


class TestVariableDefaults:
    """The agent definition's default_value fills a variable the request does not send."""

    def _prompt_file(self, tmp_path: Path) -> Path:
        path = tmp_path / "agent.yaml"
        path.write_text(_WITH_DEFAULT, encoding="utf-8")
        return path

    def test_a_missing_variable_gets_its_default(self, tmp_path):
        prompt = build_prompt(PromptConfig(file=self._prompt_file(tmp_path)))

        assert prompt.messages[0].content == "[ABS]"

    def test_a_value_the_request_sends_wins_even_when_empty(self, tmp_path):
        file = self._prompt_file(tmp_path)

        assert (
            build_prompt(PromptConfig(file=file, vars={"glossary": "ESC"})).messages[0].content
            == "[ESC]"
        )
        assert (
            build_prompt(PromptConfig(file=file, vars={"glossary": ""})).messages[0].content == "[]"
        )

"""The startup migration from ``prompt.yaml`` configs to agent definitions (ADR 0004)."""

import re
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from testbench_ai_service.config import PROMPTS_DIR, AppConfig
from testbench_ai_service.migration import MigrationError, migrate_config_file
from testbench_ai_service.utils.config import CONFIG_PREFIX

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

REVIEWER_CLASS = "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
DESCRIBER_CLASS = "testbench_ai_service.agents.test_case_set_describer.agent.TestCaseSetDescriber"
EXPLAINER_CLASS = "testbench_ai_service.agents.defect_explainer.agent.DefectExplainer"


@pytest.fixture
def legacy_prompts(tmp_path: Path) -> Path:
    """The built-in prompts as they were before agent definitions."""
    target = tmp_path / "prompts"
    shutil.copytree(PROMPTS_DIR, target)
    (target / "agent.schema.json").rename(target / "prompt.schema.json")
    for path in target.glob("*/*/agent.yaml"):
        text = path.read_text(encoding="utf-8")
        text = re.sub(r"^(endpoint_path|class_path):.*\n", "", text, flags=re.M)
        text = text.replace("agent.schema.json", "prompt.schema.json")
        path.with_name("prompt.yaml").write_text(text, encoding="utf-8")
        path.unlink()
    return target


def _write_config(tmp_path: Path, body: str, prompts_dir: Path | None) -> Path:
    head = f'[{CONFIG_PREFIX}]\nlanguage = "de"\n'
    if prompts_dir is not None:
        head += f"prompts_dir = {str(prompts_dir.as_posix())!r}\n".replace("'", '"')
    path = tmp_path / "config.toml"
    path.write_text(head + body, encoding="utf-8", newline="\n")
    return path


def _section(path: Path) -> dict:
    return tomllib.loads(path.read_text(encoding="utf-8"))[CONFIG_PREFIX]


def _load(path: Path) -> AppConfig:
    with patch("testbench_ai_service.config.validate_tb_server_url"):
        return AppConfig(**_section(path))


LEGACY_AGENTS = f'''
# The reviewer is ours.
[{CONFIG_PREFIX}.agents.test_case_set_reviewer]
enabled = true
endpoint_path = "/reviews"
class_path = "{REVIEWER_CLASS}"

[{CONFIG_PREFIX}.agents.test_case_set_reviewer.prompt]
file = "test_case_set_reviewer/prompt.yaml"

[{CONFIG_PREFIX}.agents.test_case_set_reviewer.args]
'''


class TestGlobalAgents:
    def test_moves_endpoint_and_class_into_every_language(self, tmp_path, legacy_prompts):
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)

        assert migrate_config_file(config, CONFIG_PREFIX) is True

        block = _section(config)["agents"]["test_case_set_reviewer"]
        assert block == {
            "enabled": True,
            "agent_file": "test_case_set_reviewer/agent.yaml",
            "args": {},
        }
        for lang in ("en", "de"):
            definition = legacy_prompts / lang / "test_case_set_reviewer" / "agent.yaml"
            data = yaml.safe_load(definition.read_text(encoding="utf-8"))
            assert data["endpoint_path"] == "/reviews"
            assert data["class_path"] == REVIEWER_CLASS
            assert not definition.with_name("prompt.yaml").exists()

    def test_the_migrated_config_loads(self, tmp_path, legacy_prompts):
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)
        migrate_config_file(config, CONFIG_PREFIX)

        loaded = _load(config)

        assert loaded.agents["test_case_set_reviewer"].endpoint_path == "/reviews"
        # Built-ins without a block get the shipped endpoint written into their files.
        assert loaded.agents["defect_explainer"].endpoint_path == "/defect-explanations"
        assert loaded.agents["defect_explainer"].class_path == EXPLAINER_CLASS

    def test_keeps_comments_and_backs_the_config_up(self, tmp_path, legacy_prompts):
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)
        original = config.read_text(encoding="utf-8")

        migrate_config_file(config, CONFIG_PREFIX)

        assert "# The reviewer is ours." in config.read_text(encoding="utf-8")
        backups = list(tmp_path.glob("config.toml.bak-*"))
        assert len(backups) == 1
        assert backups[0].read_text(encoding="utf-8") == original

    def test_keeps_yaml_comments_where_only_lines_are_inserted(self, tmp_path, legacy_prompts):
        prompt = legacy_prompts / "en" / "test_case_set_reviewer" / "prompt.yaml"
        prompt.write_text("# keep me\n" + prompt.read_text(encoding="utf-8"), encoding="utf-8")
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)

        migrate_config_file(config, CONFIG_PREFIX)

        assert prompt.with_name("agent.yaml").read_text(encoding="utf-8").startswith("# keep me\n")

    def test_keeps_crlf_line_endings(self, tmp_path, legacy_prompts):
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)
        config.write_bytes(config.read_bytes().replace(b"\n", b"\r\n"))

        migrate_config_file(config, CONFIG_PREFIX)

        raw = config.read_bytes()
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b"")

    def test_global_variant_becomes_default_variant_where_it_exists(self, tmp_path, legacy_prompts):
        body = LEGACY_AGENTS.replace(
            'file = "test_case_set_reviewer/prompt.yaml"',
            'file = "test_case_set_reviewer/prompt.yaml"\nvariant = "Kompakte Prüfung"',
        )
        config = _write_config(tmp_path, body, legacy_prompts)

        migrate_config_file(config, CONFIG_PREFIX)

        de = yaml.safe_load(
            (legacy_prompts / "de/test_case_set_reviewer/agent.yaml").read_text(encoding="utf-8")
        )
        en = yaml.safe_load(
            (legacy_prompts / "en/test_case_set_reviewer/agent.yaml").read_text(encoding="utf-8")
        )
        assert de["default_variant"] == "Kompakte Prüfung"
        assert en["default_variant"] == "Full Review"  # English has no such variant

    def test_global_vars_become_variable_defaults(self, tmp_path, legacy_prompts):
        body = LEGACY_AGENTS + (
            f'\n[{CONFIG_PREFIX}.agents.test_case_set_reviewer.prompt.vars]\nglossary = "ABS"\n'
        )
        config = _write_config(tmp_path, body, legacy_prompts)

        migrate_config_file(config, CONFIG_PREFIX)

        data = yaml.safe_load(
            (legacy_prompts / "de/test_case_set_reviewer/agent.yaml").read_text(encoding="utf-8")
        )
        assert {v["vars"]["glossary"]["default_value"] for v in data["variants"]} == {"ABS"}
        assert "prompt" not in _section(config)["agents"]["test_case_set_reviewer"]

    def test_a_migrated_config_is_left_alone(self, tmp_path, legacy_prompts):
        config = _write_config(tmp_path, LEGACY_AGENTS, legacy_prompts)
        migrate_config_file(config, CONFIG_PREFIX)
        migrated = config.read_text(encoding="utf-8")

        assert migrate_config_file(config, CONFIG_PREFIX) is False
        assert config.read_text(encoding="utf-8") == migrated
        assert len(list(tmp_path.glob("config.toml.bak-*"))) == 1


class TestProjects:
    def test_project_vars_without_a_fork_create_one(self, tmp_path, legacy_prompts):
        body = (
            LEGACY_AGENTS
            + f"""
[{CONFIG_PREFIX}.projects."Car Configurator".agents.test_case_set_reviewer.prompt]
variant = "Umfassende Prüfung"
[{CONFIG_PREFIX}.projects."Car Configurator".agents.test_case_set_reviewer.prompt.vars]
glossary = "Auto: Fahrzeug"
"""
        )
        config = _write_config(tmp_path, body, legacy_prompts)

        migrate_config_file(config, CONFIG_PREFIX)

        block = _section(config)["projects"]["Car Configurator"]["agents"]["test_case_set_reviewer"]
        assert block == {
            "variant": "Umfassende Prüfung",
            "agent_file": "de/test_case_set_reviewer__car-configurator/agent.yaml",
        }
        fork = yaml.safe_load((legacy_prompts / block["agent_file"]).read_text(encoding="utf-8"))
        assert fork["endpoint_path"] == "/reviews"
        assert {v["vars"]["glossary"]["default_value"] for v in fork["variants"]} == {
            "Auto: Fahrzeug"
        }
        loaded = _load(config)
        assert loaded.projects["Car Configurator"].agents["test_case_set_reviewer"].class_path == (
            REVIEWER_CLASS
        )

    def test_an_existing_fork_is_renamed_and_completed(self, tmp_path, legacy_prompts):
        source = legacy_prompts / "de" / "test_case_set_reviewer"
        fork = legacy_prompts / "de" / "test_case_set_reviewer__car"
        shutil.copytree(source, fork)
        body = (
            LEGACY_AGENTS
            + f"""
[{CONFIG_PREFIX}.projects.Car.agents.test_case_set_reviewer.prompt]
file = "de/test_case_set_reviewer__car/prompt.yaml"
"""
        )
        config = _write_config(tmp_path, body, legacy_prompts)

        migrate_config_file(config, CONFIG_PREFIX)

        block = _section(config)["projects"]["Car"]["agents"]["test_case_set_reviewer"]
        assert block == {"agent_file": "de/test_case_set_reviewer__car/agent.yaml"}
        data = yaml.safe_load((fork / "agent.yaml").read_text(encoding="utf-8"))
        assert (data["endpoint_path"], data["class_path"]) == ("/reviews", REVIEWER_CLASS)


class TestShippedDefinitions:
    def test_a_disagreement_with_the_package_stops_and_changes_nothing(self, tmp_path):
        config = _write_config(tmp_path, LEGACY_AGENTS, prompts_dir=None)
        original = config.read_text(encoding="utf-8")

        with pytest.raises(MigrationError, match="prompts_dir"):
            migrate_config_file(config, CONFIG_PREFIX)

        assert config.read_text(encoding="utf-8") == original
        assert not list(tmp_path.glob("config.toml.bak-*"))

    def test_values_that_match_the_package_are_only_dropped_from_the_config(self, tmp_path):
        body = f'''
[{CONFIG_PREFIX}.agents.test_case_set_describer]
enabled = true
endpoint_path = "/test-case-set-descriptions"
class_path = "{DESCRIBER_CLASS}"

[{CONFIG_PREFIX}.agents.test_case_set_describer.prompt]
file = "test_case_set_describer/prompt.yaml"
'''
        config = _write_config(tmp_path, body, prompts_dir=None)

        assert migrate_config_file(config, CONFIG_PREFIX) is True

        assert _section(config)["agents"]["test_case_set_describer"] == {
            "enabled": True,
            "agent_file": "test_case_set_describer/agent.yaml",
        }

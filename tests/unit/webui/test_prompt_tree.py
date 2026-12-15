import textwrap
from pathlib import Path

import pytest

from testbench_ai_service.webui.prompts import build_tree
from tests.unit.webui.agent_yaml import agent_yaml

VALID = agent_yaml(
    textwrap.dedent(
        """
    name: "Erklärer"
    default_model: "gpt-5.5"
    default_variant: "A"
    variants:
      - name: "A"
        messages:
          - role: "system"
            text: "hallo"
    """
    ).strip(),
    "explainer",
)

#: The minimal shape build_write_set/AppConfig accepts -- one variant, one
#: inline message. Used where a test's prompt content is otherwise irrelevant.
MINIMAL_PROMPT = VALID


@pytest.fixture
def prompts_dir(tmp_path):
    for lang in ("de", "en"):
        agent = tmp_path / lang / "explainer"
        agent.mkdir(parents=True)
        (agent / "agent.yaml").write_text(VALID, encoding="utf-8")
    return tmp_path


def test_lists_every_language(prompts_dir):
    tree = build_tree(prompts_dir)
    assert [lang.lang for lang in tree.languages] == ["de", "en"]


def test_lists_the_agent_with_its_variants(prompts_dir):
    entry = build_tree(prompts_dir).languages[0].prompts[0]
    assert entry.agent == "explainer"
    assert entry.name == "Erklärer"
    assert entry.variants == ["A"]
    assert entry.ok is True


def test_the_file_is_relative_to_prompts_dir(prompts_dir):
    entry = build_tree(prompts_dir).languages[0].prompts[0]
    assert entry.file == "de/explainer/agent.yaml"


def test_a_broken_prompt_is_listed_as_not_ok(prompts_dir):
    (prompts_dir / "de" / "explainer" / "agent.yaml").write_text(": not yaml", encoding="utf-8")
    entry = build_tree(prompts_dir).languages[0].prompts[0]
    assert entry.ok is False
    assert entry.error
    assert entry.variants == []


def test_a_broken_prompt_does_not_hide_the_others(prompts_dir):
    broken = prompts_dir / "de" / "broken"
    broken.mkdir()
    (broken / "agent.yaml").write_text("name: [unclosed", encoding="utf-8")
    agents = {e.agent for e in build_tree(prompts_dir).languages[0].prompts}
    assert agents == {"explainer", "broken"}


def test_a_directory_without_an_agent_yaml_is_skipped(prompts_dir):
    (prompts_dir / "de" / "not_an_agent").mkdir()
    agents = {e.agent for e in build_tree(prompts_dir).languages[0].prompts}
    assert agents == {"explainer"}


def test_a_directory_holding_only_a_legacy_prompt_yaml_is_skipped(prompts_dir):
    """The agent definition is ``agent.yaml`` now (ADR 0004); the startup migration
    renames ``prompt.yaml``, so a leftover one is not an agent."""
    legacy = prompts_dir / "de" / "legacy"
    legacy.mkdir()
    (legacy / "prompt.yaml").write_text(VALID, encoding="utf-8")
    agents = {e.agent for e in build_tree(prompts_dir).languages[0].prompts}
    assert agents == {"explainer"}


def test_loose_files_at_the_top_level_are_not_languages(prompts_dir):
    (prompts_dir / "agent.schema.json").write_text("{}", encoding="utf-8")
    assert [lang.lang for lang in build_tree(prompts_dir).languages] == ["de", "en"]


def test_a_missing_prompts_dir_is_an_empty_tree(tmp_path):
    assert build_tree(tmp_path / "absent").languages == []


def test_a_tree_entry_names_the_config_keys_that_use_it(tmp_path):
    agent = tmp_path / "de" / "explainer"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text(MINIMAL_PROMPT, encoding="utf-8")

    tree = build_tree(
        tmp_path,
        {
            "agents": {"explainer": {"agent_file": "explainer/agent.yaml"}},
            "projects": {
                "Car Configurator": {
                    "agents": {"explainer": {"agent_file": "de/explainer/agent.yaml"}}
                }
            },
        },
    )
    entry = tree.languages[0].prompts[0]
    assert {(u.agent, u.project) for u in entry.used_by} == {
        ("explainer", None),
        ("explainer", "Car Configurator"),
    }


def test_a_tree_without_a_config_still_lists_its_prompts(tmp_path):
    agent = tmp_path / "de" / "explainer"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text(MINIMAL_PROMPT, encoding="utf-8")

    tree = build_tree(tmp_path, None)
    assert tree.languages[0].prompts[0].used_by == []


def test_used_by_survives_a_relative_prompts_dir(tmp_path, monkeypatch):
    """Important 2: resolve_prompt_file always returns a RESOLVED path (it goes
    through resolve_within -> Path.resolve()), but build_tree's own
    prompt_path came from an unresolved base -- config.toml's prompts_dir need
    only exist(), not be absolute. Comparing an unresolved prompt_path against
    a resolved candidate silently drops every used_by under a relative (or
    symlinked) prompts_dir, with no error anywhere.
    """
    prompts_root = tmp_path / "prompts"
    agent = prompts_root / "de" / "explainer"
    agent.mkdir(parents=True)
    (agent / "agent.yaml").write_text(MINIMAL_PROMPT, encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    relative = Path("prompts")
    tree = build_tree(relative, {"agents": {"explainer": {"agent_file": "explainer/agent.yaml"}}})
    entry = tree.languages[0].prompts[0]
    assert [(u.agent, u.project) for u in entry.used_by] == [("explainer", None)]


def test_used_by_does_not_bleed_into_the_other_language(prompts_dir):
    """A matcher indistinguishable from `return True` would pass every other
    used_by test here, since each of them has exactly one candidate prompt.
    The two-language fixture is what actually exercises the matcher's
    specificity: the config below resolves to `de/explainer/agent.yaml`
    only, so `en/explainer` -- a distinct file, same agent key -- must come
    back with an empty `used_by`.
    """
    tree = build_tree(
        prompts_dir, {"agents": {"explainer": {"agent_file": "explainer/agent.yaml"}}}
    )
    by_lang = {language.lang: language.prompts[0] for language in tree.languages}
    assert [(u.agent, u.project) for u in by_lang["de"].used_by] == [("explainer", None)]
    assert by_lang["en"].used_by == []

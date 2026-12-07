import pytest

from testbench_ai_service.webui.prompt_refs import variant_references


def test_the_global_agents_table_references_no_variant():
    """ADR 0004: the global ``prompt.variant`` left ``config.toml``; the agent
    definition's ``default_variant`` is the default, and the editor keeps that
    valid itself."""
    disk = {"agents": {"defect_explainer": {"variant": "Detailed"}}}
    assert variant_references("defect_explainer", disk) == []


def test_finds_a_project_override_reference():
    """ProjectAgentConfig.variant is a free string resolved at runtime."""
    disk = {"projects": {"Alpha": {"agents": {"defect_explainer": {"variant": "Short"}}}}}
    refs = variant_references("defect_explainer", disk)
    assert [(r.agent, r.project, r.variant) for r in refs] == [
        ("defect_explainer", "Alpha", "Short")
    ]


def test_finds_every_project_at_once():
    disk = {
        "agents": {"a": {"enabled": True}},
        "projects": {
            "P": {"agents": {"a": {"variant": "P1"}}},
            "Q": {"agents": {"a": {"variant": "Q1"}}},
        },
    }
    assert {(r.project, r.variant) for r in variant_references("a", disk)} == {
        ("P", "P1"),
        ("Q", "Q1"),
    }


def test_the_old_nested_prompt_variant_is_not_a_reference():
    """Only the flat ``variant`` key counts; a leftover ``prompt`` table is migrated away."""
    disk = {"projects": {"P": {"agents": {"a": {"prompt": {"variant": "Old"}}}}}}
    assert variant_references("a", disk) == []


def test_ignores_other_agents():
    disk = {"projects": {"P": {"agents": {"other": {"variant": "X"}}}}}
    assert variant_references("a", disk) == []


def test_an_agent_with_no_variant_key_contributes_nothing():
    disk = {"projects": {"P": {"agents": {"a": {"agent_file": "de/a__p/agent.yaml"}}}}}
    assert variant_references("a", disk) == []


@pytest.mark.parametrize(
    "disk",
    [
        {"agents": "not-a-table"},
        {"agents": {"a": "not-a-table"}},
        {"projects": "not-a-table"},
        {"projects": {"P": "not-a-table"}},
        {"projects": {"P": {"agents": "not-a-table"}}},
        {"projects": {"P": {"agents": {"a": "not-a-table"}}}},
        {"projects": {"P": {"agents": {"a": {"variant": 17}}}}},
        {"projects": {"P": {"agents": {"a": {"variant": None}}}}},
        {"projects": {"P": {"agents": {"a": {"variant": "  "}}}}},
        {},
    ],
)
def test_unvalidated_toml_shapes_cost_a_check_not_a_crash(disk):
    """`disk` is raw TOML. A bad shape must not raise."""
    assert variant_references("a", disk) == []

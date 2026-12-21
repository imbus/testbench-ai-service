import pytest

from testbench_ai_service.llm import families
from testbench_ai_service.llm.base import RoutingFamily
from testbench_ai_service.llm.families import (
    BUILTIN_FAMILIES,
    bare_model_name,
    family_defaults,
    family_settings,
)

CHAT = RoutingFamily.CHAT
REASONING = RoutingFamily.REASONING
BUDGET = RoutingFamily.BUDGET
ADAPTIVE = RoutingFamily.ADAPTIVE
FALLBACK = RoutingFamily.FALLBACK


def effective(family, service="openai", **settings):
    """Defaults, then the given settings, then the family's translation."""
    return family_settings(family, {**family_defaults(family, service), **settings})


class TestDefaultsAreTheOldRequests:
    def test_chat(self):
        assert effective(CHAT) == {"temperature": 0, "openai_store": False}

    def test_reasoning(self):
        assert effective(REASONING) == {"openai_reasoning_effort": "medium", "openai_store": False}

    def test_budget(self):
        assert effective(BUDGET, "anthropic") == {
            "anthropic_thinking": {"type": "enabled", "budget_tokens": 4096},
            "max_tokens": 8192,
        }

    def test_adaptive(self):
        assert effective(ADAPTIVE, "anthropic") == {
            "anthropic_thinking": {"type": "adaptive"},
            "anthropic_effort": "high",
            "max_tokens": 16000,
        }

    def test_anthropic_fallback(self):
        assert effective(FALLBACK, "anthropic") == {"max_tokens": 4096}

    @pytest.mark.parametrize("service", ["openai", "azure_openai", "ollama", "custom"])
    def test_other_fallbacks_get_nothing(self, service):
        assert effective(FALLBACK, service) == {}


class TestSettingsOverrideDefaults:
    @pytest.mark.parametrize(("level", "budget"), [("low", 2048), ("high", 8192), ("xhigh", 4096)])
    def test_thinking_level_picks_the_budget(self, level, budget):
        result = effective(BUDGET, "anthropic", thinking=level)
        assert result["anthropic_thinking"] == {"type": "enabled", "budget_tokens": budget}

    def test_max_tokens_below_the_budget_is_raised(self):
        result = effective(BUDGET, "anthropic", thinking="high", max_tokens=4000)
        assert result["max_tokens"] == 8192 + 1024

    def test_temperature_is_dropped_with_thinking(self):
        assert "temperature" not in effective(BUDGET, "anthropic", temperature=0.2)
        assert "temperature" not in effective(ADAPTIVE, "anthropic", temperature=0.2)

    def test_adaptive_effort_follows_thinking(self):
        assert effective(ADAPTIVE, "anthropic", thinking="low")["anthropic_effort"] == "low"
        assert effective(ADAPTIVE, "anthropic", thinking=True)["anthropic_effort"] == "high"

    def test_reasoning_effort_follows_thinking(self):
        assert effective(REASONING, thinking="high")["openai_reasoning_effort"] == "high"
        assert effective(REASONING, thinking=True)["openai_reasoning_effort"] == "medium"

    def test_thinking_off_is_left_to_pydantic_ai(self):
        result = effective(BUDGET, "anthropic", thinking=False)
        assert result["thinking"] is False
        assert "anthropic_thinking" not in result

    def test_explicit_provider_key_wins(self):
        own = {"type": "enabled", "budget_tokens": 1500}
        result = effective(BUDGET, "anthropic", anthropic_thinking=own)
        assert result["anthropic_thinking"] == own

    def test_chat_temperature_can_be_changed(self):
        assert effective(CHAT, temperature=0.7)["temperature"] == 0.7

    def test_thinking_on_a_fallback_model_goes_to_pydantic_ai(self):
        assert effective(FALLBACK, "ollama", thinking="high") == {"thinking": "high"}


def test_bare_model_name_drops_only_the_prefix():
    assert bare_model_name("openai:gpt-4o") == "gpt-4o"
    assert bare_model_name("ollama:qwen3:8b") == "qwen3:8b"
    assert bare_model_name("gpt-4o") == "gpt-4o"


def test_every_builtin_model_has_one_family():
    assert BUILTIN_FAMILIES["gpt-4o"] is CHAT
    assert BUILTIN_FAMILIES["gpt-5"] is REASONING
    assert BUILTIN_FAMILIES["claude-sonnet-4-5"] is BUDGET
    assert BUILTIN_FAMILIES["claude-sonnet-4-6"] is ADAPTIVE


def test_the_family_sets_are_disjoint():
    sets = [
        families.CHAT_MODELS,
        families.REASONING_MODELS,
        families.BUDGET_THINKING_MODELS,
        families.ADAPTIVE_THINKING_MODELS,
    ]
    assert sum(len(s) for s in sets) == len(BUILTIN_FAMILIES)

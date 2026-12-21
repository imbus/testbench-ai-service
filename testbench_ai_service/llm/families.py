"""Model families: which models share which default settings (ADR 0005).

A model family no longer decides where a request goes, only the settings a
model gets when nobody configured them. The defaults are written with the
unified pydantic-ai keys (``thinking``, ``temperature``, ``max_tokens``) so an
operator's ``thinking = "high"`` overrides them like any other setting; just
before the request, ``family_settings`` turns ``thinking`` into the exact
provider values the old per-provider clients sent.
"""

from typing import Any

from testbench_ai_service.llm.base import RoutingFamily

CHAT_MODELS: frozenset[str] = frozenset(
    {
        "gpt-4.1",
        "gpt-4.1-2025-04-14",
        "gpt-4.1-mini",
        "gpt-4.1-mini-2025-04-14",
        "gpt-4.1-nano",
        "gpt-4.1-nano-2025-04-14",
        "gpt-4o",
        "gpt-4o-2024-05-13",
        "gpt-4o-2024-08-06",
        "gpt-4o-2024-11-20",
        "gpt-4o-mini",
        "gpt-4o-mini-2024-07-18",
    }
)

REASONING_MODELS: frozenset[str] = frozenset(
    {
        "gpt-5",
        "gpt-5-2025-08-07",
        "gpt-5-codex",
        "gpt-5-mini",
        "gpt-5-mini-2025-08-07",
        "gpt-5-nano",
        "gpt-5-nano-2025-08-07",
        "gpt-5-pro",
        "gpt-5-pro-2025-10-06",
        "gpt-5.1",
        "gpt-5.1-2025-11-13",
        "gpt-5.1-codex",
        "gpt-5.1-codex-max",
        "gpt-5.1-codex-mini",
        "gpt-5.2",
        "gpt-5.2-2025-12-11",
        "gpt-5.2-codex",
        "gpt-5.2-pro",
        "gpt-5.2-pro-2025-12-11",
        "gpt-5.3-codex",
        "gpt-5.4",
        "gpt-5.4-2026-03-05",
        "gpt-5.4-mini",
        "gpt-5.4-mini-2026-03-17",
        "gpt-5.4-nano",
        "gpt-5.4-nano-2026-03-17",
        "gpt-5.4-pro",
        "gpt-5.4-pro-2026-03-05",
        "gpt-5.5",
        "gpt-5.5-2026-04-23",
        "gpt-5.5-pro",
        "gpt-5.5-pro-2026-04-23",
        "gpt-5.6-luna",
        "gpt-5.6-sol",
        "gpt-5.6-terra",
        "gpt-6-astra",
        "gpt-6-luna",
        "gpt-6-sol",
        "gpt-6.1-sol",
        "gpt-6.1-terra",
    }
)

BUDGET_THINKING_MODELS: frozenset[str] = frozenset(
    {
        "claude-haiku-4-5",
        "claude-haiku-4-5-20251001",
        "claude-opus-4-5",
        "claude-opus-4-5-20251101",
        "claude-sonnet-4-5",
        "claude-sonnet-4-5-20250929",
    }
)

ADAPTIVE_THINKING_MODELS: frozenset[str] = frozenset(
    {
        "claude-fable-5",
        "claude-fable-5-1",
        "claude-haiku-5-5",
        "claude-opus-4-6",
        "claude-opus-4-7",
        "claude-opus-4-8",
        "claude-opus-5",
        "claude-opus-5-5",
        "claude-sonnet-4-6",
        "claude-sonnet-5",
        "claude-sonnet-5-5",
    }
)

#: Every built-in model, mapped to its family.
BUILTIN_FAMILIES: dict[str, RoutingFamily] = {
    **dict.fromkeys(CHAT_MODELS, RoutingFamily.CHAT),
    **dict.fromkeys(REASONING_MODELS, RoutingFamily.REASONING),
    **dict.fromkeys(BUDGET_THINKING_MODELS, RoutingFamily.BUDGET),
    **dict.fromkeys(ADAPTIVE_THINKING_MODELS, RoutingFamily.ADAPTIVE),
}

# The budget for each thinking level of a budget-thinking model, as the
# Anthropic client sent it; any other level gets the medium budget.
_THINKING_BUDGETS = {"low": 2048, "medium": 4096, "high": 8192}
_DEFAULT_BUDGET = _THINKING_BUDGETS["medium"]
_ADAPTIVE_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})


def bare_model_name(model: str) -> str:
    """*model* without its "<provider>:" prefix."""
    return model.split(":", 1)[1] if ":" in model else model


def family_defaults(family: RoutingFamily, service: str) -> dict[str, Any]:
    """The settings a model of *family* gets when nobody configured them.

    *service* is the service the model runs on (see ``service_name``); only the
    fallback family's defaults depend on it.
    """
    if family is RoutingFamily.CHAT:
        return {"temperature": 0, "openai_store": False}
    if family is RoutingFamily.REASONING:
        return {"thinking": "medium", "openai_store": False}
    if family is RoutingFamily.BUDGET:
        return {"thinking": "medium", "max_tokens": 8192}
    if family is RoutingFamily.ADAPTIVE:
        return {"thinking": "high", "max_tokens": 16000}
    if service == "anthropic":
        return {"max_tokens": 4096}
    return {}


def family_settings(family: RoutingFamily, settings: dict[str, Any]) -> dict[str, Any]:
    """Turn the unified ``thinking`` in *settings* into the values the old clients sent.

    A provider-specific key set explicitly (e.g. ``anthropic_thinking``) wins
    and is left untouched; ``thinking = false`` is left to pydantic-ai, which
    switches thinking off. Families without thinking are returned unchanged.
    """
    thinking = settings.get("thinking")
    if thinking is None or thinking is False:
        return settings
    result = dict(settings)

    if family is RoutingFamily.REASONING:
        if "openai_reasoning_effort" not in result:
            result.pop("thinking")
            result["openai_reasoning_effort"] = "medium" if thinking is True else thinking
        return result

    if family is RoutingFamily.BUDGET:
        if "anthropic_thinking" not in result:
            result.pop("thinking")
            budget = _THINKING_BUDGETS.get(thinking, _DEFAULT_BUDGET)
            result["anthropic_thinking"] = {"type": "enabled", "budget_tokens": budget}
            result.pop("temperature", None)
            if result.get("max_tokens", 8192) <= budget:
                result["max_tokens"] = budget + 1024
        return result

    if family is RoutingFamily.ADAPTIVE:
        if "anthropic_thinking" not in result:
            result.pop("thinking")
            result["anthropic_thinking"] = {"type": "adaptive"}
            result.pop("temperature", None)
            if "anthropic_effort" not in result:
                result["anthropic_effort"] = thinking if thinking in _ADAPTIVE_EFFORTS else "high"
        return result

    return settings

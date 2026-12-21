from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any, Generic, TypeVar

from testbench_ai_service.models.prompt import Message

T = TypeVar("T")


class LLMProvider(str, Enum):
    OPENAI = "openai"
    AZURE_OPENAI = "azure_openai"
    ANTHROPIC = "anthropic"
    PYDANTIC_AI = "pydantic_ai"
    CUSTOM = "custom"

    def __str__(self):
        return self.value


class AzureAuthMethod(str, Enum):
    API_KEY = "api_key"
    ENTRA_ID = "entra_id"

    def __str__(self):
        return self.value


class RoutingFamily(str, Enum):
    """How a client shapes the request for a given model.

    Lives in ``base`` rather than in ``routing`` so the clients can name a
    family without importing ``routing``, which imports them back.
    """

    CHAT = "chat"
    REASONING = "reasoning"
    ADAPTIVE = "adaptive"
    BUDGET = "budget"
    FALLBACK = "fallback"

    def __str__(self):
        return self.value


@dataclass(frozen=True)
class TokenUsage:
    """What one call consumed, as the provider reported it.

    ``input_tokens`` counts every prompt token, cached or not -- Anthropic
    reports cache reads and writes separately, and they are summed here so
    both providers mean the same thing. ``reasoning_tokens`` is a subset of
    ``output_tokens`` for both providers, and ``None`` when not reported.
    """

    input_tokens: int
    output_tokens: int
    reasoning_tokens: int | None = None


@dataclass(frozen=True)
class LLMResult:
    """The response text plus its usage, ``None`` when the provider gave none."""

    text: str
    usage: TokenUsage | None = None


@dataclass(frozen=True)
class StructuredResult(Generic[T]):
    """A validated answer, with the usage and number of all requests it took."""

    output: T
    usage: TokenUsage | None = None
    requests: int = 1


@dataclass(frozen=True)
class ToolLimits:
    """How far one tool loop may go for one item (ADR 0006)."""

    max_requests: int
    max_tool_calls: int


@dataclass(frozen=True)
class ToolLoopResult(Generic[T]):
    """The answer of a tool loop, with the usage, model requests and tool calls it took."""

    output: T
    usage: TokenUsage | None = None
    requests: int = 1
    tool_calls: int = 0
    #: The tools the model called, in order, once per call.
    tools_called: tuple[str, ...] = ()


class ToolLoopLimitError(RuntimeError):
    """A tool loop reached a limit before the model answered; the item gets no answer."""


class ToolsNotSupportedError(RuntimeError):
    """The model or client cannot call tools, but the prompt step names some."""


def attach_spent_usage(error: Exception, usage: TokenUsage | None) -> None:
    """Note on *error* what the answers before it consumed, for whoever counts tokens."""
    error._llm_spent_usage = usage  # type: ignore[attr-defined]


def spent_usage(error: Exception) -> TokenUsage | None:
    """What a failed call consumed nonetheless, ``None`` when nothing was noted."""
    usage = getattr(error, "_llm_spent_usage", None)
    return usage if isinstance(usage, TokenUsage) else None


def token_count(value: object) -> int | None:
    """*value* if it is a token count, else ``None``.

    Usage objects come from the SDKs, but an OpenAI-compatible endpoint or an
    older API version may leave a field out; a missing count must read as
    "not reported", never as an error after the call already succeeded.
    """
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class LLMClient(ABC):
    @abstractmethod
    def __init__(self, api_key: str | None = None, *args, **kwargs):
        """
        Initialize the client with optional API key and other provider-specific params.

        Args:
            api_key: API key or None if authentication is not required.
            *args: Additional positional arguments.
            **kwargs: Provider-specific keyword arguments.
        """

    @abstractmethod
    async def query_llm(self, model: str, messages: list[Message], *args, **kwargs) -> str:
        """
        Send a query to the LLM and return the generated response.

        Args:
            model: The model identifier to use for the query.
            messages: A list of messages, e.g., [Message(role="user", content="Hello")].
            *args: Additional positional arguments.
            **kwargs: Provider-specific keyword arguments.

        Returns:
            Response text from the LLM.
        """

    async def query_llm_with_usage(
        self, model: str, messages: list[Message], *args, **kwargs
    ) -> LLMResult:
        """
        Like ``query_llm``, but also return the token usage of the call.

        The default reports no usage, so a custom client that implements only
        ``query_llm`` keeps working. The built-in clients override this.
        """
        return LLMResult(text=await self.query_llm(model, messages, *args, **kwargs))

    def supports_structured_output(self, model: str) -> bool:
        """
        Whether ``query_structured_with_usage`` works for ``model``.

        A client that says no is asked for JSON in the prompt instead, see
        ``utils.structured_output.query_structured``.
        """
        return False

    async def query_structured_with_usage(
        self, model: str, messages: list[Message], output_type: type[T], **kwargs: Any
    ) -> StructuredResult[T]:
        """
        Query the LLM for an answer validated as ``output_type``, sending its schema along.

        Raises:
            StructuredOutputError: The LLM gave no valid answer.
        """
        raise NotImplementedError(f"{type(self).__name__} has no structured output.")

    async def run_tool_loop(
        self,
        model: str,
        messages: list[Message],
        *,
        toolsets: Sequence[Any],
        deps: Any,
        limits: ToolLimits,
        output_type: type[T] | None = None,
        **kwargs: Any,
    ) -> ToolLoopResult[Any]:
        """
        Let ``model`` answer ``messages`` while it may call the tools of ``toolsets``.

        The model is asked, calls tools, is asked again with their results, and so
        on until it answers -- as text, or as ``output_type`` when given.

        Raises:
            ToolLoopLimitError: ``limits`` were reached first.
            ToolsNotSupportedError: This client cannot call tools.
        """
        raise ToolsNotSupportedError(
            f"{type(self).__name__} cannot call tools, but the prompt step names tools. "
            "Use a pydantic-ai model instead (ADR 0005)."
        )

    @abstractmethod
    async def close(self):
        """
        Close the client and release any allocated resources or connections.
        """


class NoLLMClient(LLMClient):
    """Stand-in handed to agents that do not use an LLM (``Agent.USES_LLM = False``)."""

    def __init__(self, api_key: str | None = None, *args, **kwargs):
        pass

    async def query_llm(self, model: str, messages: list[Message], *args, **kwargs) -> str:
        raise RuntimeError("This agent does not use an LLM.")

    async def close(self):
        pass

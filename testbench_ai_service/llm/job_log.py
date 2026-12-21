"""Puts every LLM call of a job on the job page: when it was sent, and what came back."""

import itertools
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, TypeVar

from pydantic import BaseModel

from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.llm.base import (
    LLMClient,
    LLMResult,
    StructuredResult,
    TokenUsage,
    ToolLoopResult,
    spent_usage,
)
from testbench_ai_service.log import _scrub_credentials
from testbench_ai_service.models.prompt import Message

T = TypeVar("T")

#: What the running code asks the model, e.g. the answer schema of a prompt step.
_purpose: ContextVar[str | None] = ContextVar("llm_purpose", default=None)


@contextmanager
def llm_purpose(purpose: str) -> Iterator[None]:
    """Name what the LLM calls inside the block ask for, in their job log lines."""
    token = _purpose.set(purpose)
    try:
        yield
    finally:
        _purpose.reset(token)


def _tokens(usage: TokenUsage | None) -> str:
    if usage is None:
        return "no token usage reported"
    return f"{usage.input_tokens} input / {usage.output_tokens} output tokens"


def _describe_structured(result: StructuredResult[Any]) -> str:
    output = result.output
    text = output.model_dump_json() if isinstance(output, BaseModel) else str(output)
    corrected = f", {result.requests} requests" if result.requests > 1 else ""
    return f"{len(text)} characters, {_tokens(result.usage)}{corrected}"


def _tools_used(names: tuple[str, ...]) -> str:
    """'no tool called', or each tool once with how often it was called."""
    if not names:
        return "no tool called"
    counts = Counter(names)
    listed = ", ".join(
        name if count == 1 else f"{name} \u00d7{count}" for name, count in counts.items()
    )
    return f"{len(names)} tool calls: {listed}"


def _describe_loop(result: ToolLoopResult[Any]) -> str:
    output = result.output
    text = output.model_dump_json() if isinstance(output, BaseModel) else str(output)
    return (
        f"{len(text)} characters, {_tokens(result.usage)}, "
        f"{result.requests} requests, {_tools_used(result.tools_called)}"
    )


class JobLoggingClient(LLMClient):
    """An LLM client that writes one job log line per request and one per answer.

    The lines go to the job only, not to the service log: a run makes many calls,
    and the service log already has them at debug level. Calls are numbered per
    run, so the answer of a call can be found among parallel ones.
    """

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self._numbers = itertools.count(1)

    async def query_llm(self, model: str, messages: list[Message], **kwargs: Any) -> str:
        result = await self.query_llm_with_usage(model=model, messages=messages, **kwargs)
        return result.text

    async def query_llm_with_usage(
        self, model: str, messages: list[Message], **kwargs: Any
    ) -> LLMResult:
        return await self._logged(
            model,
            messages,
            lambda: self.inner.query_llm_with_usage(model=model, messages=messages, **kwargs),
            lambda result: f"{len(result.text)} characters, {_tokens(result.usage)}",
        )

    def supports_structured_output(self, model: str) -> bool:
        return self.inner.supports_structured_output(model)

    async def query_structured_with_usage(
        self, model: str, messages: list[Message], output_type: type[T], **kwargs: Any
    ) -> StructuredResult[T]:
        return await self._logged(
            model,
            messages,
            lambda: self.inner.query_structured_with_usage(
                model=model, messages=messages, output_type=output_type, **kwargs
            ),
            _describe_structured,
        )

    async def run_tool_loop(
        self, model: str, messages: list[Message], **kwargs: Any
    ) -> ToolLoopResult[Any]:
        """One request line and one answer line for the loop; each tool call logs itself."""
        return await self._logged(
            model,
            messages,
            lambda: self.inner.run_tool_loop(model, messages, **kwargs),
            _describe_loop,
            kind="Tool loop",
        )

    async def _logged(
        self,
        model: str,
        messages: list[Message],
        call: Callable[[], Awaitable[T]],
        describe: Callable[[T], str],
        *,
        kind: str = "AI call",
    ) -> T:
        """Await *call* between its request line and its answer or error line."""
        purpose = _purpose.get()
        label = f"{kind} #{next(self._numbers)}" + (f" ({purpose})" if purpose else "")
        size = sum(len(message.content) for message in messages)
        job = current_job()
        job.log("info", f"{label}: sent to {model}, {len(messages)} messages, {size} characters")
        start = time.perf_counter()
        try:
            result = await call()
        except Exception as error:
            seconds = time.perf_counter() - start
            usage = spent_usage(error)
            spent = f", {_tokens(usage)}" if usage is not None else ""
            job.log(
                "error",
                _scrub_credentials(f"{label}: failed after {seconds:.1f} s{spent}: {error!r}"),
            )
            raise
        seconds = time.perf_counter() - start
        job.log(
            "info",
            f"{label}: answer after {seconds:.1f} s, {describe(result)}",
        )
        return result

    async def close(self) -> None:
        """Nothing to release: whoever made ``inner`` closes it."""

    def __getattr__(self, name: str) -> Any:
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

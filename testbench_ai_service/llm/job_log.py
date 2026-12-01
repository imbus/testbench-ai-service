"""Puts every LLM call of a job on the job page: when it was sent, and what came back."""

import itertools
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.llm.base import LLMClient, LLMResult, TokenUsage
from testbench_ai_service.log import _scrub_credentials
from testbench_ai_service.models.prompt import Message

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
        purpose = _purpose.get()
        label = f"AI call #{next(self._numbers)}" + (f" ({purpose})" if purpose else "")
        size = sum(len(message.content) for message in messages)
        job = current_job()
        job.log("info", f"{label}: sent to {model}, {len(messages)} messages, {size} characters")
        start = time.perf_counter()
        try:
            result = await self.inner.query_llm_with_usage(model=model, messages=messages, **kwargs)
        except Exception as error:
            seconds = time.perf_counter() - start
            job.log(
                "error", _scrub_credentials(f"{label}: failed after {seconds:.1f} s: {error!r}")
            )
            raise
        seconds = time.perf_counter() - start
        job.log(
            "info",
            f"{label}: answer after {seconds:.1f} s, {len(result.text)} characters, "
            f"{_tokens(result.usage)}",
        )
        return result

    async def close(self) -> None:
        """Nothing to release: whoever made ``inner`` closes it."""

    def __getattr__(self, name: str) -> Any:
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

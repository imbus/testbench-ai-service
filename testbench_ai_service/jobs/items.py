"""Run the items of a multi-item agent so that one failing item does not fail the job.

An agent either awaits one task per item with ``gather_items``, or runs its
items through its job steps phase by phase: ``each`` runs one phase for all
items at once and keeps an item's exception as its result, the agent leaves
the failed items out of the next phase and reports them with
``report_failures`` at the end.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.jobs.models import describe_error
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import get_translation

_ERROR_LIMIT = 200

T = TypeVar("T")
R = TypeVar("R")


async def each(
    items: Sequence[T],
    work: Callable[[T], Awaitable[R]],
    on_done: Callable[[int, int], Awaitable[None]] | None = None,
) -> list[R | Exception]:
    """Run *work* on all *items* at once; the result of a failed item is its exception.

    *on_done* is called with ``(done, total)`` after each item, e.g. to show
    the progress of the running step. The calls run one after another, in the
    order of *done*: a slow report must not be overwritten by an older one.
    """
    total = len(items)
    done = 0
    # FIFO, and taken right after counting: the reports land in the order of *done*.
    reporting = asyncio.Lock()

    async def run(item: T) -> R:
        nonlocal done
        try:
            return await work(item)
        finally:
            done += 1
            if on_done is not None:
                count = done
                async with reporting:
                    await on_done(count, total)

    results = await asyncio.gather(*(run(item) for item in items), return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, Exception):
            raise result
    return results  # type: ignore[return-value]


async def report_failures(
    failures: Sequence[tuple[str, Exception]], total: int, language: LanguageOption
) -> None:
    """Warn on the current job for each failed item ``(label, error)`` of *total*.

    Only when every item failed is the job ended as failed. The agents have
    logged the details of each failure already.
    """
    for label, error in failures:
        message = get_translation(
            "jobs.item_failed",
            language,
            item=label,
            error=describe_error(error)[:_ERROR_LIMIT],
        )
        await current_job().warn(message)
    if total and len(failures) == total:
        message = get_translation("jobs.all_items_failed", language, count=total)
        await current_job().fail(message)


async def gather_items(
    items: Sequence[tuple[str, Awaitable[object]]], language: LanguageOption
) -> None:
    """Await all *items* ``(label, awaitable)``; report failures on the current job.

    Each failed item adds a warning to the job. Only when every item failed
    is the job ended as failed. The run itself returns normally in both cases.
    """
    if not items:
        return

    async def wait(awaitable: Awaitable[object]) -> object:
        return await awaitable

    results = await each([awaitable for _, awaitable in items], wait)
    failures = [
        (label, result)
        for (label, _), result in zip(items, results, strict=True)
        if isinstance(result, Exception)
    ]
    await report_failures(failures, len(items), language)

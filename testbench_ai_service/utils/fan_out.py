"""Run the same work for many items at once, without one failure stopping the rest."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

I = TypeVar("I")  # noqa: E741 - the item type
R = TypeVar("R")

#: Called after each finished item with how many are done and how many there are.
OnDone = Callable[[int, int], Awaitable[None]]


async def fan_out(
    items: Sequence[I],
    work: Callable[[I], Awaitable[R]],
    *,
    max_parallel: int,
    on_done: OnDone | None = None,
) -> list[R | Exception]:
    """Run *work* for every item, at most *max_parallel* at a time.

    An item whose work raises does not stop the others: its exception takes the
    place of its result, and the caller decides what a failed item means.

    Args:
        items: What to work on.
        work: The coroutine function run once per item.
        max_parallel: Most items worked on at the same time.
        on_done: Awaited after each item, failed or not, with the number of
            finished items and the total. The calls never overlap and count
            upwards, so it can report progress as it is.

    Returns:
        One entry per item, in the order of *items*: the result of its work, or
        the ``Exception`` it raised.
    """
    semaphore = asyncio.Semaphore(max_parallel)
    reporting = asyncio.Lock()
    total = len(items)
    done = 0

    async def run(item: I) -> R | Exception:
        nonlocal done
        outcome: R | Exception
        async with semaphore:
            try:
                outcome = await work(item)
            except Exception as error:
                outcome = error
        if on_done is not None:
            # Without the lock a later count could be reported before an earlier one.
            async with reporting:
                done += 1
                await on_done(done, total)
        return outcome

    return list(await asyncio.gather(*(run(item) for item in items)))


def results_or_raise(outcomes: Sequence[R | Exception]) -> list[R]:
    """The results of :func:`fan_out`, for a caller that tolerates no failed item.

    Raises:
        Exception: The first exception among *outcomes*.
    """
    results: list[R] = []
    for outcome in outcomes:
        if isinstance(outcome, Exception):
            raise outcome
        results.append(outcome)
    return results

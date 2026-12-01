"""Working on many items at once, without one failure stopping the rest."""

import asyncio

import pytest

from testbench_ai_service.utils.fan_out import fan_out, results_or_raise


async def test_the_results_come_back_in_the_order_of_the_items():
    async def work(item):
        await asyncio.sleep(0.01 * (3 - item))  # the last item finishes first
        return item * 10

    assert await fan_out([1, 2, 3], work, max_parallel=3) == [10, 20, 30]


async def test_a_failed_item_yields_its_exception_and_the_others_their_result():
    async def work(item):
        if item == 2:
            raise ValueError("no 2")
        return item

    first, failed, last = await fan_out([1, 2, 3], work, max_parallel=3)

    assert (first, last) == (1, 3)
    assert isinstance(failed, ValueError)
    assert str(failed) == "no 2"


async def test_no_more_items_than_max_parallel_are_worked_on_at_once():
    running = 0
    most_at_once = 0

    async def work(item):
        nonlocal running, most_at_once
        running += 1
        most_at_once = max(most_at_once, running)
        await asyncio.sleep(0)
        running -= 1

    await fan_out(range(10), work, max_parallel=3)

    assert most_at_once == 3


async def test_on_done_counts_every_item_upwards_failed_or_not():
    reported = []

    async def work(item):
        if item == "b":
            raise ValueError
        return item

    async def on_done(done, total):
        reported.append((done, total))

    await fan_out(["a", "b", "c"], work, max_parallel=2, on_done=on_done)

    assert reported == [(1, 3), (2, 3), (3, 3)]


async def test_without_items_nothing_runs():
    async def work(item):
        raise AssertionError("no item to work on")

    assert await fan_out([], work, max_parallel=1) == []


def test_results_or_raise_returns_the_results():
    assert results_or_raise([1, None, 3]) == [1, None, 3]


def test_results_or_raise_raises_the_first_failure():
    with pytest.raises(ValueError, match="first"):
        results_or_raise([1, ValueError("first"), KeyError("second")])

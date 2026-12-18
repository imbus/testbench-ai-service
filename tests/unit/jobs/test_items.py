import asyncio

import pytest

from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.items import each, gather_items
from testbench_ai_service.jobs.models import JobDetail
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import load_translations
from tests.unit.jobs.test_store import _create, store  # noqa: F401

load_translations()


def _job(job_store: JobStore) -> JobDetail:
    job = job_store.get("j1", "u1")
    assert job is not None
    return job


async def _ok() -> None:
    return None


async def _boom(text: str = "boom") -> None:
    raise RuntimeError(text)


async def test_one_failing_item_keeps_job_running_with_warning(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    with job_scope(JobHandle("j1", store)):
        await gather_items([("A", _ok()), ("B", _boom())], LanguageOption.ENGLISH)
    job = _job(store)
    assert job.status == "running"
    # The message, not the Python expression RuntimeError('boom').
    assert job.warnings[-1] == "B: processing failed (boom)"


async def test_all_failing_fails_the_job(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    with job_scope(JobHandle("j1", store)):
        await gather_items([("A", _boom()), ("B", _boom())], LanguageOption.GERMAN)
    job = _job(store)
    assert job.status == "failed"
    assert job.error == "Keines der 2 Elemente konnte verarbeitet werden."
    assert job.warnings[-2].startswith("A: Verarbeitung fehlgeschlagen")


async def test_error_text_is_cut(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    with job_scope(JobHandle("j1", store)):
        await gather_items([("A", _boom("x" * 500)), ("B", _ok())], LanguageOption.ENGLISH)
    warning = _job(store).warnings[-1]
    assert len(warning) == len("A: processing failed ()") + 200


async def test_no_items_does_nothing(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    with job_scope(JobHandle("j1", store)):
        await gather_items([], LanguageOption.ENGLISH)
    assert _job(store).status == "running"


async def test_outside_a_job_failures_are_swallowed():
    await gather_items([("A", _boom())], LanguageOption.ENGLISH)


async def test_cancellation_is_not_swallowed():
    async def cancelled() -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        await gather_items([("A", cancelled())], LanguageOption.ENGLISH)


async def test_each_keeps_a_failed_item_as_its_exception_and_reports_progress():
    error = RuntimeError("kaputt")
    seen: list[tuple[int, int]] = []

    async def work(item: int) -> int:
        if item == 2:
            raise error
        return item * 10

    async def on_done(done: int, total: int) -> None:
        seen.append((done, total))

    results = await each([1, 2, 3], work, on_done=on_done)

    assert results == [10, error, 30]
    assert seen == [(1, 3), (2, 3), (3, 3)]


async def test_each_reports_progress_in_order_even_when_a_report_is_slow():
    """A slow report of item 1 must not land after the report of item 2: the step
    would end showing 1 of 2 although both are done."""
    landed: list[int] = []

    async def on_done(done: int, total: int) -> None:
        if done == 1:
            await asyncio.sleep(0.05)  # e.g. the store write of this report takes longer
        landed.append(done)

    await each(["a", "b"], lambda _: _ok(), on_done=on_done)

    assert landed == [1, 2]

"""A job's steps: started by step() and new progress texts, with the service log as their log."""

import asyncio
import logging

import pytest
import sqlalchemy as sa

from testbench_ai_service.jobs import handle as handle_module
from testbench_ai_service.jobs import store as store_module
from testbench_ai_service.jobs.handle import JobHandle, current_job, job_scope
from testbench_ai_service.jobs.store import JobStore
from tests.unit.jobs.test_store import _create, store  # noqa: F401

SERVICE = "testbench_ai_service"


@pytest.fixture
def service_info_level():
    """Let INFO records of the service logger through, whatever the test setup set."""
    service_logger = logging.getLogger(SERVICE)
    previous = service_logger.level
    service_logger.setLevel(logging.DEBUG)
    yield
    service_logger.setLevel(previous)


def _lines(step) -> list[tuple[str, str]]:
    return [(line.level, line.message) for line in step.lines]


async def test_progress_with_a_new_text_starts_a_step(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("Prepare")
    await handle.progress(0, 3, "Aspects")
    await handle.progress(1, 3, "Aspects")
    await handle.progress(2, 3, "Sets")
    await handle.flush()
    steps = store.get("j1", "u1").steps
    assert [(s.name, s.status) for s in steps] == [
        ("Prepare", "succeeded"),
        ("Aspects", "succeeded"),
        ("Sets", "running"),
    ]
    assert (steps[1].done, steps[1].total) == (1, 3)
    assert steps[0].finished_at is not None


async def test_progress_without_text_only_counts(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("Run")
    await handle.progress(2, 5)
    await handle.flush()
    [step] = store.get("j1", "u1").steps
    assert (step.name, step.done, step.total) == ("Run", 2, 5)


async def test_warn_and_fail_are_lines_of_the_running_step(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("Write back")
    await handle.warn("locked by anna")
    await handle.fail("could not write")
    [step] = store.get("j1", "u1").steps
    assert step.status == "failed"
    assert _lines(step) == [("warning", "locked by anna"), ("error", "could not write")]


@pytest.mark.parametrize("outcome", ["succeeded", "failed"])
async def test_end_closes_the_running_step_with_the_outcome(store: JobStore, outcome):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("Run")
    await handle.end(outcome)
    assert store.get("j1", "u1").steps[0].status == outcome


async def test_end_after_fail_does_not_turn_a_later_step_green(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("One")
    await handle.fail("broken")
    await handle.step("Two")
    await handle.end("succeeded")
    assert [s.status for s in store.get("j1", "u1").steps] == ["failed", "failed"]


async def test_service_log_records_land_in_the_running_step(
    store: JobStore,  # noqa: F811
    service_info_level,
):
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    agent_logger = logging.getLogger(f"{SERVICE}.agents.example")
    with job_scope(handle):
        await handle.step("Load")
        agent_logger.info("loaded %d requirements", 12)
        agent_logger.debug("too detailed")
        await asyncio.to_thread(agent_logger.warning, "from a thread")
        agent_logger.error("broken")
    agent_logger.info("after the job")
    await handle.flush()
    [step] = store.get("j1", "u1").steps
    assert _lines(step) == [
        ("info", "loaded 12 requirements"),
        ("warning", "from a thread"),
        ("error", "broken"),
    ]


async def test_log_lines_mask_credentials(store: JobStore, monkeypatch):  # noqa: F811
    monkeypatch.setenv("OPENAI_API_KEY", "sk-very-secret-value")
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    with job_scope(handle):
        await handle.step("Run")
        logging.getLogger(SERVICE).warning("key sk-very-secret-value rejected")
    await handle.flush()
    assert _lines(store.get("j1", "u1").steps[0]) == [("warning", "key *** rejected")]


async def test_job_log_handler_is_attached_once(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    for _ in range(3):
        with job_scope(JobHandle("j1", store)):
            pass
    handlers = logging.getLogger(SERVICE).handlers
    assert sum(isinstance(h, handle_module.JobLogHandler) for h in handlers) == 1


async def test_a_full_step_counts_the_lines_it_drops(store: JobStore, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handle_module, "MAX_LINES_PER_STEP", 2)
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    await handle.step("Run")
    for i in range(5):
        handle.log("info", f"line {i}")
    await handle.flush()
    [step] = store.get("j1", "u1").steps
    assert [line.message for line in step.lines] == ["line 0", "line 1"]
    assert step.dropped == 3


async def test_lines_before_the_first_step_are_dropped(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store)
    handle.log("info", "too early")
    await handle.step("Run")
    await handle.flush()
    assert store.get("j1", "u1").steps[0].lines == []


async def test_live_writes_log_lines_while_the_job_runs(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    handle = JobHandle("j1", store, flush_interval=0.01)
    async with handle.live():
        await handle.step("Run")
        handle.log("info", "still working")
        for _ in range(200):
            await asyncio.sleep(0.01)
            if store.get("j1", "u1").steps[0].lines:
                break
        assert _lines(store.get("j1", "u1").steps[0]) == [("info", "still working")]


async def test_null_handle_accepts_the_step_calls():
    job = current_job()
    job.log("info", "x")
    await job.step("s")
    await job.end("succeeded")


def _stored_step(name: str, status: str) -> dict:
    return {
        "name": name,
        "status": status,
        "started_at": "2026-11-27T10:00:00.000000+00:00",
        "finished_at": None,
        "done": None,
        "total": None,
        "lines": [{"at": "2026-11-27T10:00:01.000000+00:00", "level": "info", "message": "m"}],
        "dropped": 0,
    }


def test_steps_roundtrip_and_stay_out_of_the_list(store: JobStore):  # noqa: F811
    _create(store, "j1", "u1")
    assert store.get("j1", "u1").steps == []
    store.set_steps("j1", [_stored_step("Prepare", "succeeded"), _stored_step("Run", "running")])
    steps = store.get("j1", "u1").steps
    assert [(s.name, s.status) for s in steps] == [("Prepare", "succeeded"), ("Run", "running")]
    assert steps[1].lines[0].message == "m"
    assert "steps" not in store.list_for_user("u1")[0].model_dump()


@pytest.mark.parametrize("outcome", ["failed", "succeeded"])
def test_a_step_left_running_ends_with_the_job(store: JobStore, outcome):  # noqa: F811
    _create(store, "j1", "u1")
    store.set_steps("j1", [_stored_step("Run", "running")])
    store.finish("j1", outcome)
    assert store.get("j1", "u1").steps[0].status == outcome


def test_file_from_before_steps_gets_the_column(tmp_path):
    url = f"sqlite:///{tmp_path / 'old.sqlite'}"
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE agent_jobs (id VARCHAR PRIMARY KEY, root_uid VARCHAR)"))
    store_module._add_missing_columns(engine)
    columns = {c["name"] for c in sa.inspect(engine).get_columns("agent_jobs")}
    engine.dispose()
    assert "steps" in columns

"""The job an agent run belongs to, reached through a ContextVar.

Agents call ``current_job()`` and report progress, warnings and their report
without knowing whether a job exists: outside a job scope they get a handle
that does nothing. Writes go through ``JobStore``, which logs and drops
failures, so a broken job file never fails the run.

A job is a list of steps, like a CI run: ``step()`` starts one, and so does a
``progress()`` with a text the running step does not have yet, so an agent's
progress phases become its steps without further code. Every record the
service logs at INFO or above while the job is the current one is added to
the running step's log (``JobLogHandler``). The steps are kept in memory and
written at most once a second while ``live()`` runs, and at once on every
change of step.
"""

import asyncio
import copy
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager, suppress
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel

from testbench_ai_service.jobs.models import LogLevelName
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.log import _scrub_credentials

MAX_LINES_PER_STEP = 1000
MAX_MESSAGE_LENGTH = 2000
FLUSH_INTERVAL = 1.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _new_step(name: str, done: int | None = None, total: int | None = None) -> dict[str, Any]:
    return {
        "name": name,
        "status": "running",
        "started_at": _now(),
        "finished_at": None,
        "done": done,
        "total": total,
        "lines": [],
        "dropped": 0,
    }


def _add_line(step: dict[str, Any], level: LogLevelName, message: str) -> None:
    if len(step["lines"]) >= MAX_LINES_PER_STEP:
        step["dropped"] += 1
    else:
        step["lines"].append(
            {"at": _now(), "level": level, "message": message[:MAX_MESSAGE_LENGTH]}
        )


class JobHandle:
    """Write access to one job."""

    def __init__(
        self,
        job_id: str,
        store: JobStore,
        flush_interval: float = FLUSH_INTERVAL,
        steps: list[dict[str, Any]] | None = None,
    ) -> None:
        """*steps* are the job's finished steps so far, e.g. its precheck."""
        self.job_id = job_id
        self._store = store
        self._failed = False
        self._flush_interval = flush_interval
        self._steps: list[dict[str, Any]] = copy.deepcopy(steps or [])
        # Log records arrive from worker threads too (asyncio.to_thread copies the context).
        self._lock = threading.Lock()
        self._dirty = False
        self._flush_lock = asyncio.Lock()

    @property
    def failed(self) -> bool:
        return self._failed

    def _running_step(self) -> dict[str, Any] | None:
        if self._steps and self._steps[-1]["status"] == "running":
            return self._steps[-1]
        return None

    def _close_running(self, status: Literal["succeeded", "failed"]) -> None:
        step = self._running_step()
        if step is not None:
            step["status"] = status
            step["finished_at"] = _now()
            self._dirty = True

    def _start_step(self, name: str, done: int | None = None, total: int | None = None) -> None:
        self._close_running("succeeded")
        self._steps.append(_new_step(name, done, total))
        self._dirty = True

    def log(self, level: LogLevelName, message: str) -> None:
        """Add a line to the running step, or to the last one when none runs."""
        with self._lock:
            if not self._steps:
                return
            step = self._running_step() or self._steps[-1]
            _add_line(step, level, message)
            self._dirty = True

    async def step(self, name: str) -> None:
        """End the running step successfully and start the step *name*."""
        with self._lock:
            self._start_step(name)
        await self.flush()

    async def progress(self, done: int, total: int, text: str | None = None) -> None:
        await self._store.run(self._store.progress, self.job_id, done, total, text)
        with self._lock:
            step = self._running_step()
            if text and (step is None or step["name"] != text):
                self._start_step(text, done, total)
                changed_step = True
            else:
                if step is not None:
                    step["done"], step["total"] = done, total
                    self._dirty = True
                changed_step = False
        if changed_step:
            await self.flush()

    async def set_report(self, report_type: str, report: BaseModel | dict[str, Any]) -> None:
        data = report.model_dump(mode="json") if isinstance(report, BaseModel) else report
        await self._store.run(self._store.set_report, self.job_id, report_type, data)

    async def warn(self, message: str) -> None:
        await self._store.run(self._store.add_warning, self.job_id, message)
        self.log("warning", message)

    async def fail(self, message: str) -> None:
        """End the job as failed; the first outcome of a job is the one that stays."""
        self._failed = True
        self.log("error", message)
        with self._lock:
            self._close_running("failed")
        await self.flush()
        await self._store.run(self._store.finish, self.job_id, "failed", message)

    async def end(self, status: Literal["succeeded", "failed"]) -> None:
        """Close the running step with the job's outcome and write the steps."""
        with self._lock:
            self._close_running("failed" if status == "failed" or self._failed else "succeeded")
        await self.flush()

    async def flush(self) -> None:
        """Write the steps if they changed since the last write."""
        async with self._flush_lock:
            with self._lock:
                if not self._dirty:
                    return
                snapshot = copy.deepcopy(self._steps)
                self._dirty = False
            await self._store.run(self._store.set_steps, self.job_id, snapshot)

    @asynccontextmanager
    async def live(self) -> AsyncIterator[None]:
        """Write log lines of the running step about once a second inside the block."""

        async def keep_writing() -> None:
            while True:
                await asyncio.sleep(self._flush_interval)
                await self.flush()

        task = asyncio.create_task(keep_writing())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            await self.flush()


class NullJobHandle:
    """Stands in when no job is tracked; every call is a no-op."""

    job_id = ""
    failed = False

    def log(self, level: LogLevelName, message: str) -> None:
        return None

    async def step(self, name: str) -> None:
        return None

    async def progress(self, done: int, total: int, text: str | None = None) -> None:
        return None

    async def set_report(self, report_type: str, report: BaseModel | dict[str, Any]) -> None:
        return None

    async def warn(self, message: str) -> None:
        return None

    async def fail(self, message: str) -> None:
        return None

    async def end(self, status: Literal["succeeded", "failed"]) -> None:
        return None


class PrecheckRecorder(NullJobHandle):
    """Collects what a precheck logs, before its job exists, as one finished step.

    The trigger route creates the job only once the precheck passed; the step is
    then stored with it and the run continues from there.
    """

    def __init__(self, name: str) -> None:
        self._lock = threading.Lock()
        self._step = _new_step(name)

    def log(self, level: LogLevelName, message: str) -> None:
        with self._lock:
            _add_line(self._step, level, message)

    def steps(self) -> list[dict[str, Any]]:
        """The precheck as a finished step."""
        with self._lock:
            step = copy.deepcopy(self._step)
        step["status"] = "succeeded"
        step["finished_at"] = _now()
        return [step]


_NULL = NullJobHandle()
_current_job: ContextVar[JobHandle | PrecheckRecorder | None] = ContextVar(
    "current_job", default=None
)


def current_job() -> JobHandle | NullJobHandle:
    """The job of the running agent, or a handle that does nothing."""
    return _current_job.get() or _NULL


class JobLogHandler(logging.Handler):
    """Adds every record logged while a job is current to that job's running step."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)

    def emit(self, record: logging.LogRecord) -> None:
        handle = _current_job.get()
        if handle is None:
            return
        try:
            if record.levelno >= logging.ERROR:
                level: LogLevelName = "error"
            elif record.levelno >= logging.WARNING:
                level = "warning"
            else:
                level = "info"
            handle.log(level, _scrub_credentials(record.getMessage()))
        except Exception:
            self.handleError(record)


_SERVICE_LOGGER = "testbench_ai_service"


def _ensure_log_handler() -> None:
    """Attach the job log handler to the service logger, once, and let info through.

    Checked on every job, not at import: ``setup_logging`` replaces the
    logger's handlers and level.
    """
    service_logger = logging.getLogger(_SERVICE_LOGGER)
    if not any(isinstance(h, JobLogHandler) for h in service_logger.handlers):
        service_logger.addHandler(JobLogHandler())
    # The job page shows info lines whatever the service log keeps: every other
    # handler filters by its own level, so they log exactly what they did before.
    if service_logger.getEffectiveLevel() > logging.INFO:
        service_logger.setLevel(logging.INFO)


@contextmanager
def job_scope(handle: JobHandle | PrecheckRecorder) -> Iterator[None]:
    """Make *handle* the current job inside the block."""
    _ensure_log_handler()
    token = _current_job.set(handle)
    try:
        yield
    finally:
        _current_job.reset(token)

"""Pydantic models for agent jobs as the API returns them."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel

JobStatus = Literal["running", "succeeded", "failed"]
StepStatus = Literal["running", "succeeded", "failed"]
LogLevelName = Literal["info", "warning", "error"]


class JobProgress(BaseModel):
    """How far a running job is."""

    done: int
    total: int
    text: str | None = None


class JobSummary(BaseModel):
    """A job without its report, cheap enough to list."""

    job_id: str
    agent_key: str
    project_key: str
    project_name: str
    root_key: str | None
    root_uid: str | None = None
    item_ids: list[str]
    status: JobStatus
    progress: JobProgress | None
    error: str | None
    warnings: list[str]
    report_type: str | None
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class JobLogLine(BaseModel):
    """One line of a step's log."""

    at: datetime
    level: LogLevelName
    message: str


class JobStep(BaseModel):
    """One phase of a job, as the job page lists it, with what was logged during it.

    ``done``/``total`` are the job's progress while the step ran; ``dropped``
    counts the log lines left out once the step's log was full.
    """

    name: str
    status: StepStatus
    started_at: datetime
    finished_at: datetime | None = None
    done: int | None = None
    total: int | None = None
    lines: list[JobLogLine] = []
    dropped: int = 0


class JobDetail(JobSummary):
    """A job including its report and its steps."""

    report: Any | None = None
    steps: list[JobStep] = []


class JobViewTicket(BaseModel):
    """Where to open a job in the browser, and the one-time ticket to get in."""

    view_path: str
    view_token: str  # named *token* so the request logging masks it
    expires_in: int

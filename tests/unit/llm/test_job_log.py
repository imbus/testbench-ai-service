"""Every LLM call of a job shows on the job page."""

from unittest.mock import AsyncMock, MagicMock

import pytest
import requests

from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.llm.base import (
    LLMResult,
    StructuredResult,
    TokenUsage,
    attach_spent_usage,
)
from testbench_ai_service.llm.job_log import JobLoggingClient, llm_purpose
from testbench_ai_service.middlewares import (
    OutboundRequestLoggingMiddleware,
    label_outbound_session,
)
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.utils.rm_service import RmServiceArgs, _rm_session

MESSAGES = [Message(role="system", content="abc"), Message(role="user", content="de")]


@pytest.fixture
def job(tmp_path):
    store = JobStore(tmp_path / "jobs.sqlite")
    store.create(
        "j1",
        agent_key="a",
        user_key="me",
        project_key="7",
        project_name="P",
        root_key="R",
        item_ids=[],
        warnings=[],
    )
    return JobHandle("j1", store)


async def _lines(job):
    await job.end("succeeded")
    return [(line["level"], line["message"]) for line in job._steps[-1]["lines"]]


async def test_a_call_logs_its_request_and_its_answer(job):
    inner = MagicMock()
    inner.query_llm_with_usage = AsyncMock(
        return_value=LLMResult(text="hello", usage=TokenUsage(input_tokens=10, output_tokens=3))
    )
    client = JobLoggingClient(inner)
    await job.step("run")

    with job_scope(job), llm_purpose("step 1: AspectList"):
        answer = await client.query_llm(model="m1", messages=MESSAGES)

    assert answer == "hello"
    sent, answered = await _lines(job)
    assert sent == ("info", "AI call #1 (step 1: AspectList): sent to m1, 2 messages, 5 characters")
    assert answered[0] == "info"
    assert answered[1].startswith("AI call #1 (step 1: AspectList): answer after ")
    assert answered[1].endswith(" s, 5 characters, 10 input / 3 output tokens")


async def test_calls_are_numbered_and_a_failure_is_an_error_line(job):
    inner = MagicMock()
    inner.query_llm_with_usage = AsyncMock(
        side_effect=[LLMResult(text="x"), RuntimeError("rate limit")]
    )
    client = JobLoggingClient(inner)
    await job.step("run")

    with job_scope(job):
        await client.query_llm(model="m1", messages=MESSAGES)
        with pytest.raises(RuntimeError):
            await client.query_llm(model="m1", messages=MESSAGES)

    lines = await _lines(job)
    assert lines[1][1].endswith("no token usage reported")
    assert lines[2][1].startswith("AI call #2: sent to m1")
    assert lines[3][0] == "error"
    assert lines[3][1].startswith("AI call #2: failed after ")
    assert lines[3][1].endswith("RuntimeError('rate limit')")


async def test_outside_a_job_nothing_is_logged():
    inner = MagicMock()
    inner.query_llm_with_usage = AsyncMock(return_value=LLMResult(text="x"))

    assert await JobLoggingClient(inner).query_llm(model="m1", messages=MESSAGES) == "x"


class TestTestBenchCalls:
    @pytest.fixture(autouse=True)
    def testbench_url(self):
        original = OutboundRequestLoggingMiddleware._testbench_server_urls.copy()
        OutboundRequestLoggingMiddleware._testbench_server_urls = {"https://tb.example/api"}
        yield
        OutboundRequestLoggingMiddleware._testbench_server_urls = original

    async def test_a_testbench_call_shows_method_path_status_and_never_the_query(self, job):
        request = MagicMock(return_value=MagicMock(status_code=200))
        await job.step("run")

        with job_scope(job):
            OutboundRequestLoggingMiddleware._log_testbench_request(
                request, MagicMock(), "get", "https://tb.example/api/2/projects/7?token=secret"
            )

        ((level, message),) = await _lines(job)
        assert level == "info"
        assert message.startswith("TestBench GET /api/2/projects/7 -> 200 in ")
        assert "secret" not in message

    async def test_a_failed_testbench_call_is_an_error_line(self, job):
        request = MagicMock(side_effect=requests.HTTPError("409"))
        await job.step("run")

        with job_scope(job), pytest.raises(requests.HTTPError):
            OutboundRequestLoggingMiddleware._log_testbench_request(
                request, MagicMock(), "PATCH", "https://tb.example/api/2/projects/7/x"
            )

        ((level, message),) = await _lines(job)
        assert level == "error"
        assert message.startswith("TestBench PATCH /api/2/projects/7/x failed after ")
        assert message.endswith(" s: HTTPError")

    async def test_other_servers_are_not_logged(self, job):
        request = MagicMock(return_value=MagicMock(status_code=200))
        await job.step("run")

        with job_scope(job):
            OutboundRequestLoggingMiddleware._log_testbench_request(
                request, MagicMock(), "GET", "https://rm.example/api/x"
            )

        assert await _lines(job) == []

    async def test_a_labelled_session_is_logged_under_its_label(self, job):
        request = MagicMock(return_value=MagicMock(status_code=404))
        session = requests.Session()
        label_outbound_session(session, "RM service")
        await job.step("run")

        with job_scope(job):
            OutboundRequestLoggingMiddleware._log_testbench_request(
                request, session, "POST", "https://rm.example/api/projects/P/baselines/B/x"
            )

        ((level, message),) = await _lines(job)
        assert level == "warning"
        assert message.startswith("RM service POST /api/projects/P/baselines/B/x -> 404 in ")

    def test_the_rm_service_session_is_labelled(self):
        args = RmServiceArgs(rm_service_url="https://rm.example/", rm_username="u", rm_password="p")

        with _rm_session(args) as session:
            assert OutboundRequestLoggingMiddleware._labels(session, "https://rm.example/x") == (
                "RM service",
                "RM service",
            )


async def test_a_structured_call_logs_its_tokens_and_corrections(job):
    inner = MagicMock()
    inner.query_structured_with_usage = AsyncMock(
        return_value=StructuredResult(output=[1, 2], usage=TokenUsage(20, 4), requests=2)
    )
    client = JobLoggingClient(inner)
    await job.step("run")

    with job_scope(job):
        await client.query_structured_with_usage(model="m1", messages=MESSAGES, output_type=list)

    sent, answered = await _lines(job)
    assert sent[1] == "AI call #1: sent to m1, 2 messages, 5 characters"
    assert answered[1].endswith(" s, 6 characters, 20 input / 4 output tokens, 2 requests")


async def test_a_failed_structured_call_logs_the_tokens_it_spent(job):
    error = RuntimeError("no valid answer")
    attach_spent_usage(error, TokenUsage(20, 4))
    inner = MagicMock()
    inner.query_structured_with_usage = AsyncMock(side_effect=error)
    client = JobLoggingClient(inner)
    await job.step("run")

    with job_scope(job), pytest.raises(RuntimeError):
        await client.query_structured_with_usage(model="m1", messages=MESSAGES, output_type=list)

    _, (level, message) = await _lines(job)
    assert level == "error"
    assert message.endswith(" s, 20 input / 4 output tokens: RuntimeError('no valid answer')")

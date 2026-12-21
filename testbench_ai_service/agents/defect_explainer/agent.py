import asyncio
from dataclasses import dataclass, field

import requests
from testbench2robotframework.json_reader import TestCaseSet
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent, AgentData
from testbench_ai_service.agents.defect_explainer.utils import (
    _format_html_comment,
    add_error_message,
    add_explanations_to_comment,
    clean_up_comment,
    extract_failed_test_cases,
    test_case_execution_as_str,
    update_description,
)
from testbench_ai_service.agents.test_case_set_job import (
    job_text,
    plan_steps,
    step_names,
    tcs_label,
    text_lines,
)
from testbench_ai_service.exceptions import handle_requests_http_error
from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.jobs.items import each, report_failures
from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import ExecutionContext, PrecheckResult
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.testbench import (
    ActivityStatus,
    PermissionWithCode,
    ProjectRole,
    VerdictStatus,
)
from testbench_ai_service.tools.run import ToolItem, tool_item
from testbench_ai_service.utils.agent import check_min_testbench_version
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.rm_service import RmServiceArgs
from testbench_ai_service.utils.testbench import (
    get_test_case_set_catalog,
    get_test_case_set_nodes,
    get_tov_details,
    is_json_based_tov,
)


class DefectExplainerAgentData(AgentData):
    failed_test_case: str
    error_message: str
    test_case_set_obj: TestCaseSet


class DefectExplainer(Agent):
    AGENT_DATA_CLASS = DefectExplainerAgentData
    #: Only ``read_requirement`` of a tool loop uses them, for requirement texts.
    ARGS_CLASS = RmServiceArgs
    REQUIRED_PERMISSIONS = frozenset(
        {
            PermissionWithCode.ReadOwnUserDetails,
            PermissionWithCode.ReadProjectDetails,
            PermissionWithCode.ReadTovReport,
            PermissionWithCode.ReadCycleReport,
            PermissionWithCode.ReadReportingJobDetails,
            PermissionWithCode.DownloadReportFile,
            PermissionWithCode.ReadTestThemeTree,
            PermissionWithCode.ReadTestCaseSetDetails,
            PermissionWithCode.ImportExecutionResults,
            PermissionWithCode.ReadExecutionImportingJobDetails,
        }
    )
    ALLOWED_ROLES = frozenset(
        {
            ProjectRole.TestManager,
            ProjectRole.Tester,
        }
    )

    async def precheck(
        self,
        context: ExecutionContext,
        conn: TBConnection,
    ) -> PrecheckResult:
        """
        Precheck to determine which test case sets the agent should explain defects for, based on the user's permissions and roles.
        """
        warnings = []
        if unsupported_version := check_min_testbench_version(context, conn):
            return unsupported_version

        # Each of these asks TestBench; off the loop so other requests are not stalled.
        fetch_test_object_versions = await asyncio.to_thread(
            get_tov_details, conn, context.project_key, context.tov_key
        )
        if not await asyncio.to_thread(
            is_json_based_tov, conn, context.project_key, context.tov_key
        ):
            msg = get_translation(
                "defect_explainer.precheck.unsupported_tov_format",
                context.language,
                format=fetch_test_object_versions.exchangeFormat,
            )
            warnings.append(msg)
            return PrecheckResult(passed=False, warnings=warnings)

        if not context.cycle_key:
            msg = get_translation("shared.precheck.missing_cycle_key", context.language)
            warnings.append(msg)
            return PrecheckResult(passed=False, warnings=warnings)

        tcs_nodes = await asyncio.to_thread(get_test_case_set_nodes, conn, context)

        items = []
        for node in tcs_nodes:
            if node.exec is None:
                msg = get_translation(
                    "defect_explainer.precheck.no_execution_data",
                    context.language,
                    uid=node.base.uniqueID,
                )
                warnings.append(msg)
                continue

            if node.exec.verdict not in [VerdictStatus.ToVerify, VerdictStatus.Fail]:
                msg = get_translation(
                    "defect_explainer.precheck.unsupported_verdict",
                    context.language,
                    uid=node.base.uniqueID,
                )
                warnings.append(msg)
                continue

            if node.exec.status != ActivityStatus.Performed:
                msg = get_translation(
                    "defect_explainer.precheck.execution_not_performed",
                    context.language,
                    uid=node.base.uniqueID,
                )
                warnings.append(msg)
                continue

            locked_by_other_user = (
                node.exec.locker is not None and node.exec.locker.key != context.user_key
            )
            if locked_by_other_user:
                msg = get_translation(
                    "defect_explainer.precheck.execution_locked",
                    context.language,
                    uid=node.base.uniqueID,
                )
                warnings.append(msg)
                continue

            items.append(node.base.uniqueID)

        if items:
            return PrecheckResult(passed=True, warnings=warnings, items=items)

        return PrecheckResult(passed=False, warnings=warnings)

    async def run(
        self,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        item_ids: list[str],
    ) -> None:
        """Explains the failed test cases of all test case sets.

        Three job steps: find the failed test cases, ask the AI once per failed
        test case, import the explanations into the execution comments.
        """
        if not item_ids:
            logger.debug("No test case sets to explain defects for, skipping run execution.")
            return
        if not context.tov_key or not context.cycle_key:
            logger.debug("Missing tov_key or cycle_key in context, skipping run execution.")
            return

        await plan_steps(context)
        test_case_set_catalog = {}
        try:
            test_case_set_catalog = await asyncio.to_thread(
                get_test_case_set_catalog,
                conn=conn,
                project_key=context.project_key,
                tov_key=context.tov_key,
                cycle_key=context.cycle_key,
                root_uid=context.root_uid,
                filtering=context.filtering,
            )
            logger.debug("Retrieved test case sets: %s", list(test_case_set_catalog.keys()))
        except requests.exceptions.HTTPError as e:
            handle_requests_http_error(e)

        test_case_sets = [
            tcs for tcs in test_case_set_catalog.values() if tcs.details.uniqueID in item_ids
        ]
        defects = self._load_defects(test_case_sets, context)
        if any(item.failed_test_cases for item in defects):
            await self._ask_for_explanations(defects, context, llm_client)
        if any(item.failed_test_cases or item.error is not None for item in defects):
            await self._write_explanations(defects, context, conn)
        failures = [
            (tcs_label(item.test_case_set), item.error)
            for item in defects
            if item.error is not None
        ]
        await report_failures(failures, len(test_case_sets), context.language)

    def _load_defects(
        self, test_case_sets: list[TestCaseSet], context: ExecutionContext
    ) -> list["_Defects"]:
        """Find the failed test cases of each test case set; the load step."""
        defects: list[_Defects] = []
        details: list[str] = []
        for test_case_set in test_case_sets:
            label = tcs_label(test_case_set)
            try:
                failed = extract_failed_test_cases(test_case_set)
            except Exception as error:
                logger.error("%s: the failed test cases could not be read: %r", label, error)
                defects.append(_Defects(test_case_set, {}, error=error))
                continue
            defects.append(_Defects(test_case_set, failed))
            if not failed:
                details.append(_job_text(context, "nothing_failed", label=label))
                continue
            details.append(_job_text(context, "failed_count", label=label, count=len(failed)))
            details.extend(
                f"    {uid} ({_verdict(info['status'])}): {_first_line(info['error'])}"
                for uid, info in failed.items()
            )
        count = sum(len(item.failed_test_cases) for item in defects)
        current_job().log(
            "info",
            _job_text(context, "loaded", sets=len(test_case_sets), count=count),
            details=details,
        )
        return defects

    async def _ask_for_explanations(
        self, defects: list["_Defects"], context: ExecutionContext, llm_client: LLMClient
    ) -> None:
        """Ask the AI once per failed test case; the AI step."""
        job = current_job()
        _, ai_step, _ = step_names(context)
        questions = [
            (item, uid, info)
            for item in defects
            if item.error is None
            for uid, info in item.failed_test_cases.items()
        ]

        async def ask(question: tuple[_Defects, str, dict]) -> None:
            item, uid, info = question
            explanation = await self._generate_explanation_for_failed_test_case(
                item.test_case_set,
                context.prompt_config,
                info,
                uid,
                llm_client,
                context.llm_config,
            )
            item.explanations.append(explanation)
            job.log(
                "info",
                _job_text(
                    context, "answer", tcs=item.test_case_set.details.uniqueID, test_case=uid
                ),
                details=text_lines(explanation["explanation"]),
            )

        async def on_done(done: int, total: int) -> None:
            await job.progress(done, total, ai_step)

        await job.progress(0, len(questions), ai_step)
        job.describe(job_text(context, "ai_detail", count=len(questions)))
        results = await each(questions, ask, on_done=on_done)
        for (item, uid, _), result in zip(questions, results, strict=True):
            if isinstance(result, Exception):
                logger.error(
                    "%s / %s: the AI request failed: %r",
                    item.test_case_set.details.uniqueID,
                    uid,
                    result,
                )
                item.error = item.error or result

    async def _write_explanations(
        self, defects: list["_Defects"], context: ExecutionContext, conn: TBConnection
    ) -> None:
        """Import the explanations, or a note that they failed; the write step."""
        job = current_job()
        _, _, write_step = step_names(context)
        await job.step(write_step)

        async def write(item: _Defects) -> None:
            label = tcs_label(item.test_case_set)
            comment = clean_up_comment(item.test_case_set.details.exec.comments)
            if item.error is not None:
                comment = add_error_message(comment, context.language)
                await update_description(comment, item.test_case_set, conn, context)
                job.log("warning", _job_text(context, "error_written", label=label))
                return
            comment = add_explanations_to_comment(comment, item.explanations, context.language)
            await update_description(comment, item.test_case_set, conn, context)
            job.log(
                "info",
                _job_text(context, "written", label=label, count=len(item.explanations)),
            )

        to_write = [item for item in defects if item.failed_test_cases or item.error is not None]
        for item, result in zip(to_write, await each(to_write, write), strict=True):
            if isinstance(result, Exception):
                logger.error("%s: could not be written: %r", tcs_label(item.test_case_set), result)
                item.error = item.error or result

    def _build_agent_data(
        self, test_case_set: TestCaseSet, test_case: str, error: dict
    ) -> DefectExplainerAgentData:
        return {
            "failed_test_case": test_case_execution_as_str(test_case_set, test_case),
            "error_message": error["error"],
            "test_case_set_obj": test_case_set,
        }

    async def _generate_explanation_for_failed_test_case(
        self,
        test_case_set: TestCaseSet,
        prompt_config: PromptConfig,
        details: dict,
        failed_test_case: str,
        llm_client: LLMClient,
        llm_config: LLMConfig,
    ) -> dict:
        agent_data = self._build_agent_data(
            test_case_set=test_case_set,
            test_case=failed_test_case,
            error=details,
        )
        logger.debug(
            "Built agent data for failed test case '%s' of test case set '%s': %s",
            failed_test_case,
            test_case_set.details.uniqueID,
            list(agent_data.keys()),
        )
        tcs = test_case_set.details
        # The failed test case and its execution the tools of a tool loop start from (ADR 0006).
        item = ToolItem(
            test_case_set_key=tcs.key,
            test_case_set_uid=tcs.uniqueID,
            execution_key=tcs.exec.key if tcs.exec is not None else None,
            test_case_uid=failed_test_case,
        )
        with tool_item(item):
            explanation_response = await self.get_ai_response(
                llm_client=llm_client,
                llm_config=llm_config,
                prompt_config=prompt_config,
                agent_data=agent_data,
                purpose=f"{tcs.uniqueID} / {failed_test_case}",
            )

        logger.debug(
            "AI explanation response for failed test case '%s' of test case set '%s':\n\t%s",
            failed_test_case,
            test_case_set.details.uniqueID,
            explanation_response.result,
        )

        return {
            "failed_test_case": failed_test_case,
            "error": details["error"],
            "explanation": explanation_response.result,
        }


@dataclass
class _Defects:
    """The failed test cases of one test case set, and how far the run got with them."""

    test_case_set: TestCaseSet
    #: Failed test case UID -> ``{"status": verdict, "error": HTML error message}``.
    failed_test_cases: dict[str, dict]
    explanations: list[dict] = field(default_factory=list)
    #: Why the test case set failed; ``None`` while it did not.
    error: Exception | None = None


def _job_text(context: ExecutionContext, key: str, **values: object) -> str:
    return get_translation(f"defect_explainer.job.{key}", context.language, **values)


def _verdict(status: object) -> str:
    return str(getattr(status, "value", status))


def _first_line(html_text: str, limit: int = 160) -> str:
    """The first line of an HTML error message as plain text."""
    lines = text_lines(_format_html_comment(html_text or ""))
    first = lines[0] if lines else ""
    return first if len(first) <= limit else first[: limit - 1] + "…"

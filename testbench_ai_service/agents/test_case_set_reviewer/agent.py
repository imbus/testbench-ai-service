import asyncio

import requests
from testbench2robotframework.json_reader import TestCaseSet
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.agents.test_case_set_job import (
    PreparedSpec,
    SpecTextSteps,
    plan_steps,
    run_spec_text_steps,
)
from testbench_ai_service.agents.test_case_set_reviewer.utils import (
    patch_previous_review_comment_for_test_structure_element,
    patch_review_result_for_test_structure_element,
    patch_review_started_for_test_structure_element,
)
from testbench_ai_service.exceptions import handle_requests_http_error
from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import (
    AgentData,
    ExecutionContext,
    PrecheckResult,
)
from testbench_ai_service.models.testbench import (
    PermissionWithCode,
    ProjectRole,
)
from testbench_ai_service.utils.agent import check_min_testbench_version
from testbench_ai_service.utils.html_utils import (
    extract_text_from_html_body,
    strip_html_body_tags,
)
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.rm_service import RmServiceArgs
from testbench_ai_service.utils.testbench import (
    get_locked_spec_uids,
    get_test_case_set_catalog,
    get_test_case_set_details,
    get_test_case_set_nodes,
)
from testbench_ai_service.utils.testbench_helpers import (
    parameter_combinations_as_str,
    test_case_set_as_str,
)


class TestCaseSetReviewerAgentData(AgentData, total=False):
    test_case_set: str
    parameter_combinations: str | None
    test_case_set_description: str | None
    test_case_set_obj: TestCaseSet


class TestCaseSetReviewer(Agent):
    AGENT_DATA_CLASS = TestCaseSetReviewerAgentData
    #: The RM service gives the read_requirement tool requirement texts (ADR 0006).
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
            PermissionWithCode.ModifySpecifications,
            PermissionWithCode.ModifySpecManagementInfo,
        }
    )
    ALLOWED_ROLES = frozenset(
        {
            ProjectRole.TestManager,
            ProjectRole.TestDesigner,
        }
    )

    async def precheck(
        self,
        context: ExecutionContext,
        conn: TBConnection,
    ) -> PrecheckResult:
        """
        Precheck to determine which test case sets the agent should review,
        based on the user's permissions and roles.
        """
        warnings = []
        if unsupported_version := check_min_testbench_version(context, conn):
            return unsupported_version

        if not context.tov_key:
            msg = get_translation("shared.precheck.missing_tov_key", context.language)
            warnings.append(msg)
            return PrecheckResult(passed=False, warnings=warnings)

        tcs_nodes = get_test_case_set_nodes(conn, context)

        items = []
        for node in tcs_nodes:
            locked_by_other_user = (
                node.spec is not None
                and node.spec.locker is not None
                and node.spec.locker.key != context.user_key
            )
            if locked_by_other_user:
                msg = get_translation(
                    "shared.precheck.spec_locked", context.language, uid=node.base.uniqueID
                )
                warnings.append(msg)
                continue

            details = get_test_case_set_details(conn, context.project_key, node.base.key)
            if (responsible := details.spec.responsible) and responsible.key != context.user_key:
                if responsible.name.strip():
                    msg = get_translation(
                        "shared.precheck.spec_responsible_other_user",
                        context.language,
                        uid=node.base.uniqueID,
                        user=responsible.name,
                    )
                else:
                    msg = get_translation(
                        "shared.precheck.spec_responsible_unknown_user",
                        context.language,
                        uid=node.base.uniqueID,
                    )
                warnings.append(msg)
                continue

            if node.spec is None:
                items.append(node.base.uniqueID)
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
        """Reviews all test case sets: load them, ask the AI, write the reviews."""
        if not item_ids:
            logger.debug("No test case sets to review, skipping run execution.")
            return
        if not context.tov_key:
            logger.debug("Missing tov_key in context, skipping run execution.")
            return

        await plan_steps(context)
        locked_before_run = get_locked_spec_uids(conn, context)
        logger.debug("Test case sets locked before the run: %s", sorted(locked_before_run))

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
        await run_spec_text_steps(
            self,
            self._steps(context, conn),
            context,
            conn=conn,
            llm_client=llm_client,
            test_case_sets=test_case_sets,
            locked_before_run=locked_before_run,
        )

    def _steps(self, context: ExecutionContext, conn: TBConnection) -> SpecTextSteps:
        """Where the reviewer writes: the review comment of the specification."""
        common = {
            "conn": conn,
            "project_key": context.project_key,
            "language": context.language,
            "user_key": context.user_key,
            "templates_dir": context.templates_dir,
        }

        async def mark_started(item: PreparedSpec) -> None:
            await patch_review_started_for_test_structure_element(
                spec_key=item.spec_key, previous_review_comment=item.previous_text, **common
            )

        async def write_text(item: PreparedSpec, review_notes: str) -> None:
            await patch_review_result_for_test_structure_element(
                spec_key=item.spec_key,
                review_notes=review_notes,
                previous_review_comment=item.previous_text,
                keep_locked=item.keep_locked,
                **common,
            )

        async def restore(item: PreparedSpec) -> None:
            await patch_previous_review_comment_for_test_structure_element(
                spec_key=item.spec_key,
                previous_review_comment=item.previous_text,
                keep_locked=item.keep_locked,
                **common,
            )

        def summary_notes(test_case_set: TestCaseSet) -> list[str]:
            key = "with_description" if test_case_set.details.spec.description else "no_description"
            return [get_translation(f"test_case_set_reviewer.job.{key}", context.language)]

        return SpecTextSteps(
            texts="test_case_set_reviewer.job",
            previous_text=lambda details: strip_html_body_tags(details.spec.reviewComment),
            mark_started=mark_started,
            write_text=write_text,
            restore=restore,
            build_agent_data=self._build_agent_data,
            summary_notes=summary_notes,
        )

    def _build_agent_data(
        self,
        test_case_set: TestCaseSet,
    ) -> TestCaseSetReviewerAgentData:
        """Builds the agent-data dict (``agent.*`` namespace) for a single test case set."""
        data: TestCaseSetReviewerAgentData = {
            "test_case_set": test_case_set_as_str(test_case_set),
            "parameter_combinations": parameter_combinations_as_str(test_case_set),
            "test_case_set_obj": test_case_set,
        }

        if test_case_set.details.spec.description:
            data["test_case_set_description"] = extract_text_from_html_body(
                test_case_set.details.spec.description
            )

        return data

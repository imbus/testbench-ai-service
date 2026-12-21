import asyncio

import requests
from testbench2robotframework.json_reader import TestCaseSet
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.agents.test_case_set_describer.utils import (
    patch_description_generation_started_for_test_structure_element,
    patch_generated_description_for_test_structure_element,
    patch_previous_description_for_test_structure_element,
)
from testbench_ai_service.agents.test_case_set_job import (
    PreparedSpec,
    SpecTextSteps,
    plan_steps,
    run_spec_text_steps,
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
from testbench_ai_service.utils.html_utils import strip_html_body_tags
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


class TestCaseSetDescriberAgentData(AgentData):
    test_case_set: str
    parameter_combinations: str | None
    test_case_set_obj: TestCaseSet


class TestCaseSetDescriber(Agent):
    AGENT_DATA_CLASS = TestCaseSetDescriberAgentData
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
        Precheck to determine which test case sets the agent should describe, based on the user's permissions and roles.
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
        """Describes all test case sets: load them, ask the AI, write the descriptions."""
        if not item_ids:
            logger.debug("No test case sets to describe, skipping run execution.")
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
        """Where the describer writes: the description of the specification."""
        common = {
            "conn": conn,
            "project_key": context.project_key,
            "language": context.language,
            "user_key": context.user_key,
            "templates_dir": context.templates_dir,
        }

        async def mark_started(item: PreparedSpec) -> None:
            await patch_description_generation_started_for_test_structure_element(
                spec_key=item.spec_key, previous_description=item.previous_text, **common
            )

        async def write_text(item: PreparedSpec, description: str) -> None:
            await patch_generated_description_for_test_structure_element(
                spec_key=item.spec_key,
                description=description,
                previous_description=item.previous_text,
                keep_locked=item.keep_locked,
                **common,
            )

        async def restore(item: PreparedSpec) -> None:
            await patch_previous_description_for_test_structure_element(
                spec_key=item.spec_key,
                previous_description=item.previous_text,
                keep_locked=item.keep_locked,
                **common,
            )

        return SpecTextSteps(
            texts="test_case_set_describer.job",
            previous_text=lambda details: strip_html_body_tags(details.spec.description),
            mark_started=mark_started,
            write_text=write_text,
            restore=restore,
            build_agent_data=self._build_agent_data,
        )

    def _build_agent_data(self, test_case_set: TestCaseSet) -> TestCaseSetDescriberAgentData:
        return {
            "test_case_set": test_case_set_as_str(test_case_set),
            "parameter_combinations": parameter_combinations_as_str(test_case_set),
            "test_case_set_obj": test_case_set,
        }

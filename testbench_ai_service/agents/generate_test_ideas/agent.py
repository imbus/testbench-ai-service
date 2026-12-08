"""Generates test ideas for the requirements of a test theme and writes them to TestBench.

The trigger names a test theme -- ``ExecutionContext.root_uid`` in the test structure
tree. The requirements assigned below that theme are loaded from the TOV (or cycle).
From TestBench 5.0 every idea becomes a test case set below the theme; before that,
or when switched off or not permitted, the ideas are written into the theme's
description.

``precheck`` refuses a trigger that cannot produce ideas (not a test theme, locked by
or the responsibility of someone else, no or too many requirements) with a translated
warning, so the user sees why (409) instead of an accepted run that silently writes
nothing. The requirements it loaded are handed to ``run`` on the instance:
``load_agent`` builds one per request.

``run`` reads the theme again and repeats the lock and responsibility checks, since
someone may have taken the theme between the 202 and the run. It then sends all
requirements of the theme to the prompt variant once. The variant is a step chain as
``agent.yaml`` defines it -- by default a step that works out which requirements
belong together, then one that derives the ideas from that -- and only the last
step's answer is used.
"""

from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.agents.generate_test_ideas.context import (
    RequirementAgentData,
    assemble_context,
    requirement_identifier,
)
from testbench_ai_service.agents.generate_test_ideas.loading import (
    gather_theme_context,
    get_theme_spec,
    load_requirements,
    load_tree,
)
from testbench_ai_service.agents.generate_test_ideas.model import (
    Requirement,
    RequirementAgentArgs,
    TestIdeaResult,
    ThemeContext,
    apply_guardrails,
)
from testbench_ai_service.agents.generate_test_ideas.utils import (
    AGENT_KEY,
    CREATE_TEST_CASE_SETS_MIN_VERSION,
    CreatedTestCaseSet,
    TestCaseSetCreationForbiddenError,
    ThemeWriteBack,
    WriteTarget,
    create_test_case_sets,
    delete_test_case_sets,
    render_test_ideas,
)
from testbench_ai_service.jobs.handle import PlannedStep, current_job
from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import ExecutionContext, PrecheckResult
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import (
    PermissionWithCode,
    ProjectRole,
    RequirementAssignment,
    TestStructureTree,
    TestThemeNode,
    TestThemeSpecification,
)
from testbench_ai_service.utils.agent import check_min_testbench_version
from testbench_ai_service.utils.html_utils import strip_html_body_tags
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.rm_service import fetch_requirement_details


class RequirementAgent(Agent):
    AGENT_DATA_CLASS = RequirementAgentData
    ARGS_CLASS = RequirementAgentArgs
    args: RequirementAgentArgs
    REQUIRED_PERMISSIONS = frozenset(
        {
            PermissionWithCode.ReadOwnUserDetails,
            PermissionWithCode.ReadProjectDetails,
            PermissionWithCode.ReadTestThemeTree,
            PermissionWithCode.ReadTovRequirements,
            PermissionWithCode.ReadTestThemeDetails,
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

    def __init__(self, args: RequirementAgentArgs | None = None):
        super().__init__(args)
        self._theme_name = ""
        self._assignments: list[RequirementAssignment] | None = None

    async def precheck(
        self,
        context: ExecutionContext,
        conn: TBConnection,
    ) -> PrecheckResult:
        """Check the triggered test theme can take test ideas, and load its requirements.

        Read-only. A TestBench error while loading (e.g. a 403 for a missing
        permission) is raised, so the route answers with TestBench's own status.

        Args:
            context: The resolved execution context; ``root_uid`` names the test theme.
            conn: TestBench connection.

        Returns:
            A passing result with the theme's UID as the only item, or a failed one
            with the reason as a translated warning.
        """
        if unsupported_version := check_min_testbench_version(context, conn):
            return unsupported_version
        language = context.language
        tov_key, root_uid = context.tov_key, context.root_uid
        if not tov_key or not root_uid:
            return _refused(language, "requirement.precheck.not_a_test_theme")

        tree = await load_tree(conn, context.project_key, tov_key, root_uid)
        theme = _theme_or_refusal(tree.root, context)
        if isinstance(theme, PrecheckResult):
            return theme
        spec = await get_theme_spec(conn, context.project_key, theme)
        if refusal := _check_responsible(theme.base.name, spec, context):
            return refusal

        assignments = await load_requirements(
            conn,
            context.project_key,
            root_uid,
            tov_key,
            cycle_key=context.cycle_key,
            filtering=context.filtering,
        )
        if refusal := _check_requirements(
            theme.base.name, assignments, self.args.max_requirements, language
        ):
            return refusal

        self._theme_name, self._assignments = theme.base.name, assignments
        return PrecheckResult(passed=True, items=[root_uid])

    async def run(
        self,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        item_ids: list[str],
    ) -> None:
        """Generate test ideas for the requirements of the triggered test theme.

        The theme is read again first, and the job fails without writing anything
        if it is now locked by or the responsibility of someone else.

        Args:
            context: The resolved execution context; ``root_uid`` names the
                test theme.
            conn: TestBench connection for reading and writing back.
            llm_client: Initialised LLM client.
            item_ids: The theme's UID, from :meth:`precheck`.

        Raises:
            RuntimeError: :meth:`precheck` has not passed on this instance.
        """
        theme_name, assignments = self._theme_name, self._assignments
        tov_key, root_uid = context.tov_key, context.root_uid
        if assignments is None or not tov_key or not root_uid:
            raise RuntimeError("run() needs the data of a passed precheck()")

        job = current_job()
        await job.plan(
            [
                PlannedStep(_job_text(context, "step.load"), theme_name),
                _job_text(context, "progress.ideas"),
                PlannedStep(_job_text(context, "step.write"), theme_name),
            ]
        )
        await job.step(_job_text(context, "step.load"))
        # Read again: someone may have taken the theme since the precheck, and
        # then their lock or responsibility wins.
        try:
            tree = await load_tree(conn, context.project_key, tov_key, root_uid)
        except Exception as error:
            await _fail_unreadable(context, theme_name, error)
            return
        theme = _theme_or_refusal(tree.root, context)
        if isinstance(theme, PrecheckResult):
            await job.fail(theme.warnings[0])
            return
        try:
            spec = await get_theme_spec(conn, context.project_key, theme)
        except Exception as error:
            await _fail_unreadable(context, theme_name, error)
            return
        if refusal := _check_responsible(theme.base.name, spec, context):
            await job.fail(refusal.warnings[0])
            return

        try:
            await self._generate_for_theme(
                tree=tree,
                theme=theme,
                spec=spec,
                assignments=assignments,
                tov_key=tov_key,
                context=context,
                conn=conn,
                llm_client=llm_client,
            )
        except Exception as error:
            logger.error(
                "Test idea generation failed for theme '%s' | requirements=%s | error=%r",
                theme.base.name,
                [assignment.extendedId for assignment in assignments],
                error,
            )
            await _fail_job(context, "generation_failed", theme=theme.base.name)

    async def _fetch_requirements(
        self,
        assignments: list[RequirementAssignment],
        tov_key: str,
        conn: TBConnection,
    ) -> list[Requirement]:
        """Complete the loaded requirements with their details from the RM service.

        Args:
            assignments: The requirements loaded from the TOV.
            tov_key: Key of the TOV they were loaded from.
            conn: TestBench connection.

        Returns:
            One requirement per assignment, in the same order.
        """
        details = await fetch_requirement_details(conn, self.args, tov_key, assignments)
        return [
            Requirement.from_details(assignment, extended)
            for assignment, extended in zip(assignments, details, strict=True)
        ]

    async def _generate_for_theme(
        self,
        *,
        tree: TestStructureTree,
        theme: TestThemeNode,
        spec: TestThemeSpecification,
        assignments: list[RequirementAssignment],
        tov_key: str,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
    ) -> None:
        """Mark the theme as in progress, then gather, generate and write, rolling back on failure.

        The model is asked once, through the variant's step chain, see
        :meth:`_generate_test_ideas`. TestBench is written to only after the chain
        has answered, so the rollback stays one step.

        Args:
            tree: The test structure tree loaded below the theme.
            theme: The theme node to write into.
            spec: The theme's specification, read before it is marked as in progress.
            assignments: The requirements loaded from the TOV.
            tov_key: Key of the TOV the theme belongs to.
            context: The resolved execution context.
            conn: TestBench connection.
            llm_client: Initialised LLM client.

        Raises:
            Exception: Whatever gathering, generation or write-back raised, after the
                previous description has been restored.
        """
        target = WriteTarget(
            conn=conn,
            project_key=context.project_key,
            user_key=context.user_key,
            language=context.language,
            templates_dir=context.templates_dir,
            agent_key=AGENT_KEY,
        )
        write_back = ThemeWriteBack(
            target=target,
            spec_key=spec.key,
            previous_description=strip_html_body_tags(spec.description),
            keep_locked=theme.spec is not None and theme.spec.locker is not None,
        )
        created: list[CreatedTestCaseSet] = []

        await write_back.started()
        try:
            requirements = await self._fetch_requirements(assignments, tov_key, conn)
            current_job().log(
                "info",
                _job_text(context, "requirements_loaded", count=str(len(requirements))),
                details=[
                    f"{requirement_identifier(requirement)} {requirement.title}"
                    for requirement in requirements
                ],
            )
            theme_context = await gather_theme_context(
                conn=conn,
                project_key=context.project_key,
                tree=tree,
                theme=theme,
                spec=spec,
                requirements=requirements,
            )
            test_ideas = await self._generate_test_ideas(
                theme=theme,
                theme_context=theme_context,
                context=context,
                llm_client=llm_client,
            )
            await current_job().step(_job_text(context, "step.write"))
            if self._creates_test_case_sets(conn):
                await self._create_test_case_sets(
                    test_ideas=test_ideas,
                    theme=theme,
                    tov_key=tov_key,
                    context=context,
                    target=target,
                    created=created,
                )
            if created:
                await write_back.previous()
            else:
                await write_back.ideas(
                    test_ideas=render_test_ideas(test_ideas, requirements, context.language)
                )
        except Exception as error:
            if created:
                await delete_test_case_sets(target, created)
            try:
                await write_back.failed()
            except Exception as rollback_error:
                logger.error(
                    "Restoring the previous description of theme '%s' also failed: %r",
                    theme.base.name,
                    rollback_error,
                )
            raise error

    def _creates_test_case_sets(self, conn: TBConnection) -> bool:
        """Whether ideas also become test case sets: switched on and TestBench 5.0+."""
        return (
            self.args.create_test_case_sets
            and conn.server_version >= CREATE_TEST_CASE_SETS_MIN_VERSION
        )

    async def _create_test_case_sets(
        self,
        *,
        test_ideas: TestIdeaResult,
        theme: TestThemeNode,
        tov_key: str,
        context: ExecutionContext,
        target: WriteTarget,
        created: list[CreatedTestCaseSet],
    ) -> None:
        """Create a test case set per idea below the theme, or warn if not permitted.

        A 403 on the first set (typically a JWT without ``ModifyTestStructureElements``)
        is no failure: the ideas are still written into the theme, and the job
        carries a warning. Any other error is raised for the rollback.

        Args:
            test_ideas: The ideas after :func:`apply_guardrails`.
            theme: The theme the sets are created under.
            tov_key: Key of the TOV the theme belongs to.
            context: The resolved execution context.
            target: Project, user and templates of the write-back.
            created: Receives every set created, for the rollback.
        """
        if not test_ideas.ideas:
            return
        try:
            await create_test_case_sets(
                target=target,
                tov_key=tov_key,
                theme_key=theme.base.key,
                result=test_ideas,
                created=created,
            )
        except TestCaseSetCreationForbiddenError as error:
            logger.warning(
                "Not permitted to create test case sets below theme '%s' (TestBench: %s); "
                "writing text only. A JWT needs the permission ModifyTestStructureElements "
                "(code %d) in the plugin's permission list.",
                theme.base.name,
                error,
                PermissionWithCode.ModifyTestStructureElements.value,
            )
            await current_job().warn(
                get_translation("requirement.job.test_case_sets_not_permitted", context.language)
            )

    async def _generate_test_ideas(
        self,
        *,
        theme: TestThemeNode,
        theme_context: ThemeContext,
        context: ExecutionContext,
        llm_client: LLMClient,
    ) -> TestIdeaResult:
        """Ask the AI for test ideas for all requirements of the theme at once.

        The request runs the variant's whole step chain; only its last step's
        answer counts. That answer is normalised by :func:`apply_guardrails`
        rather than trusted to follow the prompt.

        Args:
            theme: The theme the ideas are for.
            theme_context: The theme's requirements and what is already below it.
            context: The resolved execution context.
            llm_client: Initialised LLM client.

        Returns:
            The generated test ideas, possibly none.

        Raises:
            StructuredOutputError: The answer was invalid even after the repair retry.
            Exception: Whatever a step of the chain raised.
        """
        job = current_job()
        progress_text = _job_text(context, "progress.ideas")
        await job.progress(0, 1, progress_text)
        job.describe(
            _job_text(context, "ideas_detail", requirements=str(len(theme_context.requirements)))
        )
        answer = await self.get_structured_ai_response(
            llm_client,
            context.llm_config,
            context.prompt_config,
            TestIdeaResult,
            assemble_context(theme_context),
        )
        await job.progress(1, 1, progress_text)

        ideas = apply_guardrails(
            answer,
            allowed_requirements={
                requirement_identifier(requirement) for requirement in theme_context.requirements
            },
            existing_theme_names=set(theme_context.direct_subtheme_names()),
            max_ideas=self.args.max_ideas_per_theme,
        )
        logger.debug(
            "Test ideas into theme '%s' (%d of %d kept):\n\t%s",
            theme.base.name,
            len(ideas.ideas),
            len(answer.ideas),
            ideas.model_dump_json(),
        )
        return ideas


def _theme_or_refusal(root: object, context: ExecutionContext) -> TestThemeNode | PrecheckResult:
    """The tree root as a test theme, or a failed result if it is none, has no spec,
    or is locked by someone else."""
    language = context.language
    if not isinstance(root, TestThemeNode):
        return _refused(language, "requirement.precheck.not_a_test_theme")
    name = root.base.name
    if root.spec is None:
        return _refused(language, "requirement.precheck.no_specification", theme=name)
    locker = root.spec.locker
    if locker is not None and locker.key != context.user_key:
        return _refused(language, "requirement.precheck.locked", theme=name)
    return root


def _check_responsible(
    theme_name: str, spec: TestThemeSpecification, context: ExecutionContext
) -> PrecheckResult | None:
    """A failed result if someone other than the triggering user is the theme's responsible."""
    responsible = spec.responsible
    if responsible is None or responsible.key == context.user_key:
        return None
    if responsible.name.strip():
        return _refused(
            context.language,
            "requirement.precheck.responsible_other_user",
            theme=theme_name,
            user=responsible.name,
        )
    return _refused(
        context.language, "requirement.precheck.responsible_unknown_user", theme=theme_name
    )


def _check_requirements(
    theme_name: str,
    assignments: list[RequirementAssignment],
    max_requirements: int | None,
    language: LanguageOption,
) -> PrecheckResult | None:
    """A failed result if the theme has no requirements or more than ``max_requirements``."""
    if not assignments:
        return _refused(language, "requirement.precheck.no_requirements", theme=theme_name)
    if max_requirements is not None and len(assignments) > max_requirements:
        return _refused(
            language,
            "requirement.precheck.too_many_requirements",
            theme=theme_name,
            count=len(assignments),
            max=max_requirements,
        )
    return None


def _refused(language: LanguageOption, key: str, **kwargs: object) -> PrecheckResult:
    """A failed precheck whose only warning is the translation of ``key``."""
    message = get_translation(key, language, **kwargs)
    logger.info("Test idea generation refused: %s", message)
    return PrecheckResult(passed=False, warnings=[message])


def _job_text(context: ExecutionContext, key: str, **values: str) -> str:
    """The translation of ``requirement.job.<key>``."""
    text: str = get_translation(f"requirement.job.{key}", context.language, **values)
    return text


async def _fail_unreadable(context: ExecutionContext, theme_name: str, error: Exception) -> None:
    """End the run's job as failed because the theme could not be read again."""
    logger.error("Could not read test theme '%s': %r", theme_name, error)
    await _fail_job(context, "theme_unreadable", theme=theme_name)


async def _fail_job(context: ExecutionContext, key: str, **values: str) -> None:
    """End the run's job as failed, with the translation of ``requirement.job.<key>``."""
    await current_job().fail(_job_text(context, key, **values))

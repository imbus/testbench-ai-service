"""Checks whether a test case set tests the requirements it is linked to.

Triggered on a test case set or on a test theme (every set below it). For each set
the model splits every linked requirement into aspects and reads the set's test
cases against them; the code assigns the verdict: covered, partial, not covered or
not assessable. The findings go into one marked block in the set's review comment,
replaced by the next run. Links and test elements are never changed.
"""

import asyncio
from dataclasses import dataclass, field
from functools import partial

from testbench2robotframework.json_reader import TestCaseSet
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.agents.link_checker.findings import FINDINGS, suggest
from testbench_ai_service.agents.link_checker.formatting import (
    BLOCK_ID,
    render_report,
    render_set_block,
)
from testbench_ai_service.agents.link_checker.model import (
    LinkCheckerArgs,
    LinkCheckerData,
    RequirementAspects,
    RequirementFinding,
    SetResult,
    aspect_verdicts,
    is_empty,
    judge,
)
from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import (
    AskStep,
    ElementType,
    ExecutionContext,
    PrecheckResult,
)
from testbench_ai_service.models.testbench import PermissionWithCode, ProjectRole
from testbench_ai_service.utils.agent import check_min_testbench_version
from testbench_ai_service.utils.fan_out import fan_out, results_or_raise
from testbench_ai_service.utils.html_utils import has_visible_text
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.rm_service import Requirement, fetch_requirement_details
from testbench_ai_service.utils.testbench import (
    get_requirements,
    get_test_case_set_catalog,
    get_test_case_set_details,
    get_test_case_set_nodes,
    is_json_based_tov,
)
from testbench_ai_service.utils.time_utils import current_time
from testbench_ai_service.utils.traceability.aspects import (
    ASPECTS,
    NoAspectsError,
    decompose,
    render_requirement,
)
from testbench_ai_service.utils.traceability.context import test_case_set_detail
from testbench_ai_service.utils.traceability.interpretation import (
    INTERPRETATION,
    interpret_set,
)
from testbench_ai_service.utils.traceability.models import TestCaseSetDetail
from testbench_ai_service.utils.traceability.review_writer import (
    WriteOutcome,
    has_marked_block,
    remove_marked_review_block,
    write_marked_review_block,
)


@dataclass
class _Scope:
    """What the precheck found below the trigger."""

    #: Sets with requirement links that the user may write to.
    to_check: list[str] = field(default_factory=list)
    #: Sets without links that still carry this agent's block from an earlier run.
    to_clean: list[str] = field(default_factory=list)
    without_links: list[str] = field(default_factory=list)
    requirement_keys: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    found: int = 0


def _refused(language, key: str, warnings: list[str] | None = None, **values) -> PrecheckResult:
    message = get_translation(f"link_checker.precheck.{key}", language, **values)
    return PrecheckResult(passed=False, warnings=[*(warnings or []), message])


def _tov_key(context: ExecutionContext) -> str:
    """The TOV of the trigger; the precheck refuses a trigger without one."""
    if not context.tov_key:
        raise ValueError("The link check needs a test object version")
    return context.tov_key


def _link_keys(test_case_set: TestCaseSet) -> list[str]:
    """The keys of the requirements linked to the set, each once, in link order."""
    references = test_case_set.details.spec.requirements or []
    return list(dict.fromkeys(reference.key for reference in references))


class LinkChecker(Agent):
    AGENT_DATA_CLASS = LinkCheckerData
    STEPS = (ASPECTS, INTERPRETATION, FINDINGS)
    ARGS_CLASS = LinkCheckerArgs
    args: LinkCheckerArgs
    REQUIRED_PERMISSIONS = frozenset(
        {
            PermissionWithCode.ReadOwnUserDetails,
            PermissionWithCode.ReadProjectDetails,
            PermissionWithCode.ReadTovRequirements,
            PermissionWithCode.ReadTovReport,
            PermissionWithCode.ReadCycleReport,
            PermissionWithCode.ReadReportingJobDetails,
            PermissionWithCode.DownloadReportFile,
            PermissionWithCode.ReadTestThemeTree,
            PermissionWithCode.ReadTestCaseSetDetails,
            PermissionWithCode.ModifySpecifications,
        }
    )
    ALLOWED_ROLES = frozenset({ProjectRole.TestManager, ProjectRole.TestDesigner})

    async def precheck(self, context: ExecutionContext, conn: TBConnection) -> PrecheckResult:
        """Refuse what cannot be checked and pick the sets of the scope to work on.

        Sets locked by or assigned to another user and sets without requirement
        links are left out, each with a warning.

        Returns:
            On success the unique IDs of the sets to check, and of the sets without
            links whose block of an earlier run is removed.
        """
        if unsupported_version := check_min_testbench_version(context, conn):
            return unsupported_version
        language = context.language
        if refusal := self._refuse_trigger(context):
            return refusal
        try:
            if not await asyncio.to_thread(
                is_json_based_tov, conn, context.project_key, _tov_key(context)
            ):
                return _refused(language, "unsupported_tov_format")
            scope = await asyncio.to_thread(self._scope, context, conn)
        except Exception as error:
            logger.error(
                "Could not load the test case sets below '%s': %r", context.root_uid, error
            )
            return _refused(language, "load_failed")
        return self._scope_result(scope, language)

    def _refuse_trigger(self, context: ExecutionContext) -> PrecheckResult | None:
        """Refuse a trigger that is no test case set or theme of a TOV, or has no RM service."""
        if (
            context.element_type not in {ElementType.TESTCASESET, ElementType.TESTTHEME}
            or not context.tov_key
            or not context.root_uid
        ):
            return _refused(context.language, "not_a_test_element")
        if self.args.rm_service_url is None:
            return _refused(context.language, "no_rm_service")
        return None

    def _scope_result(self, scope: _Scope, language) -> PrecheckResult:
        """The precheck's answer for the sets found: refused over the limits or if none is left."""
        logger.info(
            "Found %d test case sets: %d to check with %d linked requirements, "
            "%d without links (%d with an old block to remove), %d skipped",
            scope.found,
            len(scope.to_check),
            len(scope.requirement_keys),
            len(scope.without_links),
            len(scope.to_clean),
            len(scope.warnings),
        )
        if not scope.found:
            return _refused(language, "no_test_case_sets")
        warnings = scope.warnings
        if scope.without_links:
            warnings.append(
                get_translation(
                    "link_checker.precheck.no_links",
                    language,
                    count=len(scope.without_links),
                    uids=", ".join(scope.without_links),
                )
            )
        limits = (
            ("too_many_sets", len(scope.to_check), self.args.max_test_case_sets),
            ("too_many_requirements", len(scope.requirement_keys), self.args.max_requirements),
        )
        for key, count, maximum in limits:
            if count > maximum:
                return _refused(language, key, warnings, count=count, max=maximum)
        items = [*scope.to_check, *scope.to_clean]
        if not items:
            return _refused(language, "nothing_to_check", warnings)
        return PrecheckResult(passed=True, warnings=warnings, items=items)

    @staticmethod
    def _scope(context: ExecutionContext, conn: TBConnection) -> _Scope:
        """Sort the test case sets below the trigger into those to check, clean or skip."""
        scope = _Scope()
        language = context.language
        for node in get_test_case_set_nodes(conn, context):
            scope.found += 1
            uid = node.base.uniqueID
            locker = node.spec.locker if node.spec is not None else None
            if locker is not None and locker.key != context.user_key:
                logger.info("  %s: skipped, locked by another user", uid)
                scope.warnings.append(
                    get_translation("shared.precheck.spec_locked", language, uid=uid)
                )
                continue
            details = get_test_case_set_details(conn, context.project_key, node.base.key)
            responsible = details.spec.responsible
            if responsible and responsible.key != context.user_key:
                if responsible.name.strip():
                    message = get_translation(
                        "shared.precheck.spec_responsible_other_user",
                        language,
                        uid=uid,
                        user=responsible.name,
                    )
                else:
                    message = get_translation(
                        "shared.precheck.spec_responsible_unknown_user", language, uid=uid
                    )
                logger.info("  %s: skipped, another user is responsible", uid)
                scope.warnings.append(message)
                continue
            keys = {reference.key for reference in details.spec.requirements or []}
            if keys:
                logger.info("  %s: to check, linked to %s", uid, ", ".join(sorted(keys)))
                scope.to_check.append(uid)
                scope.requirement_keys |= keys
                continue
            scope.without_links.append(uid)
            if has_marked_block(details.spec.reviewComment, BLOCK_ID):
                logger.info("  %s: no links, old review block will be removed", uid)
                scope.to_clean.append(uid)
            else:
                logger.info("  %s: no links, nothing to do", uid)
        return scope

    async def run(
        self,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        item_ids: list[str],
    ) -> None:
        """Check the sets that passed the precheck and log every finding."""
        results = await self.check_links(context, conn, llm_client, item_ids)
        if results:
            logger.info("%s", render_report(results))
            logger.debug("\n".join(result.model_dump_json(indent=2) for result in results))

    async def check_links(
        self,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        item_ids: list[str],
    ) -> list[SetResult]:
        """Build each set's findings and write them into its review comment.

        A set whose links are gone since the precheck is not checked; its block of
        an earlier run is removed. One failing set does not stop the others.

        Returns:
            The results of the sets that could be checked; empty if the run had to
            stop, with the reason on the job.
        """
        if not item_ids or not context.tov_key:
            return []
        await current_job().step(self._job_text(context, "progress.load_sets"))
        try:
            catalog = await asyncio.to_thread(
                get_test_case_set_catalog,
                conn,
                context.project_key,
                context.tov_key,
                context.cycle_key,
                context.root_uid,
                context.filtering,
            )
        except Exception as error:
            logger.error(
                "Could not load the test case sets below '%s': %r", context.root_uid, error
            )
            await self._fail_job(context, "load_failed")
            return []

        wanted = set(item_ids)
        sets = sorted(
            (tcs for tcs in catalog.values() if tcs.details.uniqueID in wanted),
            key=lambda tcs: tcs.details.path,
        )
        to_check = [(test_case_set_detail(tcs), _link_keys(tcs)) for tcs in sets if _link_keys(tcs)]
        to_clean = [test_case_set_detail(tcs) for tcs in sets if not _link_keys(tcs)]
        logger.info(
            "Loaded %d test case sets: %d with requirement links to check, %d without links",
            len(sets),
            len(to_check),
            len(to_clean),
        )
        for test_case_set, set_keys in to_check:
            logger.info("  %s -> %s", test_case_set.path, ", ".join(set_keys))
        await self._remove_blocks(context, conn, to_clean)
        if not to_check:
            logger.info("No test case set has requirement links; nothing to check")
            return []

        keys = list(dict.fromkeys(key for _, set_keys in to_check for key in set_keys))
        await current_job().step(self._job_text(context, "progress.load_requirements"))
        logger.info("Loading %d linked requirements: %s", len(keys), ", ".join(keys))
        try:
            requirements = await self._load_requirements(context, conn, keys)
        except Exception as error:
            logger.error("Could not load the linked requirements %s: %r", keys, error)
            await self._fail_job(context, "requirements_failed")
            return []
        if not any(has_visible_text(r.description or "") for r in requirements.values()):
            # The RM lookups never raise, so an RM service that is down shows only here.
            logger.error("The RM service returned no description for any of %s", keys)
            await self._fail_job(context, "no_requirement_texts")
            return []
        _log_requirements(keys, requirements)

        ask: AskStep = partial(self.ask_step, context=context, llm_client=llm_client)
        total = len(to_check)
        await current_job().progress(0, total, self._job_text(context, "progress.aspects"))
        prepared = await self._prepare_requirements(ask, keys, requirements)

        timestamp = current_time()
        text = self._job_text(context, "progress.sets")

        async def check(item: tuple[TestCaseSetDetail, list[str]]) -> SetResult | None:
            test_case_set, set_keys = item
            return await self._check_set(
                ask,
                context,
                conn,
                test_case_set,
                [prepared[key] for key in set_keys],
                timestamp=timestamp,
            )

        async def report(done: int, total: int) -> None:
            await current_job().progress(done, total, text)

        await current_job().progress(0, total, text)
        checked = await fan_out(
            to_check, check, max_parallel=self.args.max_parallel_sets, on_done=report
        )
        results = [result for result in results_or_raise(checked) if result is not None]
        if not results:
            await self._fail_job(context, "all_sets_failed")
        else:
            await current_job().step(self._job_text(context, "progress.summary"))
            logger.info(
                "Checked %d of %d test case sets; %d review comments not written",
                len(results),
                len(to_check),
                len(to_check) - len(results),
            )
            logger.info("%s", _verdict_summary(results))
        return results

    @staticmethod
    def _job_text(context: ExecutionContext, key: str, **values: str | None) -> str:
        text: str = get_translation(f"link_checker.job.{key}", context.language, **values)
        return text

    async def _fail_job(self, context: ExecutionContext, key: str, **values: str | None) -> None:
        await current_job().fail(self._job_text(context, key, **values))

    async def _load_requirements(
        self, context: ExecutionContext, conn: TBConnection, keys: list[str]
    ) -> dict[str, Requirement]:
        """The linked requirements with their RM description, by TestBench key.

        A key the TOV does not know is left out.
        """
        assignments = await asyncio.to_thread(
            get_requirements, conn, context.project_key, None, _tov_key(context)
        )
        by_key = {assignment.key: assignment for assignment in assignments}
        known = [by_key[key] for key in keys if key in by_key]
        extended = await fetch_requirement_details(conn, self.args, _tov_key(context), known)
        return {
            assignment.key: Requirement.from_details(assignment, details)
            for assignment, details in zip(known, extended, strict=True)
        }

    async def _prepare_requirements(
        self, ask: AskStep, keys: list[str], requirements: dict[str, Requirement]
    ) -> dict[str, RequirementAspects]:
        """Split each requirement into aspects once, however many sets link it."""
        semaphore = asyncio.Semaphore(self.args.max_parallel_sets)

        async def prepare(key: str) -> RequirementAspects:
            requirement = requirements.get(key)
            if requirement is None:
                return RequirementAspects(
                    key=key, ref=key, title="", not_assessable="requirement_unknown"
                )
            ref = requirement.external_ref or requirement.key
            fields = {"key": key, "ref": ref, "title": requirement.title}
            if not has_visible_text(requirement.description or ""):
                return RequirementAspects(**fields, not_assessable="no_requirement_text")
            try:
                async with semaphore:
                    aspects = await decompose(ask, requirement, self.args.max_aspects)
            except NoAspectsError:
                logger.warning("Requirement '%s' has no aspect that quotes its text", ref)
                return RequirementAspects(**fields, not_assessable="no_aspects")
            except Exception as error:
                logger.error("Splitting requirement '%s' into aspects failed: %r", ref, error)
                return RequirementAspects(**fields, not_assessable="aspects_failed")
            logger.info(
                "Requirement '%s' split into %d aspects:\n%s",
                ref,
                len(aspects),
                "\n".join(f"  {aspect.id} {aspect.statement}" for aspect in aspects),
            )
            return RequirementAspects(
                **fields, rendered=render_requirement(requirement), aspects=aspects
            )

        prepared = await asyncio.gather(*(prepare(key) for key in keys))
        return dict(zip(keys, prepared, strict=True))

    async def _check_set(
        self,
        ask: AskStep,
        context: ExecutionContext,
        conn: TBConnection,
        test_case_set: TestCaseSetDetail,
        requirements: list[RequirementAspects],
        *,
        timestamp: str,
    ) -> SetResult | None:
        """Judge the set's requirements and write its block.

        Returns:
            The result, or ``None`` if the set could not be read or written; the
            job then carries a warning naming the set.
        """
        logger.info(
            "Checking '%s' against %s",
            test_case_set.path,
            ", ".join(requirement.ref for requirement in requirements),
        )
        try:
            findings = await self._judge_set(ask, test_case_set, requirements)
        except Exception as error:
            logger.error("Checking test case set '%s' failed: %r", test_case_set.path, error)
            await current_job().warn(
                self._job_text(context, "set_failed", test_case_set=test_case_set.path)
            )
            return None
        try:
            findings = await suggest(ask, test_case_set, findings)
        except Exception as error:
            logger.error(
                "Suggesting improvements for test case set '%s' failed; "
                "writing the findings without them: %r",
                test_case_set.path,
                error,
            )
        result = SetResult(set_key=test_case_set.key, path=test_case_set.path, findings=findings)
        try:
            block = render_set_block(result, context.language, timestamp)
        except Exception as error:
            logger.error(
                "Rendering the review block of test case set '%s' failed: %r",
                test_case_set.path,
                error,
            )
            outcome = WriteOutcome.FAILED
        else:
            outcome = await write_marked_review_block(
                conn,
                context.project_key,
                _tov_key(context),
                context.user_key,
                test_case_set,
                BLOCK_ID,
                block,
            )
        if outcome != WriteOutcome.WRITTEN:
            await current_job().warn(
                self._job_text(
                    context, f"comment_{outcome.value}", test_case_set=test_case_set.path
                )
            )
            return None
        logger.info("Wrote the review comment of '%s'", test_case_set.path)
        return result

    async def _judge_set(
        self,
        ask: AskStep,
        test_case_set: TestCaseSetDetail,
        requirements: list[RequirementAspects],
    ) -> list[RequirementFinding]:
        """One finding per linked requirement; the model only supplies the evidence."""
        empty = is_empty(test_case_set)
        findings = []
        for requirement in requirements:
            fields = {
                "requirement_key": requirement.key,
                "requirement_ref": requirement.ref,
                "title": requirement.title,
            }
            reason = requirement.not_assessable or ("empty_test_case_set" if empty else None)
            if reason is not None:
                logger.info(
                    "  %s / %s: not assessable (%s)", test_case_set.path, requirement.ref, reason
                )
                findings.append(
                    RequirementFinding(**fields, verdict="not_assessable", reason=reason)
                )
                continue
            evidence = await interpret_set(
                ask,
                requirement.rendered,
                requirement.aspects,
                test_case_set,
                self.args.max_test_cases_per_call,
            )
            verdicts = aspect_verdicts(requirement.aspects, evidence)
            finding = RequirementFinding(**fields, verdict=judge(verdicts), aspects=verdicts)
            logger.info(
                "  %s / %s: %s (%s)",
                test_case_set.path,
                requirement.ref,
                finding.verdict,
                ", ".join(f"{v.aspect.id} {v.strength or 'missing'}" for v in verdicts),
            )
            findings.append(finding)
        return findings

    async def _remove_blocks(
        self, context: ExecutionContext, conn: TBConnection, test_case_sets: list[TestCaseSetDetail]
    ) -> None:
        """Remove the block of an earlier run from sets that have no links any more."""
        for test_case_set in test_case_sets:
            outcome = await remove_marked_review_block(
                conn,
                context.project_key,
                _tov_key(context),
                context.user_key,
                test_case_set,
                BLOCK_ID,
            )
            if outcome == WriteOutcome.WRITTEN:
                logger.info(
                    "Removed the old review block of '%s' (no links any more)", test_case_set.path
                )
            if outcome != WriteOutcome.WRITTEN:
                await current_job().warn(
                    self._job_text(
                        context, f"comment_{outcome.value}", test_case_set=test_case_set.path
                    )
                )


def _log_requirements(keys: list[str], requirements: dict[str, Requirement]) -> None:
    """One line per linked requirement: found, and whether it has a description."""
    for key in keys:
        requirement = requirements.get(key)
        if requirement is None:
            logger.warning("Requirement %s is not in the test object version", key)
            continue
        ref = requirement.external_ref or requirement.key
        if has_visible_text(requirement.description or ""):
            logger.info("  %s %s", ref, requirement.title)
        else:
            logger.warning("  %s %s: no description from the RM service", ref, requirement.title)


def _verdict_summary(results: list[SetResult]) -> str:
    """How many requirement links got which verdict, over all checked sets."""
    counts: dict[str, int] = {}
    for result in results:
        for finding in result.findings:
            counts[finding.verdict] = counts.get(finding.verdict, 0) + 1
    order = ("covered", "partial", "not_covered", "not_assessable")
    parts = [f"{counts[verdict]} {verdict}" for verdict in order if counts.get(verdict)]
    return "Requirement links: " + (", ".join(parts) or "none")

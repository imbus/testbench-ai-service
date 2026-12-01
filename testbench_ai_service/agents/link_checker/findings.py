"""Step ``findings``: what to change so the set tests a requirement it is linked to.

One call per set covers all its requirements that are partially or not covered. The
verdicts are fixed by then; the model only words the suggestion.
"""

from testbench_ai_service.agents.link_checker.model import (
    RequirementFinding,
    SuggestionList,
)
from testbench_ai_service.models.agent import AgentData, AskStep, Step
from testbench_ai_service.utils.traceability.interpretation import render_test_case_set
from testbench_ai_service.utils.traceability.models import TestCaseSetDetail

_NEEDS_SUGGESTION = ("partial", "not_covered")


class FindingsData(AgentData):
    """Template variables of the ``findings`` step."""

    test_case_set: str
    findings: str


FINDINGS = Step(FindingsData, SuggestionList)


def render_findings(findings: list[RequirementFinding]) -> str:
    """The partially or not covered requirements with each aspect's state and evidence."""
    blocks = []
    for finding in findings:
        if finding.verdict not in _NEEDS_SUGGESTION:
            continue
        lines = [f"{finding.requirement_ref}: {finding.title}", f"  verdict: {finding.verdict}"]
        for verdict in finding.aspects:
            aspect = verdict.aspect
            state = verdict.strength or "missing"
            lines.append(f"  {aspect.id} [{aspect.kind}] {aspect.statement} - {state}")
            lines.extend(
                f"    evidence: {item.test_case_key} ({item.strength}): {item.evidence}"
                for item in verdict.evidence
            )
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _normalized(reference: str) -> str:
    return reference.strip().casefold()


async def suggest(
    ask: AskStep, test_case_set: TestCaseSetDetail, findings: list[RequirementFinding]
) -> list[RequirementFinding]:
    """Attach the model's suggestion to each partially or not covered requirement.

    Suggestions for other or unknown requirements are ignored; a requirement the
    model skipped stays without one. Without such a requirement the model is not asked.

    Raises:
        StructuredOutputError: The answer was not valid JSON even after the repair retry.
    """
    if not any(finding.verdict in _NEEDS_SUGGESTION for finding in findings):
        return findings
    answer = await ask(
        FINDINGS,
        FindingsData(
            test_case_set=render_test_case_set(test_case_set), findings=render_findings(findings)
        ),
    )
    by_ref = {_normalized(item.requirement): item.suggestion.strip() for item in answer.suggestions}
    suggested = []
    for finding in findings:
        suggestion = by_ref.get(_normalized(finding.requirement_ref))
        if finding.verdict in _NEEDS_SUGGESTION and suggestion:
            suggested.append(finding.model_copy(update={"suggestion": suggestion}))
        else:
            suggested.append(finding)
    return suggested

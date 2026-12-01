"""The ``findings`` step only words suggestions; it never changes a verdict."""

from testbench_ai_service.agents.link_checker.findings import (
    FINDINGS,
    render_findings,
    suggest,
)
from testbench_ai_service.agents.link_checker.model import (
    AspectVerdict,
    RequirementFinding,
    Suggestion,
    SuggestionList,
)
from testbench_ai_service.utils.traceability.models import (
    Aspect,
    AspectEvidence,
    TestCaseSetDetail,
)

SET = TestCaseSetDetail(
    key="s1",
    spec_key="spec-s1",
    unique_id="U-s1",
    title="Login",
    path="/Auth/Login",
    description="Checks the login",
    spec_status="Released",
    test_cases=[],
)


def _finding(ref, verdict, aspects=(), reason=None):
    return RequirementFinding(
        requirement_key=ref,
        requirement_ref=ref,
        title="Login",
        verdict=verdict,
        reason=reason,
        aspects=list(aspects),
    )


PARTIAL = _finding(
    "REQ-2",
    "partial",
    [
        AspectVerdict(
            aspect=Aspect(id="A1", statement="Login succeeds", kind="happy_path", source_quote="q"),
            strength="partial",
            evidence=[
                AspectEvidence(
                    aspect_id="A1", test_case_key="TC-1", strength="partial", evidence="Log in"
                )
            ],
        ),
        AspectVerdict(
            aspect=Aspect(id="A2", statement="Lock", kind="boundary", source_quote="q"),
            strength=None,
        ),
    ],
)
COVERED = _finding("REQ-1", "covered")
NO_TEXT = _finding("REQ-4", "not_assessable", reason="no_requirement_text")


def _ask(answer, calls):
    async def ask(step, agent_data):
        calls.append((step, agent_data))
        return answer

    return ask


def test_only_partial_and_not_covered_requirements_are_rendered():
    rendered = render_findings([COVERED, PARTIAL, NO_TEXT])

    assert rendered.splitlines() == [
        "REQ-2: Login",
        "  verdict: partial",
        "  A1 [happy_path] Login succeeds - partial",
        "    evidence: TC-1 (partial): Log in",
        "  A2 [boundary] Lock - missing",
    ]


async def test_the_suggestion_is_attached_to_its_requirement():
    calls = []
    answer = SuggestionList(
        suggestions=[Suggestion(requirement=" req-2 ", suggestion=" Add a lock test. ")]
    )

    findings = await suggest(_ask(answer, calls), SET, [COVERED, PARTIAL])

    assert [finding.suggestion for finding in findings] == [None, "Add a lock test."]
    assert [finding.verdict for finding in findings] == ["covered", "partial"]
    step, agent_data = calls[0]
    assert step is FINDINGS
    assert agent_data["test_case_set"].startswith("Login (/Auth/Login)")


async def test_suggestions_for_other_requirements_are_ignored():
    answer = SuggestionList(
        suggestions=[
            Suggestion(requirement="REQ-1", suggestion="Not asked for."),
            Suggestion(requirement="REQ-99", suggestion="Unknown."),
        ]
    )

    findings = await suggest(_ask(answer, []), SET, [COVERED, PARTIAL])

    assert [finding.suggestion for finding in findings] == [None, None]


async def test_without_an_open_requirement_the_model_is_not_asked():
    calls = []

    findings = await suggest(_ask(None, calls), SET, [COVERED, NO_TEXT])

    assert findings == [COVERED, NO_TEXT]
    assert calls == []

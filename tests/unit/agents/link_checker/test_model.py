"""The verdict is decided by the code from the evidence, never by the model."""

import pytest
from pydantic import ValidationError

from testbench_ai_service.agents.link_checker.model import (
    LinkCheckerArgs,
    aspect_verdicts,
    is_empty,
    judge,
)
from testbench_ai_service.utils.traceability.models import (
    Aspect,
    AspectEvidence,
    TestCall,
    TestCase,
    TestCaseSetDetail,
)

ASPECTS = [
    Aspect(id="A1", statement="Login succeeds", kind="happy_path", source_quote="q"),
    Aspect(id="A2", statement="Lock after 3 failures", kind="boundary", source_quote="q"),
]


def _evidence(aspect_id, strength, test_case="TC-1"):
    return AspectEvidence(
        aspect_id=aspect_id, test_case_key=test_case, strength=strength, evidence="e"
    )


def _verdict(*evidence):
    return judge(aspect_verdicts(ASPECTS, list(evidence)))


def test_full_evidence_for_every_aspect_is_covered():
    assert _verdict(_evidence("A1", "full"), _evidence("A2", "full")) == "covered"


def test_one_aspect_without_evidence_makes_it_partial():
    assert _verdict(_evidence("A1", "full")) == "partial"


def test_an_aspect_that_is_only_touched_makes_it_partial():
    assert _verdict(_evidence("A1", "full"), _evidence("A2", "partial")) == "partial"


def test_only_partial_evidence_is_partial_not_covered():
    assert _verdict(_evidence("A1", "partial"), _evidence("A2", "partial")) == "partial"


def test_no_evidence_at_all_is_not_covered():
    assert _verdict() == "not_covered"


def test_the_strongest_evidence_of_several_test_cases_counts():
    verdicts = aspect_verdicts(
        ASPECTS, [_evidence("A1", "partial", "TC-1"), _evidence("A1", "full", "TC-2")]
    )

    assert [(v.aspect.id, v.strength, len(v.evidence)) for v in verdicts] == [
        ("A1", "full", 2),
        ("A2", None, 0),
    ]


def _set(description="", calls=()):
    return TestCaseSetDetail(
        key="s1",
        spec_key="spec-s1",
        unique_id="U-s1",
        title="Set",
        path="/Auth/s1",
        description=description,
        spec_status="Released",
        test_cases=[TestCase(key="TC-1", parameters={}, calls=list(calls))],
    )


STEP = TestCall(phase="TestStep", keyword="Log in", check=False, arguments={})


@pytest.mark.parametrize(
    ("test_case_set", "empty"),
    [
        (_set(), True),
        (_set(description="  "), True),
        (_set(description="Checks the login"), False),
        (_set(calls=[STEP]), False),
    ],
)
def test_a_set_is_empty_only_without_description_and_without_steps(test_case_set, empty):
    assert is_empty(test_case_set) is empty


def test_the_limits_default_to_25():
    args = LinkCheckerArgs()

    assert (args.max_requirements, args.max_test_case_sets) == (25, 25)


@pytest.mark.parametrize("name", ["max_requirements", "max_test_case_sets", "max_parallel_sets"])
def test_a_limit_must_be_positive(name):
    with pytest.raises(ValidationError):
        LinkCheckerArgs(**{name: 0})

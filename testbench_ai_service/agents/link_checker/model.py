"""Arguments, verdicts and results of the link checker."""

from typing import Literal

from pydantic import BaseModel, Field

from testbench_ai_service.models.agent import AgentData
from testbench_ai_service.utils.rm_service import RmServiceArgs
from testbench_ai_service.utils.traceability.models import (
    Aspect,
    AspectEvidence,
    EvidenceStrength,
    TestCaseSetDetail,
)

Verdict = Literal["covered", "partial", "not_covered", "not_assessable"]
NotAssessableReason = Literal[
    "requirement_unknown",
    "no_requirement_text",
    "no_aspects",
    "aspects_failed",
    "empty_test_case_set",
]


class LinkCheckerArgs(RmServiceArgs):
    """Arguments of the link checker, set in its ``args`` config table."""

    max_requirements: int = Field(
        default=25, gt=0, description="Most distinct requirements linked in the scope of one run."
    )
    max_test_case_sets: int = Field(
        default=25, gt=0, description="Most test case sets checked in one run."
    )
    max_parallel_sets: int = Field(
        default=4, gt=0, description="Sets checked and written at the same time."
    )
    max_aspects: int = Field(
        default=12, gt=0, description="Keep at most this many aspects per requirement."
    )
    max_test_cases_per_call: int = Field(
        default=20, gt=0, description="Test cases sent to the model in one call."
    )


class LinkCheckerData(AgentData):
    """Template variables of the variant's ``messages``, which this agent leaves empty.

    Each step has its own data class; see ``LinkChecker.STEPS``.
    """


class RequirementAspects(BaseModel):
    """A linked requirement, ready to be checked or with the reason it cannot be."""

    key: str
    #: How users know the requirement: its external ID, else its TestBench key.
    ref: str
    title: str
    #: The requirement as the model reads it; empty when it cannot be assessed.
    rendered: str = ""
    aspects: list[Aspect] = []
    not_assessable: NotAssessableReason | None = None


class AspectVerdict(BaseModel):
    """How well the set proves one aspect: fully, partially or not at all."""

    aspect: Aspect
    strength: EvidenceStrength | None
    evidence: list[AspectEvidence] = []


class RequirementFinding(BaseModel):
    """The verdict on one requirement linked to a test case set."""

    requirement_key: str
    requirement_ref: str
    title: str
    verdict: Verdict
    reason: NotAssessableReason | None = None
    aspects: list[AspectVerdict] = []
    suggestion: str | None = None

    @property
    def open_aspects(self) -> list[AspectVerdict]:
        """The aspects the set does not fully prove."""
        return [aspect for aspect in self.aspects if aspect.strength != "full"]


class SetResult(BaseModel):
    """All findings of one test case set, in the order of its requirement links."""

    set_key: str
    path: str
    findings: list[RequirementFinding]


class Suggestion(BaseModel):
    """The model's improvement suggestion for one requirement of a set."""

    requirement: str
    suggestion: str


class SuggestionList(BaseModel):
    suggestions: list[Suggestion]


def aspect_verdicts(aspects: list[Aspect], evidence: list[AspectEvidence]) -> list[AspectVerdict]:
    """Each aspect with its evidence and the strongest strength any test case reaches."""
    verdicts = []
    for aspect in aspects:
        own = [item for item in evidence if item.aspect_id == aspect.id]
        strength: EvidenceStrength | None = None
        if any(item.strength == "full" for item in own):
            strength = "full"
        elif own:
            strength = "partial"
        verdicts.append(AspectVerdict(aspect=aspect, strength=strength, evidence=own))
    return verdicts


def judge(aspects: list[AspectVerdict]) -> Verdict:
    """The verdict on a requirement from its aspects, without any model involved.

    Covered needs full evidence for every aspect, and full evidence means the test
    checks the result. Any evidence below that is partial; none is not covered.
    """
    if aspects and all(aspect.strength == "full" for aspect in aspects):
        return "covered"
    if any(aspect.strength is not None for aspect in aspects):
        return "partial"
    return "not_covered"


def is_empty(test_case_set: TestCaseSetDetail) -> bool:
    """Whether the set gives nothing to read: no description and no test step."""
    has_steps = any(test_case.calls for test_case in test_case_set.test_cases)
    return not test_case_set.description.strip() and not has_steps

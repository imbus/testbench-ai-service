import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Generic, Protocol, TypedDict, TypeVar

from pydantic import BaseModel, ConfigDict, field_validator

from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import FilteringOptions


class AgentArgs(BaseModel):
    """Base for the arguments an agent accepts from its ``args`` config table.

    Agents subclass this and set it as ``ARGS_CLASS``. Fields without a default
    are required in the config, fields with a default are optional, and unknown
    keys are rejected so typos surface at startup.
    """

    model_config = ConfigDict(extra="forbid")


class PromptConfigRequest(BaseModel):
    file: Path | None = None
    name: str | None = None
    variant: str | None = None
    vars: dict[str, str] | None = None

    model_config = ConfigDict(extra="allow")


class ElementType(str, Enum):
    BASELINE = "BASELINE"
    CONDITION = "CONDITION"
    DATATYPE = "DATATYPE"
    INTERACTION = "INTERACTION"
    REQUIREMENT = "REQUIREMENT"
    ROOT = "ROOT"
    SUBDIVISION = "SUBDIVISION"
    TESTCASESET = "TESTCASESET"
    TESTTHEME = "TESTTHEME"


class TreeType(str, Enum):
    TESTTHEMES = "TESTTHEMES"
    TESTELEMENTS = "TESTELEMENTS"
    REQUIREMENTS = "REQUIREMENTS"
    DEFECTMANAGEMENT = "DEFECTMANAGEMENT"


class TriggerAgentRequest(BaseModel):
    project_key: str
    tov_key: str | None = None
    cycle_key: str | None = None
    root_uid: str | None = None
    root_key: str | None = None
    element_type: ElementType | None = None
    tree_type: TreeType | None = None
    filtering: FilteringOptions | None = None
    language: LanguageOption | None = None
    prompt_config: PromptConfigRequest | None = None
    llm_config: LLMConfig | None = None

    @field_validator("filtering", mode="before")
    @classmethod
    def parse_filtering_string(cls, v: str | FilteringOptions | None) -> FilteringOptions | None:
        if isinstance(v, str):
            return FilteringOptions.model_validate(json.loads(v))
        return v


class TriggerAgentResponse(BaseModel):
    status: str
    warnings: list[str] | None = None
    job_id: str


class ExecutionContext(BaseModel):
    """Holds all resolved data and configuration for a single agent execution."""

    agent_key: str
    user_key: str
    project_name: str
    project_key: str
    tov_key: str | None = None
    cycle_key: str | None = None
    root_uid: str | None = None
    root_key: str | None = None
    element_type: ElementType | None = None
    tree_type: TreeType | None = None
    filtering: FilteringOptions | None = None
    language: LanguageOption
    llm_config: LLMConfig
    prompt_config: PromptConfig
    templates_dir: Path


class AgentResult(BaseModel):
    result: str


class PrecheckResult(BaseModel):
    """Outcome of the precheck phase, including the overall pass/fail status,
    any warnings, and the validated item IDs."""

    passed: bool
    warnings: list[str] = []
    items: list[str] = []


class AgentDetailsResponse(BaseModel):
    """Public representation of an agent, safe to expose via the API."""

    key: str
    enabled: bool
    name: str
    summary: str | None = None
    description: str | None = None


class AgentData(TypedDict, total=False):
    """Agent-generated variables available as ``{{ agent.<key> }}`` in templates."""


AnswerT = TypeVar("AnswerT", bound=BaseModel)


@dataclass(frozen=True, eq=False)
class Step(Generic[AnswerT]):
    """One step of a multi-step prompt variant, as the agent's code knows it.

    Binds what the step is rendered with to what the model has to answer. Which
    step of ``prompt.yaml`` it is follows from its position in the agent's
    ``STEPS``, not from a name. Steps compare by identity, so two steps may share
    their classes.
    """

    #: The ``AgentData`` TypedDict the step's templates are rendered with.
    data: type[AgentData]
    #: The Pydantic model the model's JSON answer is validated against.
    answer: type[AnswerT]


class AskStep(Protocol):
    """Asks the model one step of the agent's prompt and returns the validated answer.

    What ``Agent.ask_step`` is once the run's context and LLM client are bound;
    helpers outside the agent class take it instead of the agent.
    """

    async def __call__(self, step: Step[AnswerT], agent_data: AgentData) -> AnswerT: ...


def step_data_classes(agent: object) -> tuple[type[AgentData], ...]:
    """The data class of each step in the ``STEPS`` of *agent* (class or instance), in order."""
    return tuple(step.data for step in getattr(agent, "STEPS", ()))

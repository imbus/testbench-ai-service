import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class PromptVariableDefinition(BaseModel):
    """Declares a user-provided variable for a prompt variant."""

    name: str
    description: str | None = None
    value_type: Literal["string", "text", "boolean", "number", "enum"]
    choices: list[str] | None = None
    default_value: Any = None
    required: bool = False

    @model_validator(mode="after")
    def validate_choices(self) -> "PromptVariableDefinition":
        if self.value_type == "enum" and not self.choices:
            raise ValueError("'choices' must be provided when value_type is 'enum'.")
        if self.value_type != "enum" and self.choices is not None:
            raise ValueError("'choices' may only be set when value_type is 'enum'.")
        return self


class MessageTemplate(BaseModel):
    """A message template with Jinja2 content, either inline or from an external file.

    Exactly one of ``text`` (inline Jinja2 template) or ``file`` (path to an
    external template file, e.g. ``.jinja``, ``.j2``, or ``.md``) must be provided.
    """

    role: Literal["system", "user", "assistant"] = "user"
    text: str | None = None
    file: str | None = None

    @model_validator(mode="after")
    def validate_content_source(self) -> "MessageTemplate":
        if self.text is None and self.file is None:
            raise ValueError("Either 'text' or 'file' must be provided for a message template.")
        if self.text is not None and self.file is not None:
            raise ValueError("Only one of 'text' or 'file' may be provided, not both.")
        return self

    def get_content(self, base_path: Path) -> str:
        """Return the template string, loading from *file* if necessary.

        Args:
            base_path: Directory used to resolve relative *file* paths
                       (typically the parent directory of the prompt YAML).
        """
        if self.text is not None:
            return self.text
        assert self.file is not None
        file_path = Path(self.file)
        if not file_path.is_absolute():
            file_path = (base_path / file_path).resolve()
        if not file_path.is_file():
            raise FileNotFoundError(f"Template file not found: {file_path}")
        return file_path.read_text(encoding="utf-8")


#: What a step name must look like. Later steps read a step's output as
#: ``steps.<name>``, so the name has to be a plain Jinja identifier.
STEP_NAME = re.compile(r"[a-z_][a-z0-9_]*")


class PromptStep(BaseModel):
    """One prompt step of a step chain: a model call with its own messages.

    Its name is how later steps of the chain read its output (``steps.<name>``),
    so it is an identifier, unique within the variant.
    """

    name: str
    #: The model this step is sent to; ``None`` uses the variant's model.
    model: str | None = None
    messages: list[MessageTemplate]
    #: TestBench tools and MCP servers the model may call; any makes the step a tool loop
    #: (ADR 0006). Only those the operator allows the agent are given.
    tools: list[str] = []

    @model_validator(mode="after")
    def validate_step(self) -> "PromptStep":
        if not STEP_NAME.fullmatch(self.name):
            raise ValueError(
                f"Step name '{self.name}' is not an identifier: use lowercase letters, "
                "digits and '_', not starting with a digit."
            )
        if not self.messages:
            raise ValueError(f"Step '{self.name}' has no messages.")
        duplicates = sorted({tool for tool in self.tools if self.tools.count(tool) > 1})
        if duplicates:
            raise ValueError(f"Step '{self.name}' names tools twice: {', '.join(duplicates)}")
        return self


class PromptVariant(BaseModel):
    """A variant of a prompt with specific model, variable declarations, and messages.

    A variant either sends one prompt (``messages``) or is a step chain
    (``steps``: prompt steps run one after the other, each able to read the
    outputs of the steps before it). Using both at once is rejected, so it is
    always clear what an agent sends. A single prompt is run as a chain of one
    step without a name.
    """

    name: str
    description: str | None = None
    model: str | None = None
    vars: dict[str, PromptVariableDefinition] = {}
    messages: list[MessageTemplate] = []
    steps: list[PromptStep] = []

    @model_validator(mode="after")
    def validate_messages_or_steps(self) -> "PromptVariant":
        if self.messages and self.steps:
            raise ValueError("A variant uses either 'messages' or 'steps', not both.")
        # Later steps read a step's output by its name, so a name identifies one step.
        names = [step.name for step in self.steps]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Duplicate step names: {', '.join(duplicates)}")
        return self

    def chain(self) -> list[str | None]:
        """The names of the steps the variant runs, in order; ``[None]`` for a single prompt."""
        return [step.name for step in self.steps] or [None]

    def templates_for(self, step: str | None) -> list[MessageTemplate]:
        """The message templates of the step named *step*, or the plain ``messages`` without one.

        Raises:
            ValueError: The variant has no step of that name.
        """
        if step is None:
            return self.messages
        return self._step(step).messages

    def model_for(self, step: str | None) -> str | None:
        """The model the step named *step* names for itself, else the variant's own."""
        if step is not None and (model := self._step(step).model):
            return model
        return self.model

    def tools_for(self, step: str | None) -> list[str]:
        """The tools the step named *step* names; a single prompt has none."""
        return [] if step is None else self._step(step).tools

    def _step(self, name: str) -> PromptStep:
        for step in self.steps:
            if step.name == name:
                return step
        raise ValueError(f"Variant '{self.name}' has no step '{name}'.")


class PromptDefinition(BaseModel):
    """An agent definition (``agent.yaml``): the agent's identity, endpoint, class and variants."""

    name: str
    summary: str | None = None
    description: str | None = None
    endpoint_path: str
    class_path: str
    default_model: str
    default_variant: str
    variants: list[PromptVariant]

    @field_validator("variants")
    @classmethod
    def validate_variants(cls, v: list[PromptVariant]) -> list[PromptVariant]:
        if not v:
            raise ValueError("At least one variant is required")
        names = [variant.name for variant in v]
        if any(not name.strip() for name in names):
            raise ValueError("Variant names must not be empty")
        # Variants are looked up by name, so a second one of the same name is dead.
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Duplicate variant names: {', '.join(duplicates)}")
        return v

    @field_validator("endpoint_path")
    @classmethod
    def validate_endpoint_path(cls, v: str) -> str:
        if not v.startswith("/"):
            raise ValueError("'endpoint_path' must start with '/'.")
        return v


def check_step_tools(definition: PromptDefinition, known: frozenset[str], source: object) -> None:
    """Refuse a step naming a tool that is neither a TestBench tool nor a configured server.

    A typo would otherwise run the step without the tool, unnoticed (ADR 0006).

    Raises:
        ValueError: A step names an unknown tool; the message names *source*.
    """
    for variant in definition.variants:
        for step in variant.steps:
            unknown = sorted(set(step.tools) - known)
            if unknown:
                raise ValueError(
                    f"Agent definition '{source}': step '{step.name}' of variant "
                    f"'{variant.name}' names unknown tools: {', '.join(unknown)}. "
                    "A tool is a TestBench tool or a configured MCP server."
                )


class Message(BaseModel):
    """A message in the conversation."""

    role: Literal["system", "user", "assistant"] = "user"
    content: str


class Prompt(BaseModel):
    """A prompt ready to be sent to an LLM."""

    model_name: str = Field(description="The name of the model that should be used for this prompt")
    messages: list[Message] = Field(description="The messages, ready to be sent to an LLM")


class PromptVariantResponse(BaseModel):
    """Public representation of a prompt variant, safe to expose via the API."""

    name: str
    description: str | None = None
    model: str
    vars: dict[str, PromptVariableDefinition]


class PromptDetailsResponse(BaseModel):
    """Response model for the prompt details endpoint."""

    name: str
    summary: str | None = None
    description: str | None = None
    file: Path
    default_variant: str
    variants: list[PromptVariantResponse]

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


class PromptStep(BaseModel):
    """One step of a multi-step variant: a name for people and the messages to send.

    The agent addresses a step by its position in the variant's ``steps`` list,
    so the name is free text and may be translated.
    """

    name: str
    messages: list[MessageTemplate]

    @model_validator(mode="after")
    def validate_step(self) -> "PromptStep":
        if not self.name.strip():
            raise ValueError("Step names must not be empty.")
        if not self.messages:
            raise ValueError(f"Step '{self.name}' has no messages.")
        return self


class PromptVariant(BaseModel):
    """A variant of a prompt with specific model, variable declarations, and messages.

    A variant either sends one prompt (``messages``) or drives an agent that asks
    the model several times (``steps``: an ordered list of named steps, each with
    its own messages). Using both at once is rejected, so it is always clear what
    an agent renders.
    """

    name: str
    description: str | None = None
    model: str | None = None
    vars: dict[str, PromptVariableDefinition] = {}
    messages: list[MessageTemplate]
    steps: list[PromptStep] = []

    @model_validator(mode="after")
    def validate_messages_or_steps(self) -> "PromptVariant":
        if self.messages and self.steps:
            raise ValueError("A variant uses either 'messages' or 'steps', not both.")
        # The web console shows and saves steps by name, so a name identifies one step.
        names = [step.name for step in self.steps]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Duplicate step names: {', '.join(duplicates)}")
        return self

    def templates_for(self, step: int | None) -> list[MessageTemplate]:
        """The message templates of step number *step*, or the plain ``messages`` without one.

        Args:
            step: Zero-based position in ``steps``; ``None`` for the variant's ``messages``.

        Raises:
            ValueError: The variant has no step at that position.
        """
        if step is None:
            return self.messages
        if not 0 <= step < len(self.steps):
            raise ValueError(
                f"Variant '{self.name}' has no step {step + 1}; it has {len(self.steps)} step(s)."
            )
        return self.steps[step].messages


class PromptDefinition(BaseModel):
    """A prompt definition with multiple variants."""

    name: str
    summary: str | None = None
    description: str | None = None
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

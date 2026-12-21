"""Custom models from 'class_path', for models named "custom:<name>" (ADR 0005).

'class_path' names either a pydantic-ai ``Model`` (a subclass, or a function
returning one), built as ``cls(model_name, **providers.custom)``, or an old
``LLMClient`` subclass. The latter is built as before, ``cls(None, timeout=…,
max_retries=…)``, and wrapped as a ``Model`` that answers text only: it gets
no tools, and structured answers are asked for in the prompt.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    UserPromptPart,
)
from pydantic_ai.models import Model
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.profiles import ModelProfile
from pydantic_ai.usage import RequestUsage

from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.utils.import_utils import load_class_from_path

# A wrapped LLMClient cannot call tools or send a schema: the output schema goes into the prompt.
_LEGACY_PROFILE = ModelProfile(
    supports_tools=False,
    supports_json_schema_output=False,
    supports_json_object_output=False,
    default_structured_output_mode="prompted",
)

_warned_class_paths: set[str] = set()


@dataclass
class CustomModel:
    """A built custom model, and what to call to release it, if anything."""

    model: Model
    close: Callable[[], Awaitable[None]] | None = None


def build_custom_model(
    class_path: str,
    model_name: str,
    model_kwargs: dict[str, Any],
    client_kwargs: dict[str, Any],
) -> CustomModel:
    """
    Build the model 'class_path' names for *model_name*.

    Args:
        class_path: Import path of a ``Model`` subclass, a function returning a
            ``Model``, or an ``LLMClient`` subclass.
        model_name: The model name without its "custom:" prefix.
        model_kwargs: Keyword arguments for a ``Model``, from ``providers.custom``.
        client_kwargs: Keyword arguments for an ``LLMClient`` (timeout, max_retries).

    Raises:
        ValueError: If 'class_path' names neither, or the function returns no ``Model``.
    """
    target = load_class_from_path(class_path)
    if isinstance(target, type) and issubclass(target, LLMClient):
        if class_path not in _warned_class_paths:
            _warned_class_paths.add(class_path)
            logger.warning(
                "Custom LLM client '%s' is an LLMClient subclass, which is deprecated: it "
                "answers text only. Implement a pydantic-ai Model instead.",
                class_path,
            )
        client = target(None, **client_kwargs)
        return CustomModel(model=legacy_client_model(client, model_name), close=client.close)
    if not callable(target):
        raise ValueError(f"'class_path' '{class_path}' names neither a Model nor an LLMClient.")
    model = target(model_name, **model_kwargs)
    if not isinstance(model, Model):
        raise ValueError(
            f"'class_path' '{class_path}' returned {type(model).__name__}, not a pydantic-ai Model."
        )
    return CustomModel(model=model)


def legacy_client_model(client: LLMClient, model_name: str) -> Model:
    """Wrap an ``LLMClient`` as a ``Model`` that answers with its text."""

    async def answer(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        result = await client.query_llm_with_usage(model_name, to_messages(messages, info))
        usage = (
            RequestUsage(
                input_tokens=result.usage.input_tokens, output_tokens=result.usage.output_tokens
            )
            if result.usage is not None
            else RequestUsage(unmeasured_requests=1)
        )
        return ModelResponse(parts=[TextPart(content=result.text)], usage=usage)

    return FunctionModel(answer, model_name=model_name, profile=_LEGACY_PROFILE)


def to_messages(messages: list[ModelMessage], info: AgentInfo | None = None) -> list[Message]:
    """Convert pydantic-ai message history back into the service's messages."""
    result: list[Message] = []
    if info is not None and info.instructions:
        result.append(Message(role="system", content=info.instructions))
    for message in messages:
        if isinstance(message, ModelResponse):
            if message.text:
                result.append(Message(role="assistant", content=message.text))
            continue
        assert isinstance(message, ModelRequest)
        for part in message.parts:
            if isinstance(part, SystemPromptPart):
                result.append(Message(role="system", content=part.content))
            elif isinstance(part, UserPromptPart) and isinstance(part.content, str):
                result.append(Message(role="user", content=part.content))
            elif isinstance(part, RetryPromptPart):
                result.append(Message(role="user", content=part.model_response()))
    return result

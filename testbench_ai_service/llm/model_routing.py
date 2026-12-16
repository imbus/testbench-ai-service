"""One client for a whole agent run, whatever models its prompt steps name.

A step chain may name another model per step, and a model decides which provider
it is sent to. The agent still gets one ``LLMClient``: this one hands each
query to the client for the model the query names.
"""

from collections.abc import Callable
from typing import Any, TypeVar

from testbench_ai_service.llm.base import LLMClient, LLMResult, StructuredResult
from testbench_ai_service.models.prompt import Message

T = TypeVar("T")


class ModelRoutingClient(LLMClient):
    """Sends every query to the client that *client_for* returns for its model.

    *client_for* is asked once per model; the clients it returns are owned by
    whoever built them (the factory caches and closes them), not by this one.
    """

    def __init__(self, client_for: Callable[[str], LLMClient]) -> None:
        self._client_for = client_for
        self._clients: dict[str, LLMClient] = {}

    def client(self, model: str) -> LLMClient:
        """The client queries for *model* go to."""
        if model not in self._clients:
            self._clients[model] = self._client_for(model)
        return self._clients[model]

    async def query_llm(self, model: str, messages: list[Message], **kwargs: Any) -> str:
        return await self.client(model).query_llm(model=model, messages=messages, **kwargs)

    async def query_llm_with_usage(
        self, model: str, messages: list[Message], **kwargs: Any
    ) -> LLMResult:
        return await self.client(model).query_llm_with_usage(
            model=model, messages=messages, **kwargs
        )

    def supports_structured_output(self, model: str) -> bool:
        return self.client(model).supports_structured_output(model)

    async def query_structured_with_usage(
        self, model: str, messages: list[Message], output_type: type[T], **kwargs: Any
    ) -> StructuredResult[T]:
        return await self.client(model).query_structured_with_usage(
            model=model, messages=messages, output_type=output_type, **kwargs
        )

    async def close(self) -> None:
        """Nothing to release: the clients belong to whoever *client_for* got them from."""

"""One client per run that sends each query to the client of its model."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from testbench_ai_service.llm.base import LLMResult
from testbench_ai_service.llm.model_routing import ModelRoutingClient


def _client(name):
    return SimpleNamespace(
        query_llm=AsyncMock(return_value=name),
        query_llm_with_usage=AsyncMock(return_value=LLMResult(text=name)),
    )


async def test_each_query_goes_to_the_client_of_its_model():
    clients = {"gpt-5.5": _client("openai"), "claude-x": _client("anthropic")}
    routing = ModelRoutingClient(clients.__getitem__)

    first = await routing.query_llm(model="gpt-5.5", messages=[])
    second = await routing.query_llm_with_usage(model="claude-x", messages=[])

    assert (first, second.text) == ("openai", "anthropic")
    clients["gpt-5.5"].query_llm.assert_awaited_once_with(model="gpt-5.5", messages=[])


async def test_a_models_client_is_asked_for_once():
    asked = []

    def client_for(model):
        asked.append(model)
        return _client(model)

    routing = ModelRoutingClient(client_for)
    await routing.query_llm(model="m", messages=[])
    await routing.query_llm(model="m", messages=[])

    assert asked == ["m"]

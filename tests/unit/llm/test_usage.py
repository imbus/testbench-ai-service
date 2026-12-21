from unittest.mock import MagicMock

import pytest

from testbench_ai_service.llm.base import LLMClient, LLMResult, token_count
from testbench_ai_service.models.prompt import Message

MESSAGES = [Message(role="user", content="q")]


class TestTokenCount:
    @pytest.mark.parametrize("value", [None, "12", 1.5, True, MagicMock()])
    def test_anything_but_an_int_is_not_a_count(self, value):
        assert token_count(value) is None

    def test_an_int_is_a_count(self):
        assert token_count(0) == 0


class TestBaseDefault:
    @pytest.mark.asyncio
    async def test_a_custom_client_reports_no_usage(self):
        class Custom(LLMClient):
            def __init__(self, api_key=None):
                pass

            async def query_llm(self, model, messages, *args, **kwargs):
                return "custom"

            async def close(self):
                pass

        assert await Custom().query_llm_with_usage("m", MESSAGES) == LLMResult(text="custom")

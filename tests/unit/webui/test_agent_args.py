"""``GET /agents/args`` and the translation of an ``ARGS_CLASS`` into form fields."""

from enum import Enum
from pathlib import Path
from unittest.mock import patch

from pydantic import BaseModel, Field

from testbench_ai_service.agents.generate_test_ideas.model import RequirementAgentArgs
from testbench_ai_service.agents.test_planner.model import TestPlannerArgs
from testbench_ai_service.models.agent import AgentArgs
from testbench_ai_service.models.config import AgentConfig, PromptConfig
from testbench_ai_service.webui.agent_args import describe_agent_args, describe_args_schema


def _by_name(fields):
    return {field.name: field for field in fields}


class _Mode(str, Enum):
    FAST = "fast"
    SLOW = "slow"


class _Inner(BaseModel):
    size: int = 3


class _Sample(AgentArgs):
    url: str = Field(description="Where to go.")
    limit: int | None = 20
    ratio: float = 0.5
    enabled: bool = True
    mode: _Mode = _Mode.FAST
    tags: list[str] | None = None
    api_password: str | None = None
    mixed: int | str = 1
    nested: _Inner = Field(default_factory=_Inner)
    numbers: list[int] = Field(default_factory=list)


class TestDescribeArgsSchema:
    def test_each_simple_type_gets_its_control(self):
        fields = _by_name(describe_args_schema(_Sample.model_json_schema()))

        assert fields["url"].type == "string"
        assert fields["limit"].type == "integer"
        assert fields["ratio"].type == "number"
        assert fields["enabled"].type == "boolean"
        assert fields["tags"].type == "list"

    def test_a_string_enum_carries_its_choices(self):
        field = _by_name(describe_args_schema(_Sample.model_json_schema()))["mode"]

        assert field.type == "enum"
        assert field.choices == ["fast", "slow"]
        assert field.default == "fast"

    def test_optional_fields_are_nullable_with_their_default(self):
        field = _by_name(describe_args_schema(_Sample.model_json_schema()))["limit"]

        assert field.nullable is True
        assert field.has_default is True
        assert field.default == 20

    def test_a_field_without_default_is_required(self):
        field = _by_name(describe_args_schema(_Sample.model_json_schema()))["url"]

        assert field.required is True
        assert field.has_default is False
        assert field.description == "Where to go."

    def test_credentials_are_marked_secret(self):
        fields = _by_name(describe_args_schema(_Sample.model_json_schema()))

        assert fields["api_password"].secret is True
        assert fields["url"].secret is False

    def test_shapes_without_a_form_control_are_other(self):
        fields = _by_name(describe_args_schema(_Sample.model_json_schema()))

        assert fields["mixed"].type == "other"
        assert fields["numbers"].type == "other"

    def test_a_nested_table_is_flattened_into_dotted_names(self):
        fields = _by_name(describe_args_schema(_Sample.model_json_schema()))

        assert "nested" not in fields
        assert fields["nested.size"].type == "integer"
        assert fields["nested.size"].default == 3

    def test_the_test_planner_embedding_table(self):
        fields = _by_name(describe_args_schema(TestPlannerArgs.model_json_schema()))

        assert fields["embedding.provider"].type == "enum"
        assert fields["embedding.provider"].choices == ["openai", "azure_openai", "local"]
        assert fields["embedding.provider"].default == "openai"
        assert fields["cluster_threshold"].type == "number"

    def test_fields_keep_schema_order(self):
        names = [
            field.name for field in describe_args_schema(RequirementAgentArgs.model_json_schema())
        ]

        assert names[:4] == ["rm_service_url", "rm_username", "rm_password", "rm_projects"]

    def test_no_schema_means_no_fields(self):
        assert describe_args_schema(None) == []


def _agent(class_path: str) -> AgentConfig:
    return AgentConfig(
        enabled=True,
        endpoint_path="/x",
        class_path=class_path,
        prompt=PromptConfig(file=Path("x.yaml")),
    )


class TestDescribeAgentArgs:
    def test_a_built_in_agent_with_args(self):
        schema = describe_agent_args(
            _agent("testbench_ai_service.agents.generate_test_ideas.agent.RequirementAgent")
        )

        assert schema.available is True
        assert "max_requirements" in _by_name(schema.fields)

    def test_an_agent_that_declares_no_args_has_no_fields(self):
        schema = describe_agent_args(
            _agent("testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer")
        )

        assert schema.available is True
        assert schema.fields == []

    def test_an_agent_that_cannot_be_imported_is_unavailable(self):
        schema = describe_agent_args(_agent("no.such.module.Agent"))

        assert schema.available is False
        assert schema.reason


class TestRoute:
    def test_needs_a_session(self, client):
        assert client.get("/admin/api/agents/args").status_code == 401

    def test_is_open_to_a_non_admin(self, client, login):
        login(roles=["Tester"])

        response = client.get("/admin/api/agents/args")

        assert response.status_code == 200
        assert "test_case_set_reviewer" in response.json()["agents"]

    def test_lists_the_args_of_an_agent_with_args_class(self, make_app, tb_connection):
        from fastapi.testclient import TestClient  # noqa: PLC0415

        app = make_app(
            agents={
                "generate_test_ideas": {
                    "enabled": False,
                    "endpoint_path": "/generate-test-ideas",
                    "class_path": "testbench_ai_service.agents.generate_test_ideas.agent.RequirementAgent",
                    "prompt": {"file": "generate_test_ideas/prompt.yaml"},
                }
            }
        )
        with TestClient(app, raise_server_exceptions=False) as client:
            with patch("testbench_ai_service.webui.auth.TBConnection", return_value=tb_connection):
                client.post("/admin/api/session", json={"username": "a", "password": "pw"})
            body = client.get("/admin/api/agents/args").json()

        fields = _by_name_dicts(body["agents"]["generate_test_ideas"]["fields"])
        assert fields["create_test_case_sets"]["type"] == "boolean"
        assert fields["create_test_case_sets"]["default"] is True
        assert fields["rm_password"]["secret"] is True


def _by_name_dicts(fields):
    return {field["name"]: field for field in fields}

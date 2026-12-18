from types import SimpleNamespace
from unittest.mock import AsyncMock
from unittest.mock import patch as mock_patch

import pytest
from fastapi import status

from testbench_ai_service.auth import validate_auth_token
from testbench_ai_service.config import AppConfig
from testbench_ai_service.models.config import ProjectAgentConfig, ProjectConfig
from testbench_ai_service.models.testbench import ProjectRole, UserReference
from tests.integration.conftest import CYCLE_KEY, PROJECT_KEY, PROJECT_NAME, TOV_KEY
from tests.integration.helpers import (
    build_locked_structure_tree,
    build_multi_unlocked_structure_tree,
    build_tcs_catalog,
    build_two_node_structure_tree,
    build_unlocked_structure_tree,
)

_ENDPOINT = "/test-case-set-reviews"

_PATCH_GET_PROJECT_NAME = "testbench_ai_service.utils.agent.get_project_name"
_PATCH_GET_CATALOG = (
    "testbench_ai_service.agents.test_case_set_reviewer.agent.get_test_case_set_catalog"
)
_PATCH_GET_TREE = "testbench_ai_service.utils.testbench.get_test_structure_tree"
_PATCH_GET_DETAILS = (
    "testbench_ai_service.agents.test_case_set_reviewer.agent.get_test_case_set_details"
)
# The job reads the details through its own import; both must return the same data.
_PATCH_GET_JOB_DETAILS = "testbench_ai_service.agents.test_case_set_job.get_test_case_set_details"
_PATCH_GET_PROJECT_ROLES = "testbench_ai_service.agents.routes.get_project_roles"
_PATCH_PATCH_STARTED = "testbench_ai_service.agents.test_case_set_reviewer.agent.patch_review_started_for_test_structure_element"
_PATCH_PATCH_RESULT = "testbench_ai_service.agents.test_case_set_reviewer.agent.patch_review_result_for_test_structure_element"


@pytest.fixture(autouse=True)
def patches(mocker):
    """Default happy-path patch state. Tests override only what differs."""
    get_details = mocker.patch(
        _PATCH_GET_DETAILS, return_value=build_tcs_catalog()["iTB-TC-66"].details
    )
    mocker.patch(_PATCH_GET_JOB_DETAILS, new=get_details)
    return SimpleNamespace(
        get_project_name=mocker.patch(_PATCH_GET_PROJECT_NAME, return_value=PROJECT_NAME),
        get_catalog=mocker.patch(_PATCH_GET_CATALOG, return_value=build_tcs_catalog()),
        get_tree=mocker.patch(_PATCH_GET_TREE, return_value=build_unlocked_structure_tree("spec")),
        get_details=get_details,
        get_project_roles=mocker.patch(
            _PATCH_GET_PROJECT_ROLES,
            return_value=[ProjectRole.TestDesigner],
        ),
        patch_started=mocker.patch(_PATCH_PATCH_STARTED, new_callable=AsyncMock, return_value=None),
        patch_result=mocker.patch(_PATCH_PATCH_RESULT, new_callable=AsyncMock, return_value=None),
    )


class TestHappyPath:
    """202 responses for well-formed requests."""

    def test_returns_202_with_cycle_key(self, post):
        assert post(_ENDPOINT, cycle_key=CYCLE_KEY).status_code == status.HTTP_202_ACCEPTED

    def test_returns_202_without_cycle_key(self, post):
        """ToV-level review — no cycle_key in the request."""
        assert post(_ENDPOINT).status_code == status.HTTP_202_ACCEPTED

    def test_response_body_is_accepted(self, post):
        assert post(_ENDPOINT, cycle_key=CYCLE_KEY).json()["status"] == "accepted"

    def test_multiple_items_all_reviewed(self, post, patches):
        """Two test case sets in the catalog → both get a review-started + review-result patch."""
        patches.get_catalog.return_value = {
            **build_tcs_catalog("iTB-TC-66", "17"),
            **build_tcs_catalog("iTB-TC-67", "18"),
        }
        patches.get_tree.return_value = build_multi_unlocked_structure_tree("spec")

        response = post(_ENDPOINT, cycle_key=CYCLE_KEY, element_type="TESTTHEME")

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert patches.patch_started.call_count == 2
        assert patches.patch_result.call_count == 2


class TestWithWarnings:
    """202 + warnings when some items are locked."""

    def test_partial_lock_returns_202_with_warnings(self, post, patches):
        """First item locked, second item free → 202 with one warning."""
        patches.get_catalog.return_value = {
            **build_tcs_catalog("iTB-TC-66", "17"),
            **build_tcs_catalog("iTB-TC-67", "18"),
        }
        patches.get_tree.return_value = build_two_node_structure_tree("spec")

        body = post(_ENDPOINT, cycle_key=CYCLE_KEY, element_type="TESTTHEME").json()

        assert body.get("warnings") is not None
        assert len(body["warnings"]) == 1


class TestErrorPaths:
    """4xx responses for invalid conditions."""

    def test_all_items_locked_returns_409(self, post, patches):
        """Precheck fails when every item is locked — service returns 409 Conflict."""
        patches.get_tree.return_value = build_locked_structure_tree("spec")

        assert post(_ENDPOINT, cycle_key=CYCLE_KEY).status_code == status.HTTP_409_CONFLICT

    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            (
                "Jane Doe",
                "because 'Jane Doe' is entered as the responsible person (UID: iTB-TC-66)",
            ),
            ("", "because someone else is entered as the responsible person (UID: iTB-TC-66)"),
        ],
    )
    def test_responsible_other_user_returns_409(self, post, patches, mocker, name, expected):
        details = build_tcs_catalog()["iTB-TC-66"].details
        details.spec.responsible = UserReference(key="99", name=name)
        patches.get_details.return_value = details
        mocker.patch(
            "testbench_ai_service.agents.test_case_set_reviewer.agent.check_min_testbench_version",
            return_value=None,
        )

        response = post(_ENDPOINT, cycle_key=CYCLE_KEY, language="en")

        assert response.status_code == status.HTTP_409_CONFLICT
        assert expected in response.json()["detail"]

    def test_insufficient_role_returns_403(self, post, patches):
        patches.get_project_roles.return_value = []

        assert post(_ENDPOINT, cycle_key=CYCLE_KEY).status_code == status.HTTP_403_FORBIDDEN

    def test_disabled_agent_returns_404(self, app, post):
        """Use case disabled for this project → 404 Not Found."""
        with mock_patch("testbench_ai_service.config.validate_tb_server_url"):
            app.state.config = AppConfig(
                tb_server_url="https://localhost:9443/api/",
                projects={
                    PROJECT_NAME: ProjectConfig(
                        agents={"test_case_set_reviewer": ProjectAgentConfig(enabled=False)}
                    )
                },
            )

        assert post(_ENDPOINT, cycle_key=CYCLE_KEY).status_code == status.HTTP_404_NOT_FOUND

    def test_missing_auth_returns_401(self, app, client):
        """No Authorization header → 401 Unauthorized."""
        app.dependency_overrides.pop(validate_auth_token, None)
        response = client.post(_ENDPOINT, json={"project_key": PROJECT_KEY, "tov_key": TOV_KEY})

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_invalid_payload_returns_422(self, client):
        """Missing required fields → 422 Unprocessable Entity from Pydantic validation."""
        response = client.post(_ENDPOINT, json={"cycle_key": CYCLE_KEY})

        assert response.status_code == status.HTTP_422_UNPROCESSABLE_CONTENT

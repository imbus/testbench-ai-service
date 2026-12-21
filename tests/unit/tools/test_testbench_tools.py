"""The TestBench tools read with the user's rights and tell the model what they cannot read."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import requests

from testbench_ai_service.llm.base import LLMProvider
from testbench_ai_service.models.agent import ExecutionContext
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import (
    RequirementAssignment,
    TestCaseSetDetails,
    TestStructureTree,
    TestThemeDetails,
)
from testbench_ai_service.tools import testbench as tools
from testbench_ai_service.tools.names import TESTBENCH_TOOLS
from testbench_ai_service.tools.run import ToolDeps, ToolItem, ToolRun
from testbench_ai_service.utils import rm_service
from testbench_ai_service.utils.rm_service import (
    ExtendedRequirement,
    ExtendedRequirementKey,
    RmServiceArgs,
)

OWN = ToolItem(test_case_set_key="77", test_case_set_uid="P-TC-77")


def _context(**overrides) -> ExecutionContext:
    return ExecutionContext(
        agent_key="test_case_set_reviewer",
        user_key="U1",
        project_key="P1",
        project_name="Project",
        tov_key="T1",
        language=LanguageOption.ENGLISH,
        llm_config=LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o"),
        prompt_config=PromptConfig(file="prompts/test.yaml"),
        templates_dir="templates",
        **overrides,
    )


def _ctx(item: ToolItem = OWN, rm: RmServiceArgs | None = None) -> SimpleNamespace:
    run = ToolRun(context=_context(), conn=MagicMock(), rm_service=rm)
    return SimpleNamespace(deps=ToolDeps(run=run, item=item))


def _details(key: str = "77", requirements: tuple[str, ...] = ()) -> TestCaseSetDetails:
    return TestCaseSetDetails.model_validate(
        {
            "key": key,
            "numbering": "1.3",
            "path": "/Platform/Zero",
            "uniqueID": f"P-TC-{key}",
            "name": "Zero",
            "spec": {
                "key": f"spec-{key}",
                "description": "<html><body><p>Checks <b>zero</b> discounts.</p></body></html>",
                "reviewComment": "",
                "status": "InProgress",
                "priority": "Undefined",
                "preConditions": [],
                "postConditions": [],
                "udfs": [],
                "tags": [],
                "references": [],
                "requirements": [{"key": key, "edited": False} for key in requirements],
            },
            "testCases": [],
            "testSequence": [],
            "parameters": [],
            "keywords": [],
        }
    )


def _base(key: str, uid: str, parent: str, name: str) -> dict:
    return {
        "key": key,
        "numbering": "1",
        "path": "/",
        "parentKey": parent,
        "name": name,
        "uniqueID": uid,
        "matchesFilter": True,
    }


def _structure() -> TestStructureTree:
    return TestStructureTree.model_validate(
        {
            "root": {"base": _base("T1", "P-TOV-1", "", "TOV"), "filters": []},
            "nodes": [
                {"base": _base("10", "P-TT-10", "T1", "Discounts"), "filters": []},
                {"base": _base("77", "P-TC-77", "10", "Zero")},
                {"base": _base("78", "P-TC-78", "10", "Max")},
                {"base": _base("90", "P-TC-90", "T1", "Elsewhere")},
            ],
        }
    )


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


def test_the_toolset_holds_exactly_the_named_tools():
    assert set(tools.TESTBENCH_TOOLSET.tools) == TESTBENCH_TOOLS


class TestReadTestCaseSet:
    async def test_reads_the_named_set_as_json_with_plain_text(self, monkeypatch):
        monkeypatch.setattr(tools, "get_test_case_set_details", lambda _c, _p, key: _details(key))

        data = json.loads(await tools.read_test_case_set(_ctx(), "78"))

        assert data["key"] == "78"
        assert data["spec"]["description"] == "Checks zero discounts."

    async def test_without_a_key_reads_the_current_set(self, monkeypatch):
        asked = []
        monkeypatch.setattr(
            tools, "get_test_case_set_details", lambda _c, _p, key: asked.append(key) or _details()
        )

        await tools.read_test_case_set(_ctx())

        assert asked == ["77"]

    @pytest.mark.parametrize(
        ("status", "answer"),
        [
            (404, "Test case set '5' was not found in TestBench."),
            (
                403,
                (
                    "TestBench refused to show Test case set '5': the user who started the "
                    "agent lacks the permission."
                ),
            ),
        ],
    )
    async def test_a_refusal_or_absence_is_the_answer(self, monkeypatch, status, answer):
        def refuse(*_args):
            raise _http_error(status)

        monkeypatch.setattr(tools, "get_test_case_set_details", refuse)

        assert await tools.read_test_case_set(_ctx(), "5") == answer

    async def test_any_other_error_ends_the_step(self, monkeypatch):
        def fail(*_args):
            raise _http_error(500)

        monkeypatch.setattr(tools, "get_test_case_set_details", fail)

        with pytest.raises(requests.HTTPError):
            await tools.read_test_case_set(_ctx(), "5")

    async def test_without_a_current_set_it_says_so(self):
        answer = await tools.read_test_case_set(_ctx(item=ToolItem()))

        assert "give the key of a test case set" in answer


class TestStructureTools:
    @pytest.fixture(autouse=True)
    def structure(self, monkeypatch):
        loads = []

        def load(*args):
            loads.append(args)
            return _structure()

        monkeypatch.setattr(tools, "get_test_structure_tree", load)
        return loads

    async def test_siblings_are_the_other_sets_of_the_same_theme(self):
        data = json.loads(await tools.list_sibling_test_case_sets(_ctx()))

        assert data == [{"key": "78", "numbering": "1", "name": "Max"}]

    async def test_the_structure_is_loaded_once_per_run(self, structure):
        ctx = _ctx()

        await tools.list_sibling_test_case_sets(ctx)
        await tools.list_sibling_test_case_sets(ctx)

        assert len(structure) == 1

    async def test_the_theme_is_the_parent_of_the_current_set(self, monkeypatch):
        theme = TestThemeDetails.model_validate(
            {
                "spec": {
                    "key": "spec-10",
                    "description": "<p>All discounts</p>",
                    "reviewComment": "",
                    "status": "InProgress",
                    "priority": "Undefined",
                    "udfs": [],
                    "tags": [],
                    "requirements": [],
                    "references": [],
                }
            }
        )
        monkeypatch.setattr(tools, "get_test_theme_details", lambda _c, _p, key: theme)

        data = json.loads(await tools.read_test_theme(_ctx()))

        assert (data["key"], data["name"]) == ("10", "Discounts")
        assert data["spec"]["description"] == "All discounts"

    async def test_a_set_below_the_root_has_no_theme(self):
        ctx = _ctx(item=ToolItem(test_case_set_key="90", test_case_set_uid="P-TC-90"))

        assert await tools.read_test_theme(ctx) == (
            "The current test case set is not inside a test theme."
        )

    async def test_a_set_outside_the_structure_says_so(self):
        ctx = _ctx(item=ToolItem(test_case_set_key="5", test_case_set_uid="P-TC-5"))

        assert "not in the test structure" in await tools.list_sibling_test_case_sets(ctx)


THEME = ToolItem(test_theme_key="10", test_theme_uid="P-TT-10")


class TestThemeItem:
    """The test idea generator's item is a test theme, not a test case set."""

    @pytest.fixture(autouse=True)
    def structure(self, monkeypatch):
        tree = _structure()
        tree.nodes.append(
            tree.nodes[0].__class__.model_validate(
                {"base": _base("11", "P-TT-11", "10", "Rates"), "filters": []}
            )
        )
        tree.nodes.append(
            tree.nodes[1].__class__.model_validate({"base": _base("79", "P-TC-79", "11", "Rate")})
        )
        monkeypatch.setattr(tools, "get_test_structure_tree", lambda *_args: tree)

    async def test_lists_every_set_below_the_theme_also_in_sub_themes(self):
        data = json.loads(await tools.list_theme_test_case_sets(_ctx(item=THEME)))

        assert [entry["key"] for entry in data] == ["77", "78", "79"]

    async def test_a_test_case_set_item_lists_the_sets_of_its_theme(self):
        data = json.loads(await tools.list_theme_test_case_sets(_ctx()))

        assert [entry["key"] for entry in data] == ["77", "78", "79"]

    async def test_reads_the_theme_itself(self, monkeypatch):
        keys = []

        def theme_details(_c, _p, key):
            keys.append(key)
            raise _http_error(404)

        monkeypatch.setattr(tools, "get_test_theme_details", theme_details)

        await tools.read_test_theme(_ctx(item=THEME))

        assert keys == ["10"]

    async def test_a_set_needs_a_key_and_set_tools_say_they_do_not_fit(self):
        ctx = _ctx(item=THEME)

        assert "give the key" in await tools.read_test_case_set(ctx)
        assert "needs a current test case set" in await tools.list_sibling_test_case_sets(ctx)
        assert "needs a current test case set" in await tools.read_requirement(ctx, "R-1")


class TestReadExecutionResults:
    FAILED = ToolItem(
        test_case_set_key="77",
        test_case_set_uid="P-TC-77",
        execution_key="E7",
        test_case_uid="TC-2",
    )

    def _executed(self) -> TestCaseSetDetails:
        data = _details().model_dump(mode="json")
        data["exec"] = {
            "key": "E7",
            "comments": "<p>Run on <b>staging</b></p>",
            "udfs": [],
            "tags": [],
        }

        def case(uid, index, verdict, comment):
            return {
                "uniqueID": uid,
                "index": index,
                "spec": {"key": f"s-{uid}", "comments": "", "requirements": []},
                "exec": {
                    "key": f"e-{uid}",
                    "status": "Performed",
                    "tester": {"key": "u1", "name": "ann"},
                    "execStatus": "NotBlocked",
                    "verdict": verdict,
                    "defects": ["D-1"] if verdict == "Fail" else [],
                    "comments": comment,
                },
            }

        data["testCases"] = [
            case("TC-1", 1, "Pass", ""),
            case("TC-2", 2, "Fail", "<p>Timeout in step 3</p>"),
            {
                "uniqueID": "TC-3",
                "index": 3,
                "spec": {"key": "s3", "comments": "", "requirements": []},
            },
        ]
        return TestCaseSetDetails.model_validate(data)

    async def test_reads_every_verdict_with_the_execution_and_marks_the_current_case(
        self, monkeypatch
    ):
        calls = []

        def details(_c, _p, key, execution_key=None):
            calls.append((key, execution_key))
            return self._executed()

        monkeypatch.setattr(tools, "get_test_case_set_details", details)

        data = json.loads(await tools.read_execution_results(_ctx(item=self.FAILED)))

        assert calls == [("77", "E7")]
        first, failed, unexecuted = data["testCases"]
        assert (first["verdict"], "current" in first) == ("Pass", False)
        assert failed["current"] is True
        assert (failed["verdict"], failed["defects"], failed["comment"]) == (
            "Fail",
            ["D-1"],
            "Timeout in step 3",
        )
        assert unexecuted == {"uniqueID": "TC-3", "index": 3, "executed": False}
        assert data["comment"] == "Run on staging"

    async def test_without_an_execution_there_are_no_results(self):
        assert "no results" in await tools.read_execution_results(_ctx())


def _assignment(key: str, rid: str = "R-1") -> RequirementAssignment:
    return RequirementAssignment(
        key=key,
        name="Zero discount",
        id=rid,
        extendedId=f"EXT-{rid}",
        version="2",
        owner="ann",
        status="approved",
        priority="high",
        repositoryId="repo",
    )


class TestReadRequirement:
    @pytest.fixture(autouse=True)
    def testbench(self, monkeypatch):
        monkeypatch.setattr(
            tools, "get_test_case_set_details", lambda *_: _details(requirements=("req-1",))
        )
        calls = []

        def assignments(*args):
            calls.append(args)
            return [_assignment("req-1"), _assignment("req-2", "R-2")]

        monkeypatch.setattr(tools, "get_requirements", assignments)
        return calls

    @pytest.mark.parametrize("key", ["req-1", "R-1", "EXT-R-1"])
    async def test_a_linked_requirement_by_key_id_or_extended_id(self, key):
        data = json.loads(await tools.read_requirement(_ctx(), key))

        assert (data["key"], data["name"]) == ("req-1", "Zero discount")
        assert "description" not in data

    async def test_the_assignments_are_asked_below_the_current_set(self, testbench):
        await tools.read_requirement(_ctx(), "req-1")

        ((_conn, project, root_uid, tov, cycle),) = testbench
        assert (project, root_uid, tov, cycle) == ("P1", "P-TC-77", "T1", None)

    async def test_an_assigned_but_unlinked_requirement_is_refused(self):
        answer = await tools.read_requirement(_ctx(), "req-2")

        assert answer.startswith("Requirement 'req-2' is not linked to the current test case set")

    async def test_the_text_comes_from_the_rm_service_when_configured(self, monkeypatch):
        extended = ExtendedRequirement(
            name="Zero discount",
            extendedID="EXT-R-1",
            key=ExtendedRequirementKey(id="R-1", version="2"),
            owner="ann",
            status="approved",
            priority="high",
            requirement=True,
            description="<p>No discount below 1 EUR.</p>",
            documents=["spec.pdf"],
            baseline="B1",
        )
        fetch = AsyncMock(return_value=[extended])
        monkeypatch.setattr(rm_service, "fetch_requirement_details", fetch)
        rm = RmServiceArgs(rm_service_url="https://rm/", rm_username="u", rm_password="p")

        data = json.loads(await tools.read_requirement(_ctx(rm=rm), "req-1"))

        assert data["description"] == "No discount below 1 EUR."
        assert data["documents"] == ["spec.pdf"]
        assert [a.key for a in fetch.await_args.args[3]] == ["req-1"]

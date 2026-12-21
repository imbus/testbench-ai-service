"""GET /tools: the names a prompt step can give under ``tools`` (ADR 0006)."""

from unittest.mock import patch

from fastapi.testclient import TestClient

from testbench_ai_service.tools.names import TESTBENCH_TOOLS


def _get(app, tb_connection):
    with TestClient(app, raise_server_exceptions=False) as client:
        with patch("testbench_ai_service.webui.auth.TBConnection", return_value=tb_connection):
            client.post("/admin/api/session", json={"username": "a", "password": "pw"})
        return client.get("/admin/api/tools")


def test_anonymous_is_refused(client):
    assert client.get("/admin/api/tools").status_code == 401


def test_every_console_user_sees_the_testbench_tools(client, login):
    login(roles=["Tester"])

    body = client.get("/admin/api/tools").json()

    tools = {tool["name"]: tool for tool in body["tools"]}
    assert set(tools) == TESTBENCH_TOOLS
    assert tools["read_requirement"] == {
        "name": "read_requirement",
        "kind": "testbench",
        "permission": "ReadTovRequirements",
        "allowed_tools": [],
        "projects": None,
    }


def test_mcp_servers_with_their_tools_but_never_url_or_headers(make_app, tb_connection):
    app = make_app(
        mcp_servers={
            "jira": {
                "url": "https://mcp.secret-host.example/jira",
                "allowed_tools": ["get_issue"],
                "headers": {"X-Tenant": "acme"},
            }
        },
        projects={"P": {"mcp_servers": {"wiki": {"url": "https://mcp.example/wiki"}}}},
    )

    response = _get(app, tb_connection)

    servers = {t["name"]: t for t in response.json()["tools"] if t["kind"] == "mcp"}
    assert servers["jira"]["allowed_tools"] == ["jira_get_issue"]
    assert servers["jira"]["projects"] is None
    assert servers["wiki"]["projects"] == ["P"]
    assert "secret-host" not in response.text
    assert "acme" not in response.text

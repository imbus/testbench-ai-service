"""Changing ``tb_server_url`` needs a successful admin login at the new server.

The console's own session belongs to the server it signed in to. Pointing the
service at another TestBench is only allowed for someone who proves, with that
server's credentials, that they administer it; the session then moves over to
the new server and every session from the old one ends.
"""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests
from fastapi.testclient import TestClient

from testbench_ai_service.webui.session import SESSION_COOKIE

OLD_URL = "https://localhost:9443/api/"
NEW_URL = "https://tb-new.example.com:9443/api/"

CONFIG = f"""\
[testbench-ai-service]
tb_server_url = "{OLD_URL}"
port = 8010
"""


@pytest.fixture
def config_file(tmp_path: Path) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(CONFIG, encoding="utf-8")
    return path


@pytest.fixture
def server_app(make_app, config_file: Path):
    app = make_app()
    app.state.config_path = config_file
    return app


@pytest.fixture
def web(server_app):
    with TestClient(server_app, raise_server_exceptions=False) as c:
        yield c


@pytest.fixture(autouse=True)
def clean_reload():
    """hot_reload builds its own LLMFactory; keep it off the network."""
    factory = MagicMock()
    factory.init_clients = MagicMock()
    factory.close_clients = AsyncMock()
    with patch("testbench_ai_service.webui.reload.LLMFactory", MagicMock(return_value=factory)):
        yield


def _connection(roles=("Administrator",), token="tb-token"):
    conn = MagicMock()
    conn.session_token = token
    conn.read_user_roles.return_value = list(roles)
    conn.session = MagicMock()
    conn.get_all_projects.return_value = {"projects": []}
    conn.session.get.return_value.json.return_value = {"key": "u-1"}
    return conn


def sign_in(client: TestClient, username: str = "a.mueller") -> None:
    with patch("testbench_ai_service.webui.auth.TBConnection", return_value=_connection()):
        response = client.post("/admin/api/session", json={"username": username, "password": "pw"})
    assert response.status_code == 200


def csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["tbai_admin_csrf"]}


def apply(client: TestClient, edits, server_login=None, connection=None):
    body = {"edits": edits}
    if server_login is not None:
        body["server_login"] = server_login
    conn = connection or _connection(token="tb-token-new")
    with patch("testbench_ai_service.webui.auth.TBConnection", return_value=conn) as tb:
        response = client.post("/admin/api/config/apply", json=body, headers=csrf(client))
    return response, tb


NEW_SERVER_LOGIN = {"username": "b.admin", "password": "secret"}


def test_preview_says_a_server_change_needs_a_login(web):
    sign_in(web)

    body = web.post(
        "/admin/api/config/preview",
        json={"edits": {"tb_server_url": NEW_URL}},
        headers=csrf(web),
    ).json()

    assert body["valid"] is True
    assert body["server_login_required"] is True
    assert body["new_tb_server_url"] == NEW_URL


def test_preview_of_an_unrelated_change_needs_no_login(web):
    sign_in(web)

    body = web.post(
        "/admin/api/config/preview", json={"edits": {"port": 9999}}, headers=csrf(web)
    ).json()

    assert body["server_login_required"] is False
    assert body["new_tb_server_url"] is None


def test_a_server_change_without_a_login_is_refused_and_not_written(web, config_file):
    sign_in(web)

    response, _tb = apply(web, {"tb_server_url": NEW_URL})

    assert response.status_code == 422
    issues = response.json()["detail"]["issues"]
    assert [issue["path"] for issue in issues] == ["tb_server_url"]
    assert config_file.read_text(encoding="utf-8") == CONFIG


def test_a_server_change_is_refused_when_the_new_server_rejects_the_login(web, config_file):
    sign_in(web)
    rejected = _connection(token=None)

    response, _tb = apply(
        web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN, connection=rejected
    )

    # 422, never 401: a 401 would tell the console its own session expired.
    assert response.status_code == 422
    assert response.json()["detail"]["issues"][0]["path"] == "tb_server_url"
    assert config_file.read_text(encoding="utf-8") == CONFIG
    assert web.get("/admin/api/session").status_code == 200


def test_a_server_change_is_refused_for_a_non_admin_on_the_new_server(web, config_file):
    sign_in(web)

    response, _tb = apply(
        web,
        {"tb_server_url": NEW_URL},
        server_login=NEW_SERVER_LOGIN,
        connection=_connection(roles=("Project User",)),
    )

    assert response.status_code == 422
    assert "Administrator" in response.json()["detail"]["issues"][0]["message"]
    assert config_file.read_text(encoding="utf-8") == CONFIG


def test_a_server_change_is_refused_when_the_new_server_is_unreachable(web, config_file):
    sign_in(web)
    unreachable = _connection()
    unreachable.read_user_roles.side_effect = requests.exceptions.ConnectionError("refused")

    response, _tb = apply(
        web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN, connection=unreachable
    )

    assert response.status_code == 422
    assert config_file.read_text(encoding="utf-8") == CONFIG


def test_the_login_is_made_against_the_new_server(web):
    sign_in(web)

    _response, tb = apply(web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN)

    assert tb.call_args.args[0] == NEW_URL
    assert tb.call_args.kwargs["loginname"] == "b.admin"
    assert tb.call_args.kwargs["password"] == "secret"


def test_an_authenticated_server_change_is_written_and_moves_the_session(web, config_file):
    sign_in(web)
    old_sid = web.cookies[SESSION_COOKIE]

    response, _tb = apply(web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN)

    assert response.status_code == 200
    body = response.json()
    assert f'tb_server_url = "{NEW_URL}"' in config_file.read_text(encoding="utf-8")
    assert body["session"]["username"] == "b.admin"
    assert body["session"]["tb_server_url"] == NEW_URL
    assert web.cookies[SESSION_COOKIE] != old_sid
    assert web.get("/admin/api/session").json()["username"] == "b.admin"


def test_an_authenticated_server_change_ends_every_old_session(web, server_app):
    sign_in(web)
    with TestClient(server_app, raise_server_exceptions=False) as other:
        sign_in(other, username="c.colleague")
        assert other.get("/admin/api/session").status_code == 200

        apply(web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN)

        assert other.get("/admin/api/session").status_code == 401


def test_an_unrelated_change_ignores_a_login_and_keeps_the_session(web):
    sign_in(web)
    sid = web.cookies[SESSION_COOKIE]

    response, tb = apply(web, {"port": 9999}, server_login=NEW_SERVER_LOGIN)

    assert response.status_code == 200
    assert response.json()["session"] is None
    tb.assert_not_called()
    assert web.cookies[SESSION_COOKIE] == sid


def test_the_new_server_password_never_reaches_the_log(web, capture):
    sign_in(web)

    apply(web, {"tb_server_url": NEW_URL}, server_login=NEW_SERVER_LOGIN)

    assert all("secret" not in record.getMessage() for record in capture.records)

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from testbench_ai_service.config import AppConfig
from testbench_ai_service.models.config import AgentConfig, ProjectAgentConfig, ProjectConfig
from testbench_ai_service.webui.reload import hot_reload, restart_required
from tests.unit.webui.agent_yaml import REVIEWER_CLASS, agent_yaml

TB_URL = "https://localhost:9443/api/"


@pytest.fixture(autouse=True)
def no_url_probe():
    with (
        patch("testbench_ai_service.config.validate_tb_server_url"),
        # restart_required compares field values and never touches template
        # variables, so the agent-data compatibility check is irrelevant here;
        # it is disabled only so the fixtures can pair an arbitrary class_path
        # with a fixed prompt body in order to test that a class_path change
        # is detected.
        patch("testbench_ai_service.config.validate_agent_variable", return_value=True),
    ):
        yield


EXPLAINER_CLASS = "testbench_ai_service.agents.defect_explainer.agent.DefectExplainer"

BODY = """\
name: "Agent"
default_model: "gpt-5.5"
default_variant: "Default"
variants:
  - name: "Default"
    messages:
      - role: "user"
        text: "Hello."
"""


@pytest.fixture
def prompts_dir(tmp_path: Path) -> Path:
    """An empty prompts tree; ``define`` adds agent definitions to it."""
    root = tmp_path / "prompts"
    (root / "de").mkdir(parents=True)
    return root


@pytest.fixture
def define(prompts_dir: Path):
    """Write ``de/<directory>/agent.yaml`` naming *endpoint_path* and *class_path*.

    ``endpoint_path`` and ``class_path`` live in the agent definition (ADR 0004), so a
    test that changes them changes which definition the config points at.
    """

    def _define(directory: str, endpoint_path: str, class_path: str = REVIEWER_CLASS) -> Path:
        target = prompts_dir / "de" / directory / "agent.yaml"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            agent_yaml(BODY, directory, endpoint_path=endpoint_path, class_path=class_path),
            encoding="utf-8",
        )
        return Path(directory) / "agent.yaml"

    return _define


@pytest.fixture
def make_config(prompts_dir: Path):
    """An ``AppConfig`` reading its agent definitions from the test's prompts tree."""

    def _make(**kwargs) -> AppConfig:
        return AppConfig(tb_server_url=TB_URL, prompts_dir=prompts_dir, **kwargs)

    return _make


def agent(agent_file: Path, enabled=True) -> AgentConfig:
    return AgentConfig(enabled=enabled, agent_file=agent_file)


def fork(agent_file: Path) -> dict[str, ProjectConfig]:
    """Project ``P`` with a fork of agent ``reviewer`` at *agent_file*."""
    return {"P": ProjectConfig(agents={"reviewer": ProjectAgentConfig(agent_file=agent_file)})}


def test_an_unchanged_config_needs_no_restart(make_config):
    assert restart_required(make_config(), make_config()) == []


def test_a_hot_swappable_change_needs_no_restart(make_config):
    """language, llm_config and logging are all re-applied in process."""
    old = make_config(language="de")
    new = make_config(language="en")

    assert restart_required(old, new) == []


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("host", "0.0.0.0"),
        ("port", 9999),
        ("trusted_proxies", ["10.0.0.1"]),
    ],
)
def test_a_boot_fixed_field_needs_a_restart(field: str, value, make_config):
    new = make_config(**{field: value})

    assert restart_required(make_config(), new) == [field]


def test_a_tls_change_needs_a_restart(tmp_path: Path, make_config):
    """ssl_cert/ssl_key/ssl_ca_cert are handed to uvicorn at boot."""
    cert = tmp_path / "cert.pem"
    cert.write_text("x", encoding="utf-8")

    new = make_config(ssl_cert=str(cert))

    assert restart_required(make_config(), new) == ["ssl_cert"]


def test_several_boot_fixed_changes_are_all_reported_and_sorted(make_config):
    new = make_config(host="0.0.0.0", port=9999)

    assert restart_required(make_config(), new) == ["host", "port"]


def test_a_changed_agent_endpoint_path_needs_a_restart(make_config, define):
    """init_routers registers the agent routers once, at startup. The endpoint
    comes from the agent definition (ADR 0004), so pointing the agent at a
    definition with another endpoint is such a change."""
    old = make_config(agents={"reviewer": agent(define("reviewer_a", "/a"))})
    new = make_config(agents={"reviewer": agent(define("reviewer_b", "/b"))})

    assert restart_required(old, new) == ["agents.reviewer.endpoint_path"]


def test_a_changed_agent_class_path_needs_a_restart(make_config, define):
    old = make_config(agents={"reviewer": agent(define("reviewer", "/reviews"))})
    new = make_config(
        agents={"reviewer": agent(define("explainer", "/reviews", class_path=EXPLAINER_CLASS))}
    )

    assert restart_required(old, new) == ["agents.reviewer.class_path"]


def test_toggling_an_agent_enabled_flag_does_not_need_a_restart(make_config, define):
    """The router exists either way; 'enabled' is checked per request."""
    file = define("reviewer", "/reviews")
    old = make_config(agents={"reviewer": agent(file, enabled=True)})
    new = make_config(agents={"reviewer": agent(file, enabled=False)})

    assert restart_required(old, new) == []


def test_a_new_agent_needs_a_restart(make_config, define):
    reviewer = define("reviewer", "/reviews")
    old = make_config(agents={"reviewer": agent(reviewer)})
    new = make_config(
        agents={
            "reviewer": agent(reviewer),
            "explainer": agent(
                define("explainer", "/defect-explanations", class_path=EXPLAINER_CLASS)
            ),
        }
    )

    assert restart_required(old, new) == ["agents.explainer.class_path"]


def test_a_removed_agent_needs_a_restart(make_config, define):
    old = make_config(agents={"reviewer": agent(define("reviewer", "/reviews"))})
    new = make_config(agents={})

    assert restart_required(old, new) == ["agents.reviewer"]


def test_changing_an_agent_file_with_the_same_endpoint_and_class_needs_no_restart(
    make_config, define
):
    """The agent definition is resolved per request, not baked into the router."""
    old = make_config(agents={"reviewer": agent(define("reviewer", "/reviews"))})
    new = make_config(agents={"reviewer": agent(define("reviewer_v2", "/reviews"))})

    assert restart_required(old, new) == []


# --- a project's fork with an endpoint of its own (ADR 0004) --------------


def test_a_fork_endpoint_of_its_own_appearing_needs_a_restart(make_config, define):
    """A fork whose endpoint differs gets an extra route, registered at startup."""
    agents = {"reviewer": agent(define("reviewer", "/reviews"))}
    old = make_config(agents=agents)
    new = make_config(agents=agents, projects=fork(define("reviewer__p", "/p-reviews")))

    assert restart_required(old, new) == ["projects.P.agents.reviewer.endpoint_path"]


def test_a_changed_fork_endpoint_needs_a_restart(make_config, define):
    agents = {"reviewer": agent(define("reviewer", "/reviews"))}
    old = make_config(agents=agents, projects=fork(define("reviewer__p", "/p-reviews")))
    new = make_config(agents=agents, projects=fork(define("reviewer__p2", "/p2-reviews")))

    assert restart_required(old, new) == ["projects.P.agents.reviewer.endpoint_path"]


def test_a_fork_endpoint_disappearing_needs_a_restart(make_config, define):
    agents = {"reviewer": agent(define("reviewer", "/reviews"))}
    old = make_config(agents=agents, projects=fork(define("reviewer__p", "/p-reviews")))
    new = make_config(agents=agents)

    assert restart_required(old, new) == ["projects.P.agents.reviewer.endpoint_path"]


def test_a_fork_on_its_agents_endpoint_needs_no_restart(make_config, define):
    """A fork that keeps the agent's endpoint gets no route of its own."""
    agents = {"reviewer": agent(define("reviewer", "/reviews"))}
    old = make_config(agents=agents)
    new = make_config(agents=agents, projects=fork(define("reviewer__p", "/reviews")))

    assert restart_required(old, new) == []


def test_a_fork_changing_only_its_class_needs_no_restart(make_config, define):
    """A fork's class is loaded per request."""
    agents = {"reviewer": agent(define("reviewer", "/reviews"))}
    old = make_config(agents=agents, projects=fork(define("reviewer__p", "/reviews")))
    new = make_config(
        agents=agents,
        projects=fork(define("reviewer__p2", "/reviews", class_path=EXPLAINER_CLASS)),
    )

    assert restart_required(old, new) == []


def test_admin_ui_enabled_change_needs_a_restart(make_config):
    """init_webui() is called once from create_app(); toggling the console requires restart."""
    old = make_config()
    new = make_config(admin_ui={"enabled": False})

    assert restart_required(old, new) == ["admin_ui.enabled"]


def test_admin_ui_require_loopback_change_does_not_need_a_restart(make_config):
    """require_loopback is read per request through get_app_config and is hot-swappable."""
    old = make_config()
    new = make_config(admin_ui={"require_loopback": True})

    assert restart_required(old, new) == []


def test_port_and_admin_ui_enabled_changes_are_sorted(make_config):
    """Multiple restart-required changes are returned sorted."""
    new = make_config(port=9999, admin_ui={"enabled": False})

    assert restart_required(make_config(), new) == ["admin_ui.enabled", "port"]


def fake_app(config: AppConfig):
    """A stand-in for the FastAPI app: reload only touches app.state."""
    app = MagicMock()
    app.state.config = config
    app.state.llm_factory = MagicMock()
    app.state.llm_factory.close_clients = AsyncMock()
    app.state.llm_factory.init_clients = MagicMock()
    return app


class TestHotReload:
    """hot_reload's disk- and network-touching collaborators are replaced for
    every test here.

    A real ``setup_logging()`` would append to the repository's own log file
    and, via ``disable_existing_loggers``, can silently disable pytest's own
    logging for the rest of the session -- see the task-10 correction. A real
    ``LLMFactory()`` would try to resolve a provider credential from the
    environment; patching it is also what gives the assertions below
    (``init_clients.assert_called_once()``, ``call_args``) a Mock to inspect,
    since ``hot_reload`` always constructs a *new* factory rather than reusing
    ``app.state.llm_factory``.
    """

    @pytest.fixture(autouse=True)
    def _patched_collaborators(self, monkeypatch):
        monkeypatch.setattr("testbench_ai_service.webui.reload.setup_logging", MagicMock())
        monkeypatch.setattr("testbench_ai_service.webui.reload.load_translations", MagicMock())

        new_factory = MagicMock()
        new_factory.init_clients = MagicMock()
        new_factory.close_clients = AsyncMock()
        monkeypatch.setattr(
            "testbench_ai_service.webui.reload.LLMFactory", MagicMock(return_value=new_factory)
        )

    async def test_hot_reload_swaps_the_config_on_app_state(self, make_config):
        app = fake_app(make_config(language="de"))
        new = make_config(language="en")

        await hot_reload(app, new)

        assert app.state.config is new

    async def test_hot_reload_closes_the_old_llm_clients_before_building_new_ones(
        self, make_config
    ):
        app = fake_app(make_config())
        old_factory = app.state.llm_factory

        await hot_reload(app, make_config())

        old_factory.close_clients.assert_awaited_once()
        assert app.state.llm_factory is not old_factory
        app.state.llm_factory.init_clients.assert_called_once()

    async def test_hot_reload_initialises_the_new_clients_from_the_new_llm_config(
        self, make_config
    ):
        app = fake_app(make_config())
        new = make_config()
        new.llm_config.model = "gpt-4.1"

        await hot_reload(app, new)

        (configs,), _ = app.state.llm_factory.init_clients.call_args
        assert configs == [new.llm_config]

    async def test_hot_reload_reapplies_logging_and_translations(self, monkeypatch, make_config):
        calls: list[str] = []
        monkeypatch.setattr(
            "testbench_ai_service.webui.reload.setup_logging",
            lambda _config: calls.append("logging"),
        )
        monkeypatch.setattr(
            "testbench_ai_service.webui.reload.load_translations",
            lambda: calls.append("translations"),
        )
        app = fake_app(make_config())

        await hot_reload(app, make_config())

        assert calls == ["logging", "translations"]

    async def test_a_failure_closing_the_old_clients_does_not_abort_the_reload(self, make_config):
        """The file is already written; refusing to swap would leave disk and
        memory disagreeing with nothing to fix it. The degraded close is still
        reported through the return value."""
        app = fake_app(make_config())
        app.state.llm_factory.close_clients = AsyncMock(side_effect=RuntimeError("already closed"))
        new = make_config(language="en")

        result = await hot_reload(app, new)

        assert result is False
        assert app.state.config is new
        app.state.llm_factory.init_clients.assert_called_once()

    async def test_a_cancelled_error_closing_the_old_clients_does_not_propagate(self, make_config):
        """FIX 4 regression: asyncio.CancelledError is a BaseException (raised
        when the client disconnects mid-close), not an Exception. By the time
        close_clients() runs, app.state.config has already been swapped to the
        new config -- letting CancelledError escape here would leave that new
        config paired with the old, partly-closed factory, exactly the split
        state hot_reload's docstring says it prevents. The new factory must
        still be installed.
        """
        app = fake_app(make_config())
        app.state.llm_factory.close_clients = AsyncMock(side_effect=asyncio.CancelledError())
        new = make_config(language="en")

        result = await hot_reload(app, new)

        assert result is False
        assert app.state.config is new
        app.state.llm_factory.init_clients.assert_called_once()

    async def test_a_fully_successful_reload_returns_true(self, make_config):
        app = fake_app(make_config())

        result = await hot_reload(app, make_config())

        assert result is True

    async def test_a_failure_pre_warming_the_new_clients_does_not_corrupt_state(
        self, monkeypatch, make_config
    ):
        """Regression guard: switching the LLM provider without a matching
        credential in the environment must not leave the process holding the
        new config together with the old, already-closed factory. The new
        (only partially warmed) factory is still installed -- its clients are
        created lazily on demand, so the missing credential surfaces on the
        next agent request instead of corrupting the reload."""
        broken_factory = MagicMock()
        broken_factory.init_clients = MagicMock(side_effect=ValueError("no API key"))
        monkeypatch.setattr(
            "testbench_ai_service.webui.reload.LLMFactory",
            MagicMock(return_value=broken_factory),
        )
        app = fake_app(make_config())
        old_factory = app.state.llm_factory
        new = make_config(language="en")

        result = await hot_reload(app, new)

        assert result is False
        assert app.state.config is new
        assert app.state.llm_factory is broken_factory
        assert app.state.llm_factory is not old_factory


def test_restart_required_for_new_agent(make_config, define):
    reviewer = agent(define("reviewer", "/reviews"))
    old = make_config(agents={"reviewer": reviewer})
    new = make_config(agents={"reviewer": reviewer, "acme": agent(define("acme", "/acme"))})

    assert "agents.acme.class_path" in restart_required(old, new)

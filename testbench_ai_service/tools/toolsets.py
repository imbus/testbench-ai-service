"""The toolsets of a prompt step: allowed TestBench tools and MCP servers (ADR 0006)."""

import json
import os
from dataclasses import dataclass
from typing import Any

import pydantic_core
from pydantic_ai import RunContext
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.toolsets import AbstractToolset, WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool

from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.log import _scrub_credentials
from testbench_ai_service.models.config import McpServerConfig
from testbench_ai_service.tools.names import TESTBENCH_TOOLS
from testbench_ai_service.tools.run import ToolDeps, ToolRun
from testbench_ai_service.tools.testbench import TESTBENCH_TOOLSET
from testbench_ai_service.utils.naming import normalize_project_name


def cut(result: Any, max_chars: int) -> Any:
    """*result*, or its text cut to *max_chars* with a note saying how long it was."""
    text = result if isinstance(result, str) else pydantic_core.to_json(result).decode()
    if len(text) <= max_chars:
        return result
    return (
        f"{text[:max_chars]}\n[Cut: the result has {len(text)} characters; "
        f"the first {max_chars} are shown.]"
    )


@dataclass
class LoggedToolset(WrapperToolset[ToolDeps]):
    """Cuts every tool result to the run's limit and writes each call to the job log.

    The job log shows the tool's name, its arguments and the result as the model got
    it, so an admin can follow what a loop did (ADR 0006).
    """

    max_chars: int = 20_000

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, Any],
        ctx: RunContext[ToolDeps],
        tool: ToolsetTool[ToolDeps],
    ) -> Any:
        job = current_job()
        call = _scrub_credentials(f"Tool {name}({json.dumps(tool_args, ensure_ascii=False)})")
        try:
            result = await super().call_tool(name, tool_args, ctx, tool)
        except Exception as error:
            job.log("warning", _scrub_credentials(f"{call} failed: {error}"))
            raise
        result = cut(result, self.max_chars)
        text = result if isinstance(result, str) else pydantic_core.to_json(result).decode()
        job.log("info", f"{call}: {len(text)} characters", details=[_scrub_credentials(text)])
        return result


def mcp_token(server: str, project_name: str) -> str | None:
    """The bearer token for *server*: the project's variable first, then the global one."""
    stem = f"MCP_{server.upper()}_TOKEN"
    return os.getenv(f"{normalize_project_name(project_name)}_{stem}") or os.getenv(stem)


def mcp_toolset(server: str, config: McpServerConfig, project_name: str) -> AbstractToolset[Any]:
    """The tools of the MCP server *server* in ``allowed_tools``, named ``<server>_<tool>``.

    The URL is an http(s) URL (checked when the config is read), so the client connects
    over HTTP and never starts a process. An error the server reports is shown to the
    model; an unreachable server ends the step.
    """
    headers = dict(config.headers)
    token = mcp_token(server, project_name)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    allowed = frozenset(config.allowed_tools)

    def is_allowed(_ctx: RunContext[Any], tool_def: ToolDefinition) -> bool:
        return tool_def.name in allowed

    toolset = MCPToolset(
        config.url,
        id=server,
        headers=headers or None,
        read_timeout=config.timeout,
        tool_error_behavior="failed",
    )
    return toolset.filtered(is_allowed).prefixed(server)


def build_toolsets(names: tuple[str, ...], run: ToolRun) -> list[AbstractToolset[Any]]:
    """The toolsets for the allowed tool *names* of a prompt step, each one logged and cut."""
    settings = run.settings
    testbench = frozenset(names) & TESTBENCH_TOOLS

    def is_testbench_tool(_ctx: RunContext[ToolDeps], tool_def: ToolDefinition) -> bool:
        return tool_def.name in testbench

    toolsets: list[AbstractToolset[Any]] = []
    if testbench:
        toolsets.append(TESTBENCH_TOOLSET.filtered(is_testbench_tool))
    for name in names:
        server = settings.mcp_servers.get(name)
        if server is not None:
            toolsets.append(mcp_toolset(name, server, run.context.project_name))
    return [
        LoggedToolset(toolset, max_chars=settings.max_tool_result_chars) for toolset in toolsets
    ]

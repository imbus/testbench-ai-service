"""The names a prompt step can give under ``tools``, for the console's step editor."""

from testbench_ai_service.config import AppConfig
from testbench_ai_service.tools.names import TESTBENCH_TOOL_PERMISSIONS
from testbench_ai_service.webui.models import CatalogueTool, ToolCatalogueResponse


def build_tool_catalogue(config: AppConfig) -> ToolCatalogueResponse:
    """The TestBench tools, then every configured MCP server, global or of a project.

    Only names and allowed tools: a server's URL and headers stay in ``config.toml``.
    """
    tools = [
        CatalogueTool(name=name, kind="testbench", permission=permission)
        for name, permission in TESTBENCH_TOOL_PERMISSIONS.items()
    ]
    project_servers: dict[str, list[str]] = {}
    for project_name, project in config.projects.items():
        for name in project.mcp_servers or {}:
            if name not in config.mcp_servers:
                project_servers.setdefault(name, []).append(project_name)
    for name in sorted({*config.mcp_servers, *project_servers}):
        server = config.mcp_servers.get(name)
        tools.append(
            CatalogueTool(
                name=name,
                kind="mcp",
                allowed_tools=[f"{name}_{tool}" for tool in server.allowed_tools] if server else [],
                projects=project_servers.get(name),
            )
        )
    return ToolCatalogueResponse(tools=tools)

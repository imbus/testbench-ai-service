"""The names of the TestBench tools, kept apart so the config can check them cheaply.

The tools themselves are in :mod:`testbench_ai_service.tools.testbench`; a test keeps
both in step.
"""

import re

#: Every TestBench tool a prompt step can name (ADR 0006), with the TestBench permission
#: its read needs; the user who starts the agent lacking it gets the tool's refusal.
TESTBENCH_TOOL_PERMISSIONS: dict[str, str] = {
    "read_test_case_set": "ReadTestCaseSetDetails",
    "list_sibling_test_case_sets": "ReadTestThemeTree",
    "read_test_theme": "ReadTestThemeDetails",
    "read_requirement": "ReadTovRequirements",
    "read_execution_results": "ReadTestCaseSetDetails",
    "list_theme_test_case_sets": "ReadTestThemeTree",
}

TESTBENCH_TOOLS: frozenset[str] = frozenset(TESTBENCH_TOOL_PERMISSIONS)

#: What an MCP server's name must look like: it becomes part of tool and variable names.
MCP_SERVER_NAME = re.compile(r"[a-z][a-z0-9_]*")

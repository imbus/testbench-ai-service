"""The names of the TestBench tools, kept apart so the config can check them cheaply.

The tools themselves are in :mod:`testbench_ai_service.tools.testbench`; a test keeps
both in step.
"""

import re

#: Every TestBench tool an agent can be allowed (ADR 0006).
TESTBENCH_TOOLS: frozenset[str] = frozenset(
    {
        "read_test_case_set",
        "list_sibling_test_case_sets",
        "read_test_theme",
        "read_requirement",
    }
)

#: What an MCP server's name must look like: it becomes part of tool and variable names.
MCP_SERVER_NAME = re.compile(r"[a-z][a-z0-9_]*")

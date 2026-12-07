"""Fixture helpers for agent definitions (``agent.yaml``) written by the console tests.

An agent definition must name its ``endpoint_path`` and ``class_path`` (ADR 0004), and
``AppConfig`` refuses two agents on one endpoint and imports each agent's class. A test
that writes one YAML body for several agents therefore needs each copy to carry that
agent's own endpoint and class; :func:`agent_yaml` adds them.
"""

#: The endpoint and class of every built-in agent, as its packaged agent definition names them.
BUILTINS: dict[str, tuple[str, str]] = {
    "test_case_set_reviewer": (
        "/test-case-set-reviews",
        "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer",
    ),
    "test_case_set_describer": (
        "/test-case-set-descriptions",
        "testbench_ai_service.agents.test_case_set_describer.agent.TestCaseSetDescriber",
    ),
    "defect_explainer": (
        "/defect-explanations",
        "testbench_ai_service.agents.defect_explainer.agent.DefectExplainer",
    ),
}

REVIEWER_ENDPOINT, REVIEWER_CLASS = BUILTINS["test_case_set_reviewer"]


def agent_yaml(
    body: str,
    agent: str = "test_case_set_reviewer",
    *,
    endpoint_path: str | None = None,
    class_path: str | None = None,
) -> str:
    """*body* with ``endpoint_path`` and ``class_path`` prepended.

    Defaults to the built-in *agent*'s own values, so a tree of built-in directories
    passes ``AppConfig`` validation. An unknown *agent* gets ``/<agent>`` and the
    reviewer's class.
    """
    default_endpoint, default_class = BUILTINS.get(agent, (f"/{agent}", REVIEWER_CLASS))
    return (
        f'endpoint_path: "{endpoint_path or default_endpoint}"\n'
        f'class_path: "{class_path or default_class}"\n' + body
    )

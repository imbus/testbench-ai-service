from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import get_type_hints

import yaml
from jinja2 import (
    Environment,
    nodes,
)

from testbench_ai_service.log import logger
from testbench_ai_service.models.prompt import (
    Message,
    MessageTemplate,
    PromptDefinition,
    PromptVariant,
)


def load_prompt_file(prompt_path: str) -> dict:
    """Loads a prompt YAML file from the given path."""
    prompt_file = Path(prompt_path)
    if not prompt_file.is_file():
        logger.error(f"Prompt file not found: {prompt_path}")
        raise FileNotFoundError(f"Prompt file not found: {prompt_path}")

    with prompt_file.open("r", encoding="utf-8") as f:
        try:
            prompt_data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            logger.error(f"Error parsing YAML file {prompt_path}: {e}")
            raise

    if not isinstance(prompt_data, dict):
        raise ValueError(f"Expected mapping at root of {prompt_path}, got {type(prompt_data)}")

    return prompt_data


def get_prompt_definition(prompt_path) -> PromptDefinition:
    """Retrieves the prompt definition from the prompt file."""
    prompt_data = load_prompt_file(prompt_path)
    return PromptDefinition.model_validate(prompt_data)


def get_prompt_variant(
    prompt_definition: PromptDefinition, variant_name: str | None
) -> PromptVariant:
    """Retrieves a specific prompt variant by name from the prompt definition."""
    target_variant = variant_name or prompt_definition.default_variant
    if not target_variant:
        logger.error(
            f"No variant specified and no default_variant found for prompt '{prompt_definition.name}'."
        )
        raise ValueError(
            f"No variant specified and no default_variant found for prompt '{prompt_definition.name}'."
        )

    for variant in prompt_definition.variants:
        if variant.name == target_variant:
            return variant

    logger.error(f"Variant '{target_variant}' not found in prompt '{prompt_definition.name}'.")
    raise ValueError(f"Variant '{target_variant}' not found in prompt '{prompt_definition.name}'.")


def pretty_messages(messages: list[Message]) -> str:
    pretty = []
    for msg in messages:
        pretty.append(f"\nRole: {msg.role}\nContent:\n{msg.content}\n")
    separator = "-" * 100
    return separator.join(pretty)


def _build_ast_path(node: nodes.Node) -> str | None:
    """Recursively builds dot-separated variable paths from Jinja AST nodes."""
    if isinstance(node, nodes.Name):
        if getattr(node, "ctx", None) == "load" and getattr(node, "name", None) == "agent":
            return node.name
    elif isinstance(node, nodes.Getattr):
        base_path = _build_ast_path(node.node)
        if base_path:
            return f"{base_path}.{node.attr}"
    return None


def template_variables(prompt_file: Path, step: int | None = None) -> set[str]:
    """The ``agent.*`` paths the templates of *prompt_file* reference.

    Without *step* the variants' ``messages`` are read; with one, the templates of
    the step at that zero-based position, of every variant that has it.
    """
    prompt_definition = get_prompt_definition(prompt_file)
    base_path = Path(prompt_file).parent
    extracted_paths: set[str] = set()
    for variant in prompt_definition.variants:
        if step is not None and step >= len(variant.steps):
            continue
        extracted_paths |= _agent_paths(variant.templates_for(step), base_path)
    return extracted_paths


def _agent_paths(templates: Sequence[MessageTemplate], base_path: Path) -> set[str]:
    """The ``agent.*`` paths *templates* reference; a template that fails to parse adds none."""
    paths: set[str] = set()
    env = Environment()
    for msg_template in templates:
        try:
            ast = env.parse(msg_template.get_content(base_path))
            for node in ast.find_all(nodes.Getattr):
                path = _build_ast_path(node)
                if path:
                    paths.add(path)
        except Exception as e:
            logger.warning("Failed to parse template variables: %s", e)
    return paths


def validate_template_placeholders(
    template_variables: set[str] | None,
    variant_variables: set[str] | None,
    required_variables: set[str] | None,
) -> tuple[bool, list[str]]:
    logger.debug("Starting template placeholder validation.")

    safe_template_vars = template_variables or set()
    variant_vars = variant_variables or set()
    required_vars = required_variables or set()
    template_vars = {var for var in safe_template_vars if var.startswith("vars.")} or set()
    errors: list[str] = []

    if not template_vars and not required_vars:
        logger.info("No template or required variables provided. Validation passed.")
        return True, errors

    allowed_variables: set[str] = {f"vars.{var}" for var in variant_vars}
    required_vars_set: set[str] = {f"vars.{var}" for var in required_vars}

    if not template_vars.issubset(allowed_variables):
        unallowed_used = template_vars - allowed_variables
        logger.warning(f"Validation failed: Template uses unauthorized variables: {unallowed_used}")
        errors.append(f"Unauthorized variables used: {list(unallowed_used)}")

    if not required_vars_set.issubset(template_vars):
        missing_required = required_vars_set - template_vars
        logger.warning(
            f"Validation failed: Template is missing required variables: {missing_required}"
        )
        errors.append(f"Missing required variables: {list(missing_required)}")

    if errors:
        logger.info("Template placeholder validation failed.")
        return False, errors

    logger.info("Template placeholder validation passed successfully.")
    return True, errors


def validate_agent_variable(
    template_variables: set[str] | None,
    agent_variables: list[str] | None,
) -> bool:
    if not template_variables:
        return True

    allowed_variables: set[str] = set()

    if agent_variables:
        allowed_variables.update(f"agent.{var}" for var in agent_variables)
    return template_variables.issubset(allowed_variables)


def step_agent_variable_errors(prompt_file: Path, step_data_classes: Sequence[type]) -> list[str]:
    """Check the steps of the prompt against the data classes the agent renders them with.

    Steps are matched by position: the first step of a variant is rendered with
    the first data class, and so on. Every variant must have exactly as many
    steps as the agent runs, because the agent renders whichever variant the
    trigger selects.

    Args:
        prompt_file: The prompt YAML.
        step_data_classes: The ``AgentData`` TypedDict of each step, in step order.

    Returns:
        One readable error per problem; empty if the prompt fits the agent.
    """
    return _step_errors(
        prompt_file,
        [partial(_type_hint_names, data_class) for data_class in step_data_classes],
    )


def step_field_errors(prompt_file: Path, step_fields: Sequence[Sequence[str]]) -> list[str]:
    """Like :func:`step_agent_variable_errors`, with each step's field names given directly.

    Used for agents described by an inspection report instead of their imported class.
    """
    return _step_errors(prompt_file, [partial(list, fields) for fields in step_fields])


def _type_hint_names(cls: type) -> list[str]:
    return list(get_type_hints(cls))


def _step_errors(prompt_file: Path, steps: Sequence[Callable[[], list[str]]]) -> list[str]:
    if not steps:
        return []
    definition = get_prompt_definition(prompt_file)
    errors = [
        f"Variant '{variant.name}' has {len(variant.steps)} step(s), the agent runs {len(steps)}"
        for variant in definition.variants
        if len(variant.steps) != len(steps)
    ]
    if errors:
        return errors
    base_path = Path(prompt_file).parent
    for position, declared_fields in enumerate(steps):
        allowed = {f"agent.{name}" for name in declared_fields()}
        for variant in definition.variants:
            step = variant.steps[position]
            undeclared = sorted(_agent_paths(step.messages, base_path) - allowed)
            if undeclared:
                errors.append(
                    f"Step {position + 1} ('{step.name}') of variant '{variant.name}' "
                    f"uses undeclared agent variables: {undeclared}"
                )
    return errors

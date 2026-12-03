from collections.abc import Sequence
from pathlib import Path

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


def template_variables(prompt_file: Path) -> set[str]:
    """The ``agent.*`` paths the templates of *prompt_file* reference.

    Every template of every variant counts, the steps of a step chain included:
    each step is rendered with the same agent data.
    """
    prompt_definition = get_prompt_definition(prompt_file)
    base_path = Path(prompt_file).parent
    extracted_paths: set[str] = set()
    for variant in prompt_definition.variants:
        for step in variant.chain():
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


def step_references(content: str) -> set[str]:
    """The step names *content* reads as ``steps.<name>`` or ``steps["<name>"]``.

    A template that does not parse reads none: the lint reports that, not this.
    """
    try:
        ast = Environment().parse(content)
    except Exception:
        return set()
    names: set[str] = set()
    for node in ast.find_all((nodes.Getattr, nodes.Getitem)):
        if not (isinstance(node.node, nodes.Name) and node.node.name == "steps"):
            continue
        if isinstance(node, nodes.Getattr):
            names.add(node.attr)
        elif isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
            names.add(node.arg.value)
    return names


def step_reference_errors(
    variant: str, chain: Sequence[tuple[str | None, Sequence[str]]]
) -> list[str]:
    """Check that every step of a chain reads only the outputs of the steps before it.

    A step's output exists only once it has run, so a template reading its own
    step, a later one or a name the variant does not have would fail every run.
    That makes it a configuration error, reported here, not a runtime one.

    Args:
        variant: The variant's name, for the messages.
        chain: Each step's name (``None`` for a single prompt) and the contents
            of its message templates, in run order.

    Returns:
        One readable error per bad reference; empty if the chain is sound.
    """
    names = [name for name, _ in chain if name is not None]
    errors: list[str] = []
    for position, (name, contents) in enumerate(chain):
        earlier = names[:position]
        where = f"Variant '{variant}'" + (f", step '{name}'" if name is not None else "")
        read = set().union(*(step_references(content) for content in contents))
        for ref in sorted(read - set(earlier)):
            if ref == name:
                reason = "its own output, which does not exist before the step has run"
            elif ref in names:
                reason = "the output of a later step, which has not run yet"
            else:
                reason = "the output of a step the variant does not have"
            errors.append(f"{where} reads steps.{ref}: {reason}")
    return errors


def chain_reference_errors(prompt_file: Path) -> list[str]:
    """:func:`step_reference_errors` for every variant of *prompt_file*.

    A template file that cannot be read is skipped: rendering reports that.
    """
    definition = get_prompt_definition(prompt_file)
    base_path = Path(prompt_file).parent
    errors: list[str] = []
    for variant in definition.variants:
        chain: list[tuple[str | None, list[str]]] = []
        for step in variant.chain():
            contents: list[str] = []
            for template in variant.templates_for(step):
                try:
                    contents.append(template.get_content(base_path))
                except OSError:
                    continue
            chain.append((step, contents))
        errors += step_reference_errors(variant.name, chain)
    return errors

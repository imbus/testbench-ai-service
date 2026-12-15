from pathlib import Path
from typing import Any

from jinja2 import TemplateSyntaxError, UndefinedError
from jinja2.sandbox import SandboxedEnvironment

from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import AgentData
from testbench_ai_service.models.config import PromptConfig
from testbench_ai_service.models.prompt import Message, MessageTemplate, Prompt
from testbench_ai_service.utils.prompt_utils import get_prompt_definition, get_prompt_variant


def build_messages(
    templates: list[MessageTemplate],
    agent_data: AgentData,
    prompt_vars: dict[str, Any],
    base_path: Path,
    step_outputs: dict[str, str] | None = None,
) -> list[Message]:
    """Renders message templates into a list of ``Message`` objects.

    Each template is rendered with Jinja2 using three namespaces:
    ``{{ agent.<key> }}`` for agent-generated data, ``{{ vars.<key> }}``
    for user-provided values and ``{{ steps.<name> }}`` for the outputs of the
    steps of the chain that ran before. Each template produces exactly one
    ``Message``.

    Args:
        templates: Ordered list of ``MessageTemplate`` objects to render.
        agent_data: Agent-generated variable values (``agent.*`` namespace).
        prompt_vars: User-provided variable values (``vars.*`` namespace).
        base_path: Directory used to resolve relative ``file`` paths in templates.
        step_outputs: The outputs of the earlier steps by step name (``steps.*``).

    Returns:
        List of ``Message`` objects ready to be sent to an LLM.
    """
    env = SandboxedEnvironment(trim_blocks=True, lstrip_blocks=True)
    messages: list[Message] = []

    for msg_template in templates:
        try:
            content = msg_template.get_content(base_path)
            text = (
                env.from_string(content)
                .render(agent=agent_data, vars=prompt_vars, steps=step_outputs or {})
                .strip()
            )
        except UndefinedError as e:
            text = (msg_template.text or "").strip()
            logger.error(f"Missing variable in message template: {e}")
        except TemplateSyntaxError as e:
            text = (msg_template.text or "").strip()
            logger.error(f"Invalid Jinja2 syntax in message template: {e}")
        except FileNotFoundError as e:
            text = (msg_template.text or "").strip()
            logger.error(f"Template file not found: {e}")
        except Exception as e:
            text = (msg_template.text or "").strip()
            logger.warning(f"Unexpected error rendering message template: {e}")

        messages.append(Message(role=msg_template.role, content=text))

    return messages


def build_prompt(
    prompt_config: PromptConfig,
    agent_data: AgentData | None = None,
    step: str | None = None,
    step_outputs: dict[str, str] | None = None,
) -> Prompt:
    """
    Builds and returns a Prompt object by loading, rendering, and preparing prompt data.

    Template variables are split into three Jinja2 namespaces:
    - ``{{ agent.<key> }}``: agent-generated values from ``agent_data``
    - ``{{ vars.<key> }}``: user-provided values from ``prompt_config.vars``
    - ``{{ steps.<name> }}``: the outputs of the chain's earlier steps

    Missing ``vars`` keys are filled from ``PromptVariableDefinition.default_value``
    declared in the variant before rendering.

    Args:
        prompt_config: Configuration containing file path, name, variant, and user vars.
        agent_data: Agent-generated variable values (``agent.*`` namespace).
        step: The name of the variant's step to render; ``None`` renders the
            variant's ``messages``.
        step_outputs: The outputs of the steps that ran before *step*, by name.

    Returns:
        Prompt: A fully initialized Prompt object ready for use with an LLM, with
        the model the step names, else the variant's, else the prompt's default.

    Raises:
        FileNotFoundError: If the prompt file or a referenced template file doesn't exist.
        ValueError: If prompt name or variant is not found, or the variant has no such step.
    """
    prompt_definition = get_prompt_definition(prompt_config.file)
    prompt_variant = get_prompt_variant(prompt_definition, prompt_config.variant)
    base_path = Path(prompt_config.file).parent
    # The agent definition holds the variables' defaults (ADR 0004); a value the
    # request sends wins, even an empty one the user cleared in the plugin's form.
    prompt_vars = {
        name: declaration.default_value
        for name, declaration in prompt_variant.vars.items()
        if declaration.default_value is not None
    } | (prompt_config.vars or {})

    messages = build_messages(
        templates=prompt_variant.templates_for(step),
        agent_data=agent_data or {},
        prompt_vars=prompt_vars,
        base_path=base_path,
        step_outputs=step_outputs,
    )
    model = prompt_variant.model_for(step) or prompt_definition.default_model
    return Prompt(model_name=model, messages=messages)


def get_prompt_model(prompt_config: PromptConfig) -> str:
    """The model of the variant's last step: the one that gives the agent's answer."""
    prompt_definition = get_prompt_definition(prompt_config.file)
    prompt_variant = get_prompt_variant(prompt_definition, prompt_config.variant)
    last = prompt_variant.chain()[-1]
    return prompt_variant.model_for(last) or prompt_definition.default_model

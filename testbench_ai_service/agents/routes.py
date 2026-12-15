import time
from typing import get_type_hints
from uuid import uuid4

import requests
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.base import Agent
from testbench_ai_service.auth import AuthInfo, AuthType, validate_auth_token
from testbench_ai_service.config import AppConfig, project_endpoints
from testbench_ai_service.dependencies import (
    get_app_config,
    get_llm_factory,
    get_tb_connection,
)
from testbench_ai_service.exceptions import (
    TRANSPORT_ERRORS,
    HTTPError,
    handle_requests_http_error,
    handle_requests_transport_error,
)
from testbench_ai_service.jobs.claims import RootClaim, RootClaims, get_root_claims
from testbench_ai_service.jobs.handle import PrecheckRecorder, job_scope
from testbench_ai_service.jobs.store import JobStore, get_job_store
from testbench_ai_service.llm.factory import LLMFactory
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import (
    AgentArgs,
    ExecutionContext,
    PrecheckResult,
    TriggerAgentRequest,
    TriggerAgentResponse,
)
from testbench_ai_service.models.config import AgentConfig
from testbench_ai_service.models.prompt import PromptDefinition
from testbench_ai_service.tasks import run_agent
from testbench_ai_service.usage import UsageStore, get_usage_store
from testbench_ai_service.utils.agent import build_execution_context, has_required_permissions
from testbench_ai_service.utils.config import agent_enabled, get_agent_config, get_prompt_config
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.import_utils import load_class_from_path
from testbench_ai_service.utils.prompt_utils import (
    chain_reference_errors,
    get_prompt_definition,
    get_prompt_variant,
    template_variables,
    validate_agent_variable,
    validate_template_placeholders,
)
from testbench_ai_service.utils.testbench import get_project_roles
from testbench_ai_service.webui.inflight import TaskRegistry, get_task_registry

TRIGGER_AGENT_ROUTE_KWARGS: dict = {
    "response_model": TriggerAgentResponse,
    "status_code": status.HTTP_202_ACCEPTED,
    "responses": {
        403: {
            "model": HTTPError,
            "description": "Forbidden",
        },
        404: {
            "model": HTTPError,
            "description": (
                "Not Found\n\n"
                "The action to trigger agent is not possible due to one of the following reasons:\n"
                "- Project with `project_name` not found.\n"
                "- Feature is disabled for project with `project_name`."
            ),
        },
        409: {
            "model": HTTPError,
            "description": (
                "Conflict: The precheck failed, or the agent is still running on the "
                "same element and runs only once at a time there."
            ),
        },
    },
}


def load_agent(config: AgentConfig) -> Agent:
    """Instantiate an agent from the provided configuration.

    Args:
        config: The configuration for the agent.

    Returns:
        An instance of the agent.

    Raises:
        HTTPException: 500 if the agent class cannot be imported.
    """
    try:
        agent_class = load_class_from_path(config.class_path)
        agent: Agent = agent_class()
        # Set after construction instead of passed in, so custom agents with an
        # own no-argument __init__ keep loading. Agents that declare no args and
        # get none keep whatever ``args`` attribute they set themselves.
        args_class = getattr(agent_class, "ARGS_CLASS", AgentArgs)
        if config.args or args_class is not AgentArgs:
            agent.args = args_class.model_validate(config.args)
        logger.debug(
            "Successfully loaded agent '%s' from class path '%s'",
            agent_class.__name__,
            config.class_path,
        )
        return agent
    except ImportError as e:
        logger.error(f"Failed to import agent class from '{config.class_path}': {e}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR) from e


async def trigger_agent_execution(
    agent_key: str,
    trigger_request: TriggerAgentRequest,
    background_tasks: BackgroundTasks,
    conn: TBConnection,
    llm_factory: LLMFactory,
    app_config: AppConfig,
    auth_info: AuthInfo,
    registry: TaskRegistry,
    usage_store: UsageStore,
    job_store: JobStore,
    root_claims: RootClaims,
    only_project: str | None = None,
) -> TriggerAgentResponse:
    """Execute the trigger flow shared by all agent endpoints.

    Resolves the execution context, verifies the agent is enabled for the project,
    checks that the caller holds at least one required role, runs the agent-specific
    precheck, and finally enqueues the agent as a background task.

    Args:
        agent_key:        The agent key (e.g. ``"test_case_set_reviewer"``).
        trigger_request:  The incoming trigger request body.
        background_tasks: FastAPI ``BackgroundTasks`` used to schedule ``run_agent``.
        conn:             Active TestBench connection.
        llm_factory:      Factory for obtaining the LLM client.
        app_config:       The application configuration.
        auth_info:        Validated authentication context for this request.
        registry:         The console's in-flight task registry.
        usage_store:      Where the run's token usage is counted.
        job_store:        Where the run is recorded as a job.
        root_claims:      The roots an agent with ``ONE_RUN_PER_ROOT`` is running on.
        only_project:     For a fork's own endpoint, the one project it serves.

    Returns:
        ``TriggerAgentResponse`` with ``status="accepted"``, any precheck warnings and
        the ID of the job that tracks the run.

    Raises:
        HTTPException 404: If the agent is disabled for the resolved project.
        HTTPException 409: If the agent-specific precheck fails, or the agent runs
            once per root and a run on this root has not ended yet.
    """
    logger.debug(
        "trigger_agent_execution called for agent '%s', authenticated via %s",
        agent_key,
        auth_info.auth_type.value,
    )

    context = build_execution_context(agent_key, trigger_request, conn, app_config, auth_info)

    if only_project is not None and context.project_name != only_project:
        logger.debug(
            "Endpoint of the fork of agent '%s' in project '%s' called for project '%s', "
            "returning 404 Not Found",
            agent_key,
            only_project,
            context.project_name,
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    if not agent_enabled(agent_key, app_config, context.project_name):
        logger.debug(
            "Agent '%s' disabled for project '%s', returning 404 Not Found",
            agent_key,
            context.project_name,
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")

    agent_config = get_agent_config(agent_key, app_config, context.project_name)
    agent = load_agent(agent_config)

    if auth_info.auth_type == AuthType.JWT_TOKEN and not has_required_permissions(
        auth_info.token, agent.REQUIRED_PERMISSIONS
    ):
        msg = get_translation("routes.error.insufficient_permissions", context.language)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)

    claim = _claim_root(agent_key, agent, context, root_claims)
    try:
        job_id, precheck_result = await _precheck_and_schedule(
            agent_key,
            agent,
            context,
            background_tasks,
            conn=conn,
            llm_factory=llm_factory,
            registry=registry,
            usage_store=usage_store,
            job_store=job_store,
            claim=claim,
        )
    except BaseException:
        if claim is not None:
            claim.release()
        raise

    return TriggerAgentResponse(status="accepted", warnings=precheck_result.warnings, job_id=job_id)


def _claim_root(
    agent_key: str, agent: Agent, context: ExecutionContext, root_claims: RootClaims
) -> RootClaim | None:
    """Claim the root for an agent that runs once per root; ``None`` for any other.

    Raises:
        HTTPException 409: A run of the agent on this root has not ended yet.
    """
    if getattr(agent, "ONE_RUN_PER_ROOT", False) is not True:
        return None
    root = context.root_uid or context.root_key or ""
    claim = root_claims.try_claim((agent_key, context.project_key, root))
    if claim is None:
        logger.info(
            "Agent '%s' is still running on '%s' in project '%s', refusing another start",
            agent_key,
            root,
            context.project_name,
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=get_translation("routes.error.root_busy", context.language),
        )
    return claim


async def _precheck_and_schedule(
    agent_key: str,
    agent: Agent,
    context: ExecutionContext,
    background_tasks: BackgroundTasks,
    *,
    conn: TBConnection,
    llm_factory: LLMFactory,
    registry: TaskRegistry,
    usage_store: UsageStore,
    job_store: JobStore,
    claim: RootClaim | None,
) -> tuple[str, PrecheckResult]:
    """Run the precheck, record the job and schedule the run; returns the job ID.

    The run releases *claim* when it ends.
    """
    precheck_log = PrecheckRecorder(get_translation("jobs.step.precheck", context.language))
    with job_scope(precheck_log):
        precheck_result = await _checked_precheck(agent_key, agent, context, conn)

    job_id = uuid4().hex
    await job_store.run(
        job_store.create,
        job_id,
        agent_key=agent_key,
        user_key=context.user_key,
        project_key=context.project_key,
        project_name=context.project_name,
        root_key=context.root_key,
        root_uid=context.root_uid,
        item_ids=precheck_result.items,
        warnings=precheck_result.warnings,
    )
    precheck_steps = precheck_log.steps()
    await job_store.run(job_store.set_steps, job_id, precheck_steps)

    background_tasks.add_task(
        _tracked_run_agent,
        registry,
        claim,
        agent_key=agent_key,
        agent=agent,
        context=context,
        conn=conn,
        llm_factory=llm_factory,
        item_ids=precheck_result.items,
        usage_store=usage_store,
        job_id=job_id,
        job_store=job_store,
        precheck_steps=precheck_steps,
    )
    logger.debug("Scheduled background task for agent '%s'", agent_key)

    return job_id, precheck_result


async def _checked_precheck(
    agent_key: str, agent: Agent, context: ExecutionContext, conn: TBConnection
) -> PrecheckResult:
    """Check the user's roles and the prompt, then run the agent's precheck.

    Every line logged here, TestBench calls included, ends up in the job's
    precheck step.

    Raises:
        HTTPException 403: The user has none of the agent's roles.
        HTTPException 409: The precheck failed.
    """
    logger.info(
        "Precheck of agent '%s' on %s '%s' in project '%s'",
        agent_key,
        context.element_type,
        context.root_key or context.root_uid,
        context.project_name,
    )
    if agent.ALLOWED_ROLES is not None:
        project_roles = set(get_project_roles(conn, context.project_key))
        logger.info(
            "Project roles of the user: %s",
            ", ".join(sorted(str(getattr(role, "value", role)) for role in project_roles))
            or "none",
        )
        if project_roles.isdisjoint(agent.ALLOWED_ROLES):
            sorted_roles = sorted(agent.ALLOWED_ROLES, key=lambda r: (type(r).__name__, r.value))
            translated_roles = [
                get_translation(f"roles.{role.name}", context.language) for role in sorted_roles
            ]
            msg = get_translation(
                "routes.error.insufficient_role",
                context.language,
                allowed_roles="\n".join([f"• {role}" for role in translated_roles]),
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)

    validate_template_and_agent_vars(context, agent)
    precheck_start_time = time.perf_counter()
    try:
        precheck_result = await agent.precheck(context, conn)
    except requests.exceptions.HTTPError as e:
        handle_requests_http_error(e)
    except TRANSPORT_ERRORS as e:
        handle_requests_transport_error(e)
    precheck_duration = time.perf_counter() - precheck_start_time
    logger.debug(
        "Precheck completed for agent '%s': passed=%s, items=%d in %.3f seconds",
        agent_key,
        precheck_result.passed,
        len(precheck_result.items),
        precheck_duration,
    )
    logger.debug("Precheck result for agent '%s': %s", agent_key, precheck_result)
    logger.info(
        "Precheck %s in %.2f s: %d items to process, %d warnings",
        "passed" if precheck_result.passed else "failed",
        precheck_duration,
        len(precheck_result.items),
        len(precheck_result.warnings),
    )

    if not precheck_result.passed:
        logger.debug("Conflict: The precheck failed for agent '%s'.", agent_key)
        precheck_failed_msg = get_translation("routes.error.precheck_failed", context.language)
        warnings_text = "\n".join(precheck_result.warnings)
        if warnings_text:
            detail = f"{precheck_failed_msg.removesuffix('.')}:\n{warnings_text}"
        else:
            detail = precheck_failed_msg
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=detail,
        )
    return precheck_result


async def _tracked_run_agent(
    registry: TaskRegistry, claim: RootClaim | None, agent_key: str, **kwargs
) -> None:
    """Run an agent while the console's in-flight registry counts it.

    A wrapper rather than a change to run_agent(): the console is an
    observer here, and tasks.py should not have to know it exists. The root
    *claim*, if any, is given back however the run ends.
    """
    try:
        async with registry.track(agent_key):
            await run_agent(agent_key=agent_key, **kwargs)
    finally:
        if claim is not None:
            claim.release()


def validate_template_and_agent_vars(context, agent):
    prompt_file = context.prompt_config.file
    prompt_template_variables = template_variables(prompt_file=prompt_file)
    agent_variables = get_type_hints(agent.AGENT_DATA_CLASS).keys()
    variant = get_prompt_variant(get_prompt_definition(prompt_file), context.prompt_config.variant)

    variant_variables: set[str] = set(variant.vars.keys())
    required_variant_variables: set[str] = {
        var for var, content in variant.vars.items() if content.required
    }

    template_var_keys = set(prompt_template_variables)

    is_valid_agent = validate_agent_variable(template_var_keys, agent_variables)

    if not is_valid_agent:
        declared = {f"agent.{name}" for name in agent_variables}
        error_detail = f"Undeclared agent variables: {sorted(template_var_keys - declared)}"
        error_msg = f"Agent variable validation failed for '{prompt_file}'. Details: {error_detail}"

        logger.error(error_msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error_msg)

    is_valid_template, template_errors = validate_template_placeholders(
        template_variables=template_var_keys,
        variant_variables=variant_variables,
        required_variables=required_variant_variables,
    )

    if not is_valid_template:
        error_detail = " | ".join(template_errors)
        error_msg = (
            f"Template placeholder validation failed for '{prompt_file}'. Details: {error_detail}"
        )

        logger.error(error_msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error_msg)

    chain_errors = chain_reference_errors(prompt_file)
    if chain_errors:
        error_msg = (
            f"Step chain validation failed for '{prompt_file}'. Details: {' | '.join(chain_errors)}"
        )
        logger.error(error_msg)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=error_msg)


def create_agent_router(
    agent_key: str,
    config: AgentConfig,
    prompt_definition: PromptDefinition | None = None,
    only_project: str | None = None,
) -> APIRouter:
    """Create the router of *config*'s endpoint.

    With *only_project*, the endpoint is a fork's own and serves only that
    project; any other answers 404 (ADR 0004).
    """
    router = APIRouter(
        tags=["Agents"],
        dependencies=[Depends(validate_auth_token)],
    )

    @router.post(
        config.endpoint_path,
        summary=prompt_definition.summary if prompt_definition else None,
        description=prompt_definition.description if prompt_definition else None,
        **TRIGGER_AGENT_ROUTE_KWARGS,
    )
    async def trigger_agent(
        trigger_request: TriggerAgentRequest,
        background_tasks: BackgroundTasks,
        conn: TBConnection = Depends(get_tb_connection),
        llm_factory: LLMFactory = Depends(get_llm_factory),
        app_config: AppConfig = Depends(get_app_config),
        auth_info: AuthInfo = Depends(validate_auth_token),
        registry: TaskRegistry = Depends(get_task_registry),
        usage_store: UsageStore = Depends(get_usage_store),
        job_store: JobStore = Depends(get_job_store),
        root_claims: RootClaims = Depends(get_root_claims),
    ) -> TriggerAgentResponse:
        return await trigger_agent_execution(
            agent_key=agent_key,
            trigger_request=trigger_request,
            background_tasks=background_tasks,
            conn=conn,
            llm_factory=llm_factory,
            app_config=app_config,
            auth_info=auth_info,
            registry=registry,
            usage_store=usage_store,
            job_store=job_store,
            root_claims=root_claims,
            only_project=only_project,
        )

    return router


def get_agent_routers(app_config: AppConfig) -> list[APIRouter]:
    """Create routers for all enabled agents based on the application configuration."""
    routers = []
    for agent_key, agent_config in app_config.agents.items():
        if not agent_config.enabled:
            logger.debug("Agent '%s' is disabled in config, skipping router creation", agent_key)
            continue
        logger.debug("Creating router for enabled agent '%s'", agent_key)
        try:
            prompt_config = get_prompt_config(agent_key, app_config)
            prompt_def = get_prompt_definition(prompt_config.file)
        except Exception:
            prompt_def = None
        router = create_agent_router(agent_key, agent_config, prompt_def)
        routers.append(router)
    routers.extend(_fork_routers(app_config))
    return routers


def _fork_routers(app_config: AppConfig) -> list[APIRouter]:
    """Create a router for every project fork with an endpoint of its own."""
    routers = []
    for project_name in app_config.projects:
        for agent_key in project_endpoints(app_config, project_name):
            fork_config = get_agent_config(agent_key, app_config, project_name)
            logger.debug(
                "Creating router '%s' for the fork of agent '%s' in project '%s'",
                fork_config.endpoint_path,
                agent_key,
                project_name,
            )
            try:
                prompt_config = get_prompt_config(agent_key, app_config, project_name)
                prompt_def = get_prompt_definition(prompt_config.file)
            except Exception:
                prompt_def = None
            routers.append(
                create_agent_router(agent_key, fork_config, prompt_def, only_project=project_name)
            )
    return routers

"""Work out what a set of config edits would do, without doing any of it."""

from pathlib import Path
from typing import Any, NamedTuple

from testbench_ai_service.config import AppConfig
from testbench_ai_service.webui.config_io import read_config_file, redact_toml_text
from testbench_ai_service.webui.diff import file_diff
from testbench_ai_service.webui.document import apply_edits, load_document, render_document
from testbench_ai_service.webui.edits import merge_edits, validate_edit_paths
from testbench_ai_service.webui.models import PreviewResponse
from testbench_ai_service.webui.reload import restart_required
from testbench_ai_service.webui.validate import validate_config_dict


class ChangePlan(NamedTuple):
    """What applying a set of edits would do."""

    preview: PreviewResponse
    text: str
    """The rendered TOML ``apply`` writes -- exactly what ``preview`` showed."""
    has_write: bool
    candidate: AppConfig | None
    """The validated config the edits produce, or ``None`` when they are invalid."""


def changes_server(running: AppConfig, candidate: AppConfig) -> bool:
    """True when *candidate* points the service at another TestBench than *running*.

    Compared loosely (case, surrounding whitespace, trailing slash), so that
    re-typing the same address is not mistaken for a move to another server.
    """

    def normalized(url: str) -> str:
        return url.strip().rstrip("/").lower()

    return normalized(running.tb_server_url) != normalized(candidate.tb_server_url)


def plan_change(
    edits: dict[str, Any],
    config_path: Path,
    running: AppConfig,
) -> ChangePlan:
    """Work out what applying *edits* would do, without doing any of it.

    Returns the preview payload, the rendered TOML text, whether there is
    anything to write, and the validated candidate config, so ``apply`` can
    reuse exactly the text ``preview`` showed rather than re-deriving it and
    risking a different result.

    The server comparison is against *running*, the config the console's
    sessions signed in under -- not the file -- because that is the server a
    session's TestBench token belongs to.

    Everything is computed against *config_path* as it is on disk right now,
    which is what makes a second operator's diff show the first operator's
    changes instead of silently reverting them (spec 6.1).
    """
    validate_edit_paths(edits)

    document = load_document(config_path)
    current_text = render_document(document)

    merged = merge_edits(read_config_file(config_path), edits)
    candidate, issues = validate_config_dict(merged)

    if candidate is None:
        return ChangePlan(
            PreviewResponse(
                valid=False,
                issues=issues,
                diffs=[],
                restart_required=[],
                in_flight_tasks=0,
                toml=redact_toml_text(current_text),
            ),
            current_text,
            False,
            None,
        )

    apply_edits(document, edits)
    proposed_text = render_document(document)
    diff = file_diff(
        str(config_path.resolve()),
        redact_toml_text(current_text),
        redact_toml_text(proposed_text),
    )

    has_write = current_text != proposed_text

    return ChangePlan(
        PreviewResponse(
            valid=True,
            issues=[],
            diffs=[diff] if diff is not None else [],
            restart_required=restart_required(running, candidate),
            in_flight_tasks=0,
            toml=redact_toml_text(proposed_text),
            server_login_required=changes_server(running, candidate),
            new_tb_server_url=(
                candidate.tb_server_url if changes_server(running, candidate) else None
            ),
        ),
        proposed_text,
        has_write,
        candidate,
    )

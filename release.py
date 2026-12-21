#!/usr/bin/env python3
"""
Build, check and publish the testbench-ai-service package to PyPI.

The web console is built into ``testbench_ai_service/static/``, which is
git-ignored, and Flit packages whatever lies there when it builds. Publishing
from the working copy could therefore ship a stale console, or none at all.

This script never builds from the working copy. It works in a temporary folder:

1. export the committed state (``git archive HEAD``) into a temporary folder
2. build the web console there (``npm ci && npm run build``)
3. build the wheel and the sdist there (``flit build``)
4. check that both contain the web console
5. install the wheel into a fresh venv and smoke-test it (``init`` + ``start``,
   the console must be served)
6. copy the checked wheel and sdist to ``dist/``
7. only with ``--publish``: upload with ``flit publish`` from the same folder

Uncommitted changes are not part of the release, so the script refuses to run
while the working tree has any.

Usage:
    python release.py [options]

Options:
    --publish            Upload to the package index after all checks pass
    --repository NAME    Repository from .pypirc to upload to (e.g. testpypi)
    --skip-smoke-test    Do not install and start the wheel
    --keep-temp          Keep the temporary folder and print its path
"""

from __future__ import annotations

import argparse
import io
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

from build_binary import build_frontend

REPO_ROOT = Path(__file__).parent.resolve()
DIST_DIR = REPO_ROOT / "dist"
SMOKE_TEST = Path(".github") / "scripts" / "smoke_test.py"

PACKAGE = "testbench_ai_service"
# Files the two console builds always produce; both must be in every artefact.
REQUIRED_CONSOLE_FILES = (
    f"{PACKAGE}/static/admin/index.html",
    f"{PACKAGE}/static/job-view/job-view.html",
)


def _run(cmd: list[str], *, cwd: Path | None = None) -> None:
    print(f"\n>>> {' '.join(cmd)}\n", flush=True)
    result = subprocess.run(cmd, cwd=cwd, check=False)
    if result.returncode != 0:
        sys.exit(f"ERROR: Command failed with exit code {result.returncode}.")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=REPO_ROOT, check=True, capture_output=True, text=True
    ).stdout


def _ensure_clean_worktree() -> None:
    """Refuse to release while changes are not committed: they would not be in it."""
    status = _git("status", "--porcelain", "--untracked-files=no")
    if status.strip():
        sys.exit(
            "ERROR: The working tree has uncommitted changes. The release is built from "
            "HEAD only, so commit or discard them first:\n" + status
        )


def _ensure_flit() -> None:
    try:
        import flit  # noqa: PLC0415, F401
    except ImportError:
        sys.exit("ERROR: Flit is not installed. Run: pip install -e .[dev]")


def _export_head(target: Path) -> str:
    """Extract the committed tree at HEAD into ``target`` and return the commit id."""
    commit = _git("rev-parse", "--short", "HEAD").strip()
    archive = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    print(f"Exported HEAD ({commit}) to {target}")
    return commit


def _artefact_names(path: Path) -> list[str]:
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            return wheel.namelist()
    with tarfile.open(path) as sdist:
        # sdist members carry a "<name>-<version>/" prefix
        return [name.split("/", 1)[1] for name in sdist.getnames() if "/" in name]


def _check_console_included(artefacts: list[Path]) -> None:
    for artefact in artefacts:
        names = set(_artefact_names(artefact))
        missing = [f for f in REQUIRED_CONSOLE_FILES if f not in names]
        if missing:
            sys.exit(f"ERROR: {artefact.name} does not contain the web console: {missing}")
        count = sum(f"{PACKAGE}/static/" in n for n in names)
        print(f"OK: {artefact.name} contains the web console ({count} files)")


def _smoke_test(work: Path, wheel: Path) -> None:
    venv = work / "smoke-venv"
    _run([sys.executable, "-m", "venv", str(venv)])
    bin_dir = venv / ("Scripts" if sys.platform == "win32" else "bin")
    _run([str(bin_dir / "python"), "-m", "pip", "install", "--quiet", str(wheel)])
    _run(
        [
            sys.executable,
            str(work / "src" / SMOKE_TEST),
            "--require-console",
            "--",
            str(bin_dir / "testbench-ai-service"),
        ]
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build the package with the web console in a temporary folder, "
        "check it and optionally publish it.",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Upload to the package index after all checks pass.",
    )
    parser.add_argument(
        "--repository",
        metavar="NAME",
        help="Repository from .pypirc to upload to (passed to flit publish).",
    )
    parser.add_argument(
        "--skip-smoke-test",
        action="store_true",
        help="Do not install the wheel into a fresh venv and start it.",
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="Keep the temporary folder for inspection.",
    )
    return parser.parse_args()


def _release(work: Path, args: argparse.Namespace) -> None:
    src = work / "src"
    src.mkdir()
    commit = _export_head(src)

    build_frontend(src / "frontend")
    _run([sys.executable, "-m", "flit", "build", "--no-use-vcs"], cwd=src)

    artefacts = sorted((src / "dist").iterdir())
    wheels = [a for a in artefacts if a.suffix == ".whl"]
    if len(wheels) != 1 or len(artefacts) != 2:  # noqa: PLR2004
        sys.exit(f"ERROR: Expected one wheel and one sdist, got {[a.name for a in artefacts]}")
    _check_console_included(artefacts)

    if args.skip_smoke_test:
        print("Skipping smoke test (--skip-smoke-test)")
    else:
        _smoke_test(work, wheels[0])

    DIST_DIR.mkdir(exist_ok=True)
    for artefact in artefacts:
        shutil.copy2(artefact, DIST_DIR / artefact.name)
        print(f"Copied {artefact.name} to {DIST_DIR}")

    if not args.publish:
        print(f"\nBuilt and checked {commit}. Nothing uploaded; pass --publish to upload.")
        return

    # flit publish builds again before uploading. It does so from the same
    # folder, so the console it packages is the one checked above. The folder
    # is not a git checkout, hence --no-use-vcs (the default only from Flit 4).
    publish = [sys.executable, "-m", "flit", "publish", "--no-use-vcs"]
    if args.repository:
        publish += ["--repository", args.repository]
    _run(publish, cwd=src)
    print(f"\nPublished {commit}.")


def main() -> None:
    args = _parse_args()
    _ensure_flit()
    _ensure_clean_worktree()

    if args.keep_temp:
        work = Path(tempfile.mkdtemp(prefix="tb-ai-release-"))
        print(f"Temporary folder (kept): {work}")
        _release(work, args)
        return

    # node_modules holds read-only files and long paths on Windows; a failed
    # cleanup must not turn a good release into an error.
    with tempfile.TemporaryDirectory(prefix="tb-ai-release-", ignore_cleanup_errors=True) as tmp:
        _release(Path(tmp), args)


if __name__ == "__main__":
    main()

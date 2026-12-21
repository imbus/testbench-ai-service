# ruff: noqa: INP001  (a standalone CI script, not part of a package)
"""Smoke-test an installed TestBench AI Service: ``init``, then ``start``.

Runs the given command the way an operator would on a fresh machine:

1. ``<command> --version``
2. ``<command> init`` in an empty directory, which must write config.toml,
   prompts/ and templates/
3. ``<command> start`` on a free port, which must answer HTTP requests: the
   OpenAPI schema and the web console

``start`` refuses a config whose TestBench server does not answer, so the
generated config.toml is pointed at a stub server that this script runs.

PyInstaller only logs missing modules and a wheel can miss package data, so
both build without an error and fail only when started. This script is what
finds that.

Usage:
    python smoke_test.py [--require-console] -- testbench-ai-service
    python smoke_test.py -- dist/testbench-ai-service/testbench-ai-service

Exits non-zero, with the service's output, when any step fails.
"""

from __future__ import annotations

import argparse
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

STARTUP_TIMEOUT = 120  # seconds; a cold PyInstaller binary on macOS is slow
REQUEST_TIMEOUT = 10
CONSOLE_PLACEHOLDER = "The web console has not been built for this installation."


class SmokeTestError(Exception):
    pass


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


class _StubTestBenchHandler(BaseHTTPRequestHandler):
    """Answers every GET with an empty JSON list, enough for the startup check."""

    def do_GET(self) -> None:
        body = b"[]"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        print(f"[stub TestBench] {format % args}", flush=True)


def start_stub_testbench() -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubTestBenchHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/api/"


def point_config_at(config: Path, tb_server_url: str) -> None:
    text = config.read_text(encoding="utf-8")
    text, count = re.subn(
        r'^tb_server_url\s*=\s*".*"$',
        f'tb_server_url = "{tb_server_url}"',
        text,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise SmokeTestError("config.toml written by 'init' has no tb_server_url line")
    config.write_text(text, encoding="utf-8")


def run(command: list[str], cwd: Path) -> str:
    print(f"\n>>> {' '.join(command)}", flush=True)
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    output = result.stdout + result.stderr
    print(output, flush=True)
    if result.returncode != 0:
        raise SmokeTestError(f"'{' '.join(command)}' exited with {result.returncode}")
    return output


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")


def check_init(workdir: Path) -> None:
    for name in ("config.toml", "prompts", "templates"):
        path = workdir / name
        if not path.exists():
            raise SmokeTestError(f"'init' did not create {name}")
    if not (workdir / "config.toml").stat().st_size:
        raise SmokeTestError("'init' wrote an empty config.toml")
    if not any((workdir / "prompts").iterdir()):
        raise SmokeTestError("'init' created an empty prompts/ directory")


def wait_until_serving(process: subprocess.Popen[bytes], base_url: str) -> None:
    deadline = time.monotonic() + STARTUP_TIMEOUT
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise SmokeTestError(f"'start' exited with {process.returncode} before serving")
        try:
            status, _ = get(f"{base_url}/openapi.json")
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            time.sleep(1)
            continue
        if status == 200:  # noqa: PLR2004
            return
        raise SmokeTestError(f"GET /openapi.json answered {status}")
    raise SmokeTestError(f"'start' did not serve within {STARTUP_TIMEOUT} s")


def check_serving(base_url: str, *, require_console: bool) -> None:
    status, body = get(f"{base_url}/openapi.json")
    if status != 200 or '"paths"' not in body:  # noqa: PLR2004
        raise SmokeTestError(f"GET /openapi.json answered {status} without an API schema")
    print(f"GET /openapi.json -> {status}", flush=True)

    status, body = get(f"{base_url}/admin/")
    if status != 200:  # noqa: PLR2004
        raise SmokeTestError(f"GET /admin/ answered {status}")
    if require_console and CONSOLE_PLACEHOLDER in body:
        raise SmokeTestError("GET /admin/ serves the placeholder: the web console is missing")
    print(f"GET /admin/ -> {status}", flush=True)


def stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def smoke_test(command: list[str], *, require_console: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="tbai-smoke-") as tmp:
        workdir = Path(tmp)
        run([*command, "--version"], workdir)
        run([*command, "init"], workdir)
        check_init(workdir)

        stub, tb_server_url = start_stub_testbench()
        point_config_at(workdir / "config.toml", tb_server_url)

        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = workdir / "start.out"
        start = [*command, "start", "--host", "127.0.0.1", "--port", str(port)]
        print(f"\n>>> {' '.join(start)}", flush=True)
        with log_path.open("wb") as log:
            process = subprocess.Popen(start, cwd=workdir, stdout=log, stderr=subprocess.STDOUT)
            try:
                wait_until_serving(process, base_url)
                check_serving(base_url, require_console=require_console)
                if process.poll() is not None:
                    raise SmokeTestError(f"'start' exited with {process.returncode}")
            finally:
                stop(process)
                stub.shutdown()
                output = log_path.read_text(encoding="utf-8", errors="replace")
                print(output, flush=True)
        if "Traceback (most recent call last)" in output:
            raise SmokeTestError("'start' logged a traceback")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--require-console",
        action="store_true",
        help="Fail when /admin/ serves the 'console not built' placeholder.",
    )
    parser.add_argument("command", nargs="+", help="The testbench-ai-service command to test.")
    args = parser.parse_args()

    command = list(args.command)
    executable = Path(command[0])
    if executable.parent != Path() and not executable.is_absolute():
        command[0] = str(executable.resolve())

    try:
        smoke_test(command, require_console=args.require_console)
    except (SmokeTestError, subprocess.TimeoutExpired) as e:
        print(f"\nSMOKE TEST FAILED: {e}", file=sys.stderr, flush=True)
        return 1
    print("\nSmoke test passed: version, init and start work.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

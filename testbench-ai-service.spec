# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for testbench-ai-service
#
# Build with:
#   pyinstaller testbench-ai-service.spec --clean --noconfirm
#
# Or use the helper script which handles environment setup first:
#   python build_binary.py
#
# Output: dist/testbench-ai-service/  (onedir)

from PyInstaller.utils.hooks import (
    collect_all,
    collect_data_files,
    collect_submodules,
    copy_metadata,
)

# Collect everything from packages that use dynamic internal imports or
# have data files / lazy-loaded sub-packages.
uvicorn_datas, uvicorn_binaries, uvicorn_hiddenimports = collect_all("uvicorn")
fastapi_datas, fastapi_binaries, fastapi_hiddenimports = collect_all("fastapi")
sqlalchemy_datas, sqlalchemy_binaries, sqlalchemy_hiddenimports = collect_all("sqlalchemy")

# Package data files (prompts YAML/schema, locale JSON files)
pkg_datas = collect_data_files("testbench_ai_service")

datas = (
    pkg_datas
    + uvicorn_datas
    + fastapi_datas
    + sqlalchemy_datas
    # pydantic-ai and its dependencies read their own version from the package metadata
    # on import. Without it the binary builds clean and dies at startup with
    # PackageNotFoundError.
    + copy_metadata("pydantic-ai-slim", recursive=True)
)
binaries = uvicorn_binaries + fastapi_binaries + sqlalchemy_binaries
hiddenimports = (
    uvicorn_hiddenimports
    + fastapi_hiddenimports
    + sqlalchemy_hiddenimports
    + collect_submodules("testbench_ai_service")
    + collect_submodules("testbench_cli_reporter")
    + collect_submodules("testbench2robotframework")
    # Entra ID auth chain. Do NOT remove these as "unused": the async credential
    # pulls its HTTP transport in through imports PyInstaller's static analysis
    # cannot follow -- a function-level import in
    # azure/identity/_internal/pipeline.py:build_async_pipeline and a module-level
    # __getattr__ in azure/core/pipeline/transport/__init__.py that does
    # 'from ._aiohttp import AioHttpTransport'. Without azure.core / aiohttp
    # collected here the binary builds clean and dies at runtime with
    # "aiohttp package is not installed" on every auth_method = 'entra_id' deployment.
    + collect_submodules("azure.identity")
    + collect_submodules("azure.core")
    + collect_submodules("aiohttp")
    + collect_submodules("msal")
    + collect_submodules("msal_extensions")
    # Every LLM call runs through pydantic-ai (ADR 0005), which imports the
    # provider, model and profile module of a "<provider>:" prefix by name on
    # first use. Static analysis cannot see those imports; without them the
    # binary starts and fails on the first LLM call. Modules whose optional
    # SDK is not installed (google, mistral, ...) are skipped by PyInstaller.
    + collect_submodules("pydantic_ai.providers")
    + collect_submodules("pydantic_ai.models")
    + collect_submodules("pydantic_ai.profiles")
    + [
        # uvicorn server implementation modules loaded by string at runtime
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.http.httptools_impl",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.wsproto_impl",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.logging",
        # anyio backend loaded by name at runtime by starlette/fastapi
        "anyio._backends._asyncio",
        "anyio._backends._trio",
        # httpx2 used internally by the openai and anthropic clients
        "httpx2",
        # pydantic v2 core
        "pydantic.v1",
        # jsonschema validators loaded via importlib
        "jsonschema.validators",
        "jsonschema._format",
        # yaml (PyYAML)
        "yaml",
        # tomli / tomli-w / tomlkit for config parsing
        "tomli",
        "tomli_w",
        "tomlkit",
        # jinja2 template engine
        "jinja2",
        # python-dotenv
        "dotenv",
        # multiprocessing spawn support (needed for freeze_support on all platforms)
        "multiprocessing.resource_tracker",
        "multiprocessing.spawn",
    ]
)

a = Analysis(
    ["testbench_ai_service/__main__.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Dev / test tooling — not needed at runtime
        "pytest",
        "mypy",
        "ruff",
        "robotframework",
        "IPython",
        "ipykernel",
        "notebook",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # onedir: binaries live in COLLECT
    name="testbench-ai-service",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX can cause false-positive AV alerts; disable by default
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    contents_directory="lib",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="testbench-ai-service",
    contents_directory="lib",
)

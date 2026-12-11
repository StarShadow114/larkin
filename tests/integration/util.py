"""Shared helpers for the Larkin end-to-end (CLI) test suite.

Every test drives the real command line interface in a throw-away temporary
project so that the tests exercise exactly what a user runs.  No third-party
packages and no network access are required.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping

#: Repository root, discovered relative to this file (never hard-coded).
REPO_ROOT = Path(__file__).resolve().parents[2]

#: The documented launcher script.
LARKIN = REPO_ROOT / "bin" / "larkin"

#: Matches SGR colour escapes so tests can assert coloured/uncoloured output.
ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

#: Python interpreter running the test suite (used for py_compile-style checks).
PYTHON = sys.executable


def cli_environment(extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a deterministic environment for CLI subprocesses.

    ``LARKIN_LANG=en`` keeps diagnostics English unless a test overrides the
    language explicitly; ``--lang`` still wins over it.

    The repository root is prepended to ``PYTHONPATH`` so that launcher scripts
    and ``python3 -m larkin`` resolve the compiler package even when the
    subprocess runs inside a temporary project directory (the working directory
    is deliberately *not* the repository).
    """
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(REPO_ROOT) + (
        os.pathsep + existing if existing else ""
    )
    env["LARKIN_LANG"] = "en"
    env.pop("NO_COLOR", None)
    env.pop("LARKIN_MESSAGES_DIR", None)
    if extra:
        env.update(extra)
    return env


def run_cli(
    *args: str,
    cwd: Path | str | None = None,
    extra_env: Mapping[str, str] | None = None,
    timeout: int = 180,
) -> subprocess.CompletedProcess[str]:
    """Run ``./bin/larkin`` with ``args`` and capture its output as text."""
    return subprocess.run(
        [str(LARKIN), *args],
        cwd=str(cwd if cwd is not None else REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=cli_environment(extra_env),
    )


def has_ansi(text: str) -> bool:
    """True when ``text`` contains ANSI SGR colour escapes."""
    return ANSI_RE.search(text) is not None


def strip_ansi(text: str) -> str:
    """Remove ANSI SGR escapes from ``text``."""
    return ANSI_RE.sub("", text)


def make_project_yml(
    name: str = "demo",
    *,
    lang: str = "en",
    warnings_as_errors: bool = False,
    entry: str = "src/main.lk",
    output: str | None = None,
    compiler_extra: str = "",
    incremental_extra: str | None = None,
    extra: str = "",
) -> str:
    """Return a complete, valid ``project.yml`` using the documented defaults."""
    output_text = output if output is not None else f"build/{name}"
    if incremental_extra is None:
        incremental_extra = (
            "  enabled: true\n"
            "  cache_dir: .larkin-cache\n"
            "  lock_timeout_ms: 5000\n"
        )
    return (
        f"name: {name}\n"
        f"version: 0.1.0\n"
        "authors: []\n"
        'description: "end-to-end test project"\n'
        f"lang: {lang}\n"
        f"entry: {entry}\n"
        f"output: {output_text}\n"
        "compiler:\n"
        "  optimization: 2\n"
        "  debug_info: true\n"
        f"  warnings_as_errors: {str(warnings_as_errors).lower()}\n"
        "  target: vm\n"
        f"{compiler_extra}"
        "dependencies: {}\n"
        "incremental:\n"
        f"{incremental_extra}"
        "format:\n"
        "  indent: 4\n"
        "  max_width: 100\n"
        "  trailing_comma: true\n"
        "test:\n"
        "  dir: tests\n"
        '  pattern: "*_test.lk"\n'
        f"{extra}"
    )


def write_files(root: Path, files: Mapping[str, str]) -> None:
    """Create ``files`` (relative path -> text) below ``root``."""
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def write_project(
    root: Path,
    main: str,
    *,
    name: str = "demo",
    lang: str = "en",
    warnings_as_errors: bool = False,
    project_yml_text: str | None = None,
    files: Mapping[str, str] | None = None,
) -> Path:
    """Create a minimal buildable project and return its root."""
    root.mkdir(parents=True, exist_ok=True)
    config = project_yml_text
    if config is None:
        config = make_project_yml(
            name=name,
            lang=lang,
            warnings_as_errors=warnings_as_errors,
        )
    write_files(root, {"project.yml": config, "src/main.lk": main})
    if files:
        write_files(root, files)
    return root


def read_manifest(project_root: Path) -> dict[str, Any]:
    """Load ``.larkin-cache/manifest.json`` as JSON."""
    path = project_root / ".larkin-cache" / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def assert_no_ansi(testcase: Any, text: str) -> None:
    """Assert that ``text`` carries no ANSI escapes."""
    testcase.assertIsNone(
        ANSI_RE.search(text), f"expected plain text, got ANSI escapes in: {text!r}"
    )

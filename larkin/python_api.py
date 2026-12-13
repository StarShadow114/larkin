"""Embedding API: call Larkin from Python (the other side of ``std::py``).

The bridge is intentionally small and standard-library only::

    from larkin.python_api import run_source
    result = run_source('fn main() -> Void { println("hi") }')
    print(result.stdout)          # hi

Sources are compiled through the normal pipeline (checker + bytecode VM) in a
temporary directory, so the embedding API sees exactly the same diagnostics
and runtime semantics as the CLI.  Use :func:`run_lko` to execute an already
compiled ``.lko`` artifact without a compiler round-trip.
"""

from __future__ import annotations

import io
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import project as project_mod
from .diag import DiagnosticBag, Renderer
from .i18n import I18n, resolve_language

__all__ = [
    "ExecutionResult",
    "LarkinEmbedError",
    "compile_bundle",
    "run_file",
    "run_lko",
    "run_source",
]


@dataclass
class ExecutionResult:
    """Captured result of one embedded Larkin execution."""

    stdout: str
    stderr: str
    exit_code: int = 0
    bundle: dict[str, Any] | None = field(default=None, repr=False)


class LarkinEmbedError(Exception):
    """Raised when an embedded Larkin source fails to compile."""

    def __init__(self, message: str, diagnostics: list[Any] | None = None) -> None:
        super().__init__(message)
        self.diagnostics = list(diagnostics or [])


def _render_diagnostics(bag: DiagnosticBag) -> str:
    i18n = I18n.from_tables(
        "en", __import__("larkin.build", fromlist=["_load_message_tables"])._load_message_tables()
    )
    renderer = Renderer(i18n)
    return "\n".join(renderer.render(diagnostic) for diagnostic in bag.diagnostics)


def _build_file(path: Path) -> dict[str, Any]:
    from .build import build_project

    bag = DiagnosticBag()
    config = project_mod.default_config(path.parent)
    config.entry = path
    result = build_project(
        config, bag, do_codegen=True, require_main=True, target_override="vm"
    )
    if not result.ok or result.bundle is None:
        rendered = _render_diagnostics(bag)
        raise LarkinEmbedError(rendered or "embedded Larkin build failed", bag.diagnostics)
    return result.bundle


def compile_bundle(source: str, *, filename: str = "main.lk") -> dict[str, Any]:
    """Compile Larkin ``source`` and return its executable bytecode bundle."""
    with tempfile.TemporaryDirectory(prefix="larkin-embed-") as directory:
        path = Path(directory) / filename
        path.write_text(source, encoding="utf-8")
        return _build_file(path)


def _run_bundle(
    bundle: dict[str, Any],
    *,
    argv: list[str] | None = None,
    stdin: Any = None,
) -> ExecutionResult:
    from .vm import LarkinRuntimeError, LarkinThrown, VM
    from .build import render_custom_error

    stdout = io.StringIO()
    stderr = io.StringIO()
    vm = VM(bundle, stdout=stdout, stderr=stderr, argv=argv, stdin=stdin)
    exit_code = 0
    try:
        exit_code = vm.run()
    except LarkinThrown as error:
        i18n = I18n.from_tables("en", __import__("larkin.build", fromlist=["_load_message_tables"])._load_message_tables())
        stderr.write(render_custom_error(error, i18n))
        stderr.write("\n")
        exit_code = 0 if error.error.kind == "W" else 1
    except LarkinRuntimeError as error:
        i18n = I18n.from_tables("en", __import__("larkin.build", fromlist=["_load_message_tables"])._load_message_tables())
        stderr.write(error.render(Renderer(i18n)))
        stderr.write("\n")
        exit_code = 1
    return ExecutionResult(
        stdout.getvalue(), stderr.getvalue(), exit_code, bundle=bundle
    )


def run_source(
    source: str,
    *,
    filename: str = "main.lk",
    argv: list[str] | None = None,
    stdin: Any = None,
) -> ExecutionResult:
    """Compile and execute Larkin ``source``; return captured output."""
    bundle = compile_bundle(source, filename=filename)
    return _run_bundle(bundle, argv=argv, stdin=stdin)


def run_file(
    path: str | Path,
    *,
    argv: list[str] | None = None,
    stdin: Any = None,
) -> ExecutionResult:
    """Compile and execute a Larkin file or project directory."""
    from .build import build_project

    target = Path(path).expanduser()
    bag = DiagnosticBag()
    if target.is_file():
        config = project_mod.default_config(target.parent)
        config.entry = target
    else:
        config = project_mod.load_project(target, bag)
    result = build_project(
        config, bag, do_codegen=True, require_main=True, target_override="vm"
    )
    if not result.ok or result.bundle is None:
        raise LarkinEmbedError(_render_diagnostics(bag) or "build failed", bag.diagnostics)
    return _run_bundle(result.bundle, argv=argv, stdin=stdin)


def run_lko(
    path: str | Path,
    *,
    argv: list[str] | None = None,
    stdin: Any = None,
) -> ExecutionResult:
    """Execute a compiled ``.lko`` bytecode artifact."""
    from .lko import load_lko

    bundle = load_lko(path)
    return _run_bundle(bundle, argv=argv, stdin=stdin)

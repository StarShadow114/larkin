"""Run ``.lks`` scripts (and other Larkin programs) from the ``std::isyu`` module.

``.lks`` scripts execute top-down inside a synthetic ``__script`` function and
need neither ``fn main`` nor ``project.yml``.  The runner uses the normal build
pipeline, so imports, the checker and bytecode generation apply unchanged.
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path
from typing import Any

from .diag import DiagnosticBag, Renderer
from .i18n import I18n

__all__ = [
    "build_script_source",
    "build_target",
    "capture_source",
    "capture_target",
    "run_source",
    "run_target",
]


def _compile(
    entry: Path,
    root: Path | None = None,
) -> tuple[dict[str, Any] | None, str, DiagnosticBag, Any]:
    from . import build, project

    bag = DiagnosticBag()
    if root is not None:
        config = project.load_project_for_target(entry, bag)
    else:
        config = project.default_config(entry.parent)
        config.entry = entry
    result = build.build_project(
        config, bag, do_codegen=True, require_main=True, target_override="vm"
    )
    i18n = I18n(getattr(config, "lang", "en") or "en")
    if not result.ok or result.bundle is None:
        return None, "", bag, i18n
    return result.bundle, "", bag, i18n


def build_script_source(source: str, *, filename: str = "script.lks") -> tuple[dict[str, Any] | None, str]:
    with tempfile.TemporaryDirectory(prefix="larkin-isYu-") as directory:
        path = Path(directory) / filename
        path.write_text(source, encoding="utf-8")
        bundle, _message, bag, i18n = _compile(path)
        if bundle is None:
            renderer = Renderer(i18n)
            return None, "\n".join(renderer.render(d) for d in bag.diagnostics)
        return bundle, ""


def build_target(path: str | Path) -> tuple[dict[str, Any] | None, str]:
    from . import project

    target = Path(path).expanduser()
    if not target.exists():
        return None, f"error: path not found: {target}"
    try:
        root = project.find_project(target if target.is_dir() else target.parent)
    except OSError:
        root = None
    bundle, _message, bag, i18n = _compile(target, root)
    if bundle is None:
        renderer = Renderer(i18n)
        return None, "\n".join(renderer.render(d) for d in bag.diagnostics)
    return bundle, ""


def _run(
    bundle: dict[str, Any],
    *,
    stdout: Any = None,
    stderr: Any = None,
    stdin: Any = None,
    argv: list[str] | None = None,
) -> int:
    from .build import render_custom_error
    from .vm import LarkinRuntimeError, LarkinThrown, VM

    out = stdout if stdout is not None else io.StringIO()
    err = stderr if stderr is not None else io.StringIO()
    vm = VM(bundle, stdout=out, stderr=err, stdin=stdin, argv=argv)
    try:
        return vm.run()
    except LarkinThrown as error:
        i18n = I18n("en")
        err.write(render_custom_error(error, i18n))
        err.write("\n")
        return 0 if error.error.kind == "W" else 1
    except LarkinRuntimeError as error:
        err.write(error.render(Renderer(I18n("en"))))
        err.write("\n")
        return 1


def run_source(
    source: str,
    *,
    stdout: Any = None,
    stderr: Any = None,
    stdin: Any = None,
    argv: list[str] | None = None,
) -> int:
    bundle, message = build_script_source(source)
    if bundle is None:
        if stderr is not None:
            stderr.write(message + "\n")
        return 1
    return _run(bundle, stdout=stdout, stderr=stderr, stdin=stdin, argv=argv)


def run_target(
    path: str | Path,
    *,
    stdout: Any = None,
    stderr: Any = None,
    stdin: Any = None,
    argv: list[str] | None = None,
) -> int:
    bundle, message = build_target(path)
    if bundle is None:
        if stderr is not None:
            stderr.write(message + "\n")
        return 1
    return _run(bundle, stdout=stdout, stderr=stderr, stdin=stdin, argv=argv)


def capture_source(source: str) -> str:
    output = io.StringIO()
    error = io.StringIO()
    code = run_source(source, stdout=output, stderr=error)
    if code != 0:
        return output.getvalue() + error.getvalue()
    return output.getvalue()


def capture_target(path: str | Path) -> str:
    output = io.StringIO()
    error = io.StringIO()
    code = run_target(path, stdout=output, stderr=error)
    if code != 0:
        return output.getvalue() + error.getvalue()
    return output.getvalue()

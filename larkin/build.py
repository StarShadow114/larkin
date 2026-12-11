"""Build driver: project -> discovery -> incremental check/codegen -> link -> package.

This module is the only place that knows the pipeline order.  It is also used by
``larkin test`` and by the ``run``/``build`` commands.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import io
import json
import os
import platform
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import ast, codegen, modules
from .diag import DiagnosticBag
from .incremental import BuildCache, LockTimeout, target_triple

__all__ = [
    "BuildResult",
    "build_project",
    "run_program",
    "write_vm_bundle",
    "write_native_executable",
    "discover_tests",
    "run_tests",
    "main_function",
]


@dataclass
class UnitStatus:
    module: str
    hit: bool
    reason: str = ""


@dataclass
class BuildResult:
    ok: bool
    bundle: dict[str, Any] | None = None
    loaded: modules.LoadedProject | None = None
    interfaces: dict[str, Any] = field(default_factory=dict)
    units: dict[str, Any] = field(default_factory=dict)
    statuses: list[UnitStatus] = field(default_factory=list)
    config: Any = None


def _with_entry(config: Any, entry: Path) -> Any:
    try:
        return dataclasses.replace(config, entry=Path(entry))
    except (TypeError, ValueError):  # pragma: no cover - alternative config impl
        import copy

        new_config = copy.copy(config)
        new_config.entry = Path(entry)
        return new_config


def entry_function(module: ast.Module, name: str = "main") -> ast.FnDecl | None:
    """Return the active function ``name`` of a module, if any."""
    for decl in module.decls:
        if (
            isinstance(decl, ast.FnDecl)
            and decl.name == name
            and codegen.cfg_active(decl)
        ):
            return decl
    return None


def main_function(module: ast.Module) -> ast.FnDecl | None:
    """Return the active ``fn main`` of a module, if any."""
    return entry_function(module, "main")


def build_project(
    config: Any,
    bag: DiagnosticBag,
    *,
    do_codegen: bool = True,
    verbose: bool = False,
    require_main: bool = True,
    target_override: str | None = None,
    verbose_stream: Any = None,
) -> BuildResult:
    """Run the whole pipeline.

    Args:
        config: ``project.ProjectConfig``.
        bag: Diagnostic sink (errors and warnings are appended here).
        do_codegen: ``False`` for ``larkin check`` (type checking only).
        verbose: emit per-unit hit/miss lines.
        require_main: require an entry ``fn main()``.
        target_override: CLI ``--target`` overriding ``project.yml``.
        verbose_stream: destination for verbose lines (default stderr).
    """
    from .checker import check_module
    from .typesys import Interface, interface_hash

    if target_override:
        try:
            config.compiler.target = target_override
        except AttributeError:  # pragma: no cover - frozen config
            pass

    stream = verbose_stream if verbose_stream is not None else sys.stderr
    loaded = modules.discover(config, bag)
    context = loaded.merged_context(bag)
    loaded.context = context
    loaded.entry_function = context.entry_name
    loaded.is_test = context.is_test
    result = BuildResult(ok=False, loaded=loaded, config=config)
    statuses: list[UnitStatus] = []
    if bag.has_errors:
        # Import graph is broken (missing module, cycle, parse error): do not
        # cascade into the type checker, whose missing-interface errors would
        # only bury the root cause.
        return result

    def verbose_line(status: UnitStatus) -> None:
        if not verbose:
            return
        tag = "[hit ]" if status.hit else "[miss]"
        suffix = f"  ({status.reason})" if status.reason else ""
        print(f"{tag} {status.module}{suffix}", file=stream)

    if do_codegen:
        cache = BuildCache(config, bag)
        try:
            with cache.locked():
                cache.load_manifest()
                try:
                    return _build_units(
                        config, bag, loaded, cache, result, statuses,
                        verbose_line, do_codegen=True,
                        require_main=require_main, verbose=verbose,
                    )
                finally:
                    cache.save_manifest()
        except LockTimeout as exc:
            span = _config_span(config)
            bag.add(
                "E0610",
                span,
                pid=exc.owner_pid if exc.owner_pid is not None else "unknown",
                timeout=exc.timeout_ms,
            )
            result.ok = False
            return result
    return _build_units(
        None, bag, loaded, None, result, statuses, verbose_line,
        do_codegen=False, require_main=require_main, verbose=verbose,
    )


def _config_span(config: Any):
    from .span import Span

    path = getattr(config, "config_path", None) or (
        Path(getattr(config, "root")) / "project.yml"
    )
    return Span(str(path), 1, 1, 1, 1, 0, 0)


def _build_units(
    config: Any,
    bag: DiagnosticBag,
    loaded: modules.LoadedProject,
    cache: BuildCache | None,
    result: BuildResult,
    statuses: list[UnitStatus],
    verbose_line: Callable[[UnitStatus], None],
    *,
    do_codegen: bool,
    require_main: bool,
    verbose: bool,
) -> BuildResult:
    from .checker import check_module
    from .typesys import Interface, interface_hash

    units: dict[str, Any] = {}
    interfaces: dict[str, Any] = {}

    entry_function_name = getattr(loaded, "entry_function", "main") or "main"
    if require_main:
        entry_main = entry_function(loaded.entry, entry_function_name)
        if entry_main is None:
            if getattr(loaded, "is_test", False):
                # A test file marked by head_define::test has no entry point.
                test_define = getattr(loaded, "context", None)
                test_define = (
                    test_define.get("head_define::test")
                    if test_define is not None
                    else None
                )
                span = (
                    test_define.span if test_define is not None
                    else loaded.entry.span
                )
                bag.add("E0201", span)
            else:
                bag.add(
                    "E2016",
                    loaded.entry.span,
                    module=loaded.entry_module,
                )
        elif len(entry_main.params) > 0:
            bag.add(
                "E2016",
                entry_main.span,
                module=loaded.entry_module,
            )

    for module_path in loaded.order:
        module = loaded.modules[module_path]
        source_path = loaded.paths[module_path]
        try:
            source_digest = modules.source_hash(source_path)
        except OSError:  # pragma: no cover - vanished file
            source_digest = ""
        dep_modules = loaded.deps.get(module_path, [])
        dep_hashes = _transitive_dep_hashes(
            module_path, loaded, interfaces, interface_hash
        )
        status = UnitStatus(module=module_path, hit=False)
        index_before = len(bag.diagnostics)

        if cache is not None and cache.enabled:
            key = cache.compute_key(module_path, source_digest, dep_hashes)
            record = cache.unit_record(module_path)
            hit = False
            reason = ""
            if record is None:
                reason = "no cached entry"
            elif record.get("source_hash") != source_digest:
                reason = "source changed"
            elif record.get("deps") != dep_hashes:
                changed = _changed_dep(record.get("deps"), dep_hashes)
                reason = f"dependency changed: {changed}"
            elif record.get("key") != key:
                reason = "compiler or configuration changed"
            else:
                unit_obj = cache.load_object(key)
                if unit_obj is None or not getattr(unit_obj, "interface_json", None):
                    reason = "cached object missing or corrupt"
                else:
                    try:
                        interface = Interface.from_json(unit_obj.interface_json)
                    except (KeyError, TypeError, ValueError):
                        reason = "cached interface corrupt"
                    else:
                        hit = True
                        units[module_path] = unit_obj
                        interfaces[module_path] = interface
                        status.hit = True
            if hit:
                statuses.append(status)
                verbose_line(status)
                continue
            status.reason = reason
        else:
            status.reason = "cache disabled"

        # -- miss: type-check -----------------------------------------
        interface = check_module(
            module,
            interfaces,
            bag,
            entry_function=(
                getattr(loaded, "entry_function", "main")
                if module_path == loaded.entry_module
                else None
            ),
            compile_context=getattr(loaded, "context", None),
        )
        new_errors = [
            d for d in bag.diagnostics[index_before:]
            if d.effective_severity == "error"
        ]
        if new_errors:
            statuses.append(status)
            verbose_line(status)
            result.statuses = statuses
            result.interfaces = interfaces
            result.ok = False
            return result
        interfaces[module_path] = interface
        if do_codegen:
            unit_obj = codegen.compile_module(
                module,
                interface,
                interfaces,
                config,
                deps=dep_modules,
            )
            units[module_path] = unit_obj
            if cache is not None and cache.enabled:
                cache.set_unit_record(
                    module_path,
                    key=key,
                    deps=dep_hashes,
                    interface_hash=interface_hash(interface),
                    source_hash=source_digest,
                )
                cache.store_object(
                    key,
                    unit_obj,
                    {
                        "unit": module_path,
                        "key": key,
                        "deps": dep_hashes,
                        "interface_hash": interface_hash(interface),
                        "source_hash": source_digest,
                    },
                )
        statuses.append(status)
        verbose_line(status)

    if cache is not None:
        cache.save_manifest()

    result.statuses = statuses
    result.interfaces = interfaces
    result.units = units
    if bag.has_errors:
        result.ok = False
        return result
    if not do_codegen:
        result.ok = True
        return result

    try:
        bundle = codegen.link(
            [units[name] for name in loaded.order if name in units],
            loaded.entry_module,
            bag,
            entry_function=getattr(loaded, "entry_function", "main"),
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as internal error upstream
        raise codegen.CodegenError(str(exc)) from exc
    result.bundle = bundle
    result.ok = True
    return result


def _transitive_dep_hashes(
    module: str,
    loaded: modules.LoadedProject,
    interfaces: dict[str, Any],
    interface_hash: Any,
) -> dict[str, str]:
    """Interface hashes of every transitive dependency of ``module``.

    Using transitive interface hashes (rather than only direct dependencies)
    is what makes an implementation-only change in a deep dependency
    unnecessary to propagate through intermediate modules.
    """
    result: dict[str, str] = {}
    queue = list(loaded.deps.get(module, []))
    seen: set[str] = set()
    while queue:
        dep = queue.pop(0)
        if dep in seen:
            continue
        seen.add(dep)
        if dep in interfaces:
            result[dep] = interface_hash(interfaces[dep])
        queue.extend(loaded.deps.get(dep, []))
    return result


def _changed_dep(old: Any, new: dict[str, str]) -> str:
    if not isinstance(old, dict):
        return "<unknown>"
    for name, digest in new.items():
        if old.get(name) != digest:
            return name
    for name in old:
        if name not in new:
            return name
    return "<unknown>"


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


def run_program(bundle: dict[str, Any], bag: DiagnosticBag, i18n: Any) -> int:
    """Run a linked bundle; render runtime errors with a full stack trace."""
    from .diag import Renderer
    from .vm import VM, LarkinRuntimeError

    renderer = Renderer(i18n)
    try:
        return VM(bundle).run()
    except LarkinRuntimeError as error:
        text = error.render(renderer)
        print(text, file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# Output artefacts
# ---------------------------------------------------------------------------


def write_vm_bundle(bundle: dict[str, Any], output: Path) -> Path:
    """Write the serialised bytecode bundle (``target: vm``)."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(bundle, indent=1, sort_keys=True), encoding="utf-8"
    )
    return output


def _load_message_tables() -> dict[str, Any]:
    from .i18n import messages_dir
    from .yamlparse import parse_yaml

    tables: dict[str, Any] = {}
    for language in ("en", "zh"):
        path = messages_dir() / f"{language}.yml"
        if path.is_file():
            try:
                tables[language] = parse_yaml(path.read_text(encoding="utf-8"))
            except Exception:  # pragma: no cover - packaging robustness
                tables[language] = {}
    return tables


def write_native_executable(
    bundle: dict[str, Any], output: Path, version: str, lang: str = "en"
) -> Path:
    """Create a self-contained executable zipapp embedding the VM + bytecode.

    In the VM route ``native`` means "self-contained executable", not machine
    code: a ``#!/usr/bin/env python3`` archive that only requires a Python 3
    interpreter.  This is documented in README/docs.
    """
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    package_dir = Path(__file__).resolve().parent
    tables = _load_message_tables()
    main_source = f'''# Larkin self-contained executable (route A: bytecode VM)
import sys

BAKED_LANG = {lang!r}

from larkin.diag import Renderer
from larkin.i18n import I18n, resolve_language
from larkin.vm import LarkinRuntimeError, VM

import larkin_messages
import larkin_program


def main() -> int:
    lang = resolve_language(None, BAKED_LANG, None)
    i18n = I18n.from_tables(lang, larkin_messages.TABLES)
    renderer = Renderer(i18n, "auto", sys.stdout)
    try:
        return VM(larkin_program.BUNDLE).run()
    except LarkinRuntimeError as error:
        print(error.render(renderer), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
'''
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("__main__.py", main_source)
        archive.writestr(
            "larkin_program.py",
            "# generated by `larkin build`\nBUNDLE = "
            + repr(bundle)
            + "\n",
        )
        archive.writestr(
            "larkin_messages.py",
            "# generated by `larkin build`\nTABLES = " + repr(tables) + "\n",
        )
        for py_file in sorted(package_dir.glob("*.py")):
            archive.write(py_file, f"larkin/{py_file.name}")
        archive.writestr("larkin/VERSION", version)
    payload = b"#!/usr/bin/env python3\n" + buffer.getvalue()
    output.write_bytes(payload)
    output.chmod(0o755)
    return output


def package_program(
    bundle: dict[str, Any], config: Any, version: str
) -> Path:
    """Write the configured build artefact (``native`` or ``vm``)."""
    output = Path(config.output)
    if not output.is_absolute():
        output = Path(config.root) / output
    target = getattr(config.compiler, "target", "vm")
    if target == "native":
        return write_native_executable(
            bundle, output, version, getattr(config, "lang", "en")
        )
    return write_vm_bundle(bundle, output)


# ---------------------------------------------------------------------------
# Test runner
# ---------------------------------------------------------------------------


def discover_tests(
    config: Any, targets: list[Path] | None = None
) -> list[Path]:
    """Return the test files to run.

    Without ``targets`` the configured ``test.dir`` / ``test.pattern`` is used.
    With ``targets`` each entry may be a ``.lk`` file or a directory; files are
    taken verbatim and directories are scanned with the configured pattern.
    """
    if targets:
        files: list[Path] = []
        for target in targets:
            path = Path(target)
            if path.is_file():
                files.append(path)
            elif path.is_dir():
                files.extend(sorted(path.rglob(config.test.pattern)))
        return sorted(dict.fromkeys(files))
    directory = Path(config.test.dir)
    if not directory.is_absolute():
        directory = Path(config.root) / directory
    if not directory.is_dir():
        return []
    return sorted(directory.glob(config.test.pattern))


def run_tests(
    config: Any,
    bag: DiagnosticBag,
    i18n: Any,
    verbose: bool = False,
    targets: list[Path] | None = None,
) -> int:
    """Compile and run every ``@test`` function in the configured test files."""
    from .diag import Renderer
    from .vm import VM, LarkinRuntimeError

    from . import __version__

    renderer = Renderer(i18n)
    files = discover_tests(config, targets)
    if not files:
        if targets:
            print("no test files matched the given targets", file=sys.stderr)
        else:
            print(
                f"no test files matched {config.test.dir}/{config.test.pattern}",
                file=sys.stderr,
            )
        return 1
    failures = 0
    total = 0
    for test_file in files:
        run_bag = DiagnosticBag()
        test_config = _with_entry(config, test_file)
        try:
            test_config.extra_source_roots = [Path(config.entry).parent]
        except AttributeError:  # pragma: no cover - frozen config
            pass
        try:
            result = build_project(
                test_config,
                run_bag,
                do_codegen=True,
                verbose=verbose,
                require_main=False,
            )
        except codegen.CodegenError as error:  # pragma: no cover - internal
            print(f"internal compiler error: {error}", file=sys.stderr)
            failures += 1
            continue
        if not result.ok or result.bundle is None:
            failures += 1
            print(renderer.render_all(run_bag.sorted()), file=sys.stderr)
            continue
        if run_bag.diagnostics:
            print(renderer.render_all(run_bag.sorted()), file=sys.stderr)
        if (
            config.compiler.warnings_as_errors
            and run_bag.warnings
        ):
            print(
                f"{test_file}: warnings are treated as errors by "
                "project.yml (compiler.warnings_as_errors)",
                file=sys.stderr,
            )
            failures += 1
            continue
        test_functions: list[tuple[str, ast.FnDecl]] = []
        entry_module = result.loaded.entry_module
        for module_name in result.loaded.order:
            module_ast = result.loaded.modules[module_name]
            for fn in _collect_test_functions(module_ast):
                test_functions.append((module_name, fn))
        if not test_functions:
            print(
                f"warning: {test_file} has no @test functions", file=sys.stderr
            )
            continue
        for module_name, function in test_functions:
            total += 1
            qualified = getattr(
                function, "qualified_name", f"{module_name}::{function.name}"
            )
            try:
                VM(result.bundle).run_function(qualified, [])
            except LarkinRuntimeError as error:
                failures += 1
                print(f"FAIL {test_file.name}::{function.name}", file=sys.stderr)
                print(error.render(renderer), file=sys.stderr)
            except Exception as error:  # noqa: BLE001 - report unexpected VM errors
                failures += 1
                print(
                    f"FAIL {test_file.name}::{function.name}: {error}",
                    file=sys.stderr,
                )
            else:
                print(f"ok   {test_file.name}::{function.name}")
    passed = total - failures
    print(f"\n{passed}/{total} tests passed")
    return 0 if failures == 0 and total > 0 else 1


def _collect_test_functions(module: ast.Module) -> list[ast.FnDecl]:
    found: list[ast.FnDecl] = []
    for decl in module.decls:
        if not isinstance(decl, ast.FnDecl):
            continue
        if not codegen.cfg_active(decl):
            continue
        for attr in decl.attrs:
            if attr.name == "test":
                found.append(decl)
                break
    return found

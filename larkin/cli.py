"""Command line interface for the Larkin toolchain.

Subcommands: ``build``, ``run``, ``check``, ``fmt``, ``test``, ``new``,
``doc``, ``dump-tokens``, ``dump-ast``.  Exit codes: 0 success, 1
compile/runtime error, 2 usage error, 3 internal compiler error.

Diagnostics always go to stderr; program output and status messages to stdout.
"""

from __future__ import annotations

import argparse
import faulthandler
import os
import platform
import shlex
import signal
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from . import __version__, langdebug
from .diag import ColorMode, DiagnosticBag, Renderer
from .i18n import I18n, SUPPORTED_LANGS, resolve_language

__all__ = ["main", "build_parser"]


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def _common_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument(
        "--lang",
        choices=list(SUPPORTED_LANGS),
        default=argparse.SUPPRESS,
        help="diagnostic language: en or zh (overrides project.yml and LARKIN_LANG)",
    )
    parent.add_argument(
        "--color",
        choices=list(ColorMode.CHOICES),
        default=argparse.SUPPRESS,
        help="colour output: auto (default), always, never",
    )
    parent.add_argument("--verbose", action="store_true", default=argparse.SUPPRESS,
                        help="verbose output")
    parent.add_argument(
        "--contract-level", choices=("ignore", "observe", "enforce"),
        default=argparse.SUPPRESS,
        help="contract checking level (default: enforce)",
    )
    return parent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="larkin",
        description="Larkin compiler, runtime and toolchain",
    )
    parser.add_argument(
        "--version", action="version", version=f"larkin {__version__}"
    )
    parser.add_argument(
        "--lang", choices=list(SUPPORTED_LANGS), default=argparse.SUPPRESS,
        help="diagnostic language: en or zh",
    )
    parser.add_argument(
        "--color", choices=list(ColorMode.CHOICES), default=argparse.SUPPRESS,
        help="colour output: auto, always, never",
    )
    parser.add_argument(
        "--contract-level", choices=("ignore", "observe", "enforce"),
        default=argparse.SUPPRESS,
        help="contract checking level (default: enforce)",
    )
    common = _common_parent()
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    build = subparsers.add_parser("build", parents=[common],
                                  help="compile the project")
    build.add_argument("path", nargs="?", default=argparse.SUPPRESS, help="project root or .lk file")
    build.add_argument("--release", action="store_true",
                       help="optimisation level 3")
    build.add_argument("--target", choices=("vm", "native", "elf"),
                       help="output target override")
    build.add_argument("--emit-lko", metavar="PATH",
                       help="also write the linked program as a hexadecimal .lko file")

    run = subparsers.add_parser("run", parents=[common],
                                help="compile and execute the project")
    run.add_argument("path", nargs="?", default=argparse.SUPPRESS, help="project root or .lk file")
    run.add_argument("--release", action="store_true",
                     help="optimisation level 3")
    run.add_argument("--target", choices=("vm", "native", "elf"),
                     help="output target override")
    run.add_argument("argv", nargs=argparse.REMAINDER,
                     help="arguments passed to main(argv)")

    check = subparsers.add_parser("check", parents=[common],
                                  help="type-check without generating code")
    check.add_argument("path", nargs="?", default=argparse.SUPPRESS,
                       help="project root or .lk file")

    fmt = subparsers.add_parser("fmt", parents=[common],
                                help="format Larkin source files")
    fmt.add_argument("path", nargs="+", default=None,
                     help="files or directories to format")
    fmt.add_argument("--check", action="store_true",
                     help="exit 1 if any file would change; do not write")
    fmt.add_argument("--write", action="store_true",
                     help="rewrite files in place (default)")
    fmt.add_argument("--stdout", action="store_true",
                     help="print the formatted file to stdout")

    test = subparsers.add_parser("test", parents=[common],
                                 help="run @test functions")
    test.add_argument(
        "path", nargs="?",
        help="project root, .lk test file or directory (default: project test dir)",
    )

    config = subparsers.add_parser(
        "config", parents=[common],
        help="inspect or convert a Larkin config (.lkc / .config.lks / project.yml)",
    )
    config.add_argument("path", nargs="?", default=argparse.SUPPRESS,
                        help="project root or config file")
    config.add_argument("--check", action="store_true",
                        help="validate only; print no config text")
    config.add_argument("--json", action="store_true",
                        help="print the effective config as JSON")
    config.add_argument("--emit", metavar="FILE",
                        help="write the effective config as project.yml-style YAML")

    doc = subparsers.add_parser(
        "doc", parents=[common],
        help="link Larkin and installed-package docs into <project>/docs",
    )
    doc.add_argument("path", nargs="?", default=argparse.SUPPRESS,
                     help="project root (default: LARKIN_PROJECT or .)")
    doc.add_argument("--force", action="store_true",
                     help="replace stale links that point somewhere else")
    doc.add_argument("--check", action="store_true",
                     help="report the link plan without writing anything")
    doc.add_argument("--json", action="store_true",
                     help="print the link plan as JSON")

    task = subparsers.add_parser(
        "task", parents=[common],
        help="run a named task declared in the project.yml task block"
    )
    task.add_argument("name", nargs="?", help="task name (omit to list tasks)")
    task.add_argument("--list", action="store_true",
                      help="list available tasks instead of running one")
    task.add_argument("args", nargs=argparse.REMAINDER,
                      help="extra arguments appended to the task command")

    new = subparsers.add_parser("new", help="create a new Larkin project")
    new.add_argument("name", help="project directory name")
    new.add_argument("--dir", default=".", help="parent directory")

    tokens = subparsers.add_parser("dump-tokens", parents=[common],
                                   help="print the token stream of a file")
    tokens.add_argument("file", help=".lk source file")

    ast_parser = subparsers.add_parser("dump-ast", parents=[common],
                                       help="print the AST of a file as JSON")
    ast_parser.add_argument("file", help=".lk source file")

    debug = subparsers.add_parser(
        "debug", parents=[common], help="run a program under the debugger"
    )
    debug.add_argument("path", nargs="?", default=argparse.SUPPRESS, help="project root or .lk file")
    debug.add_argument("--release", action="store_true",
                       help="optimisation level 3")
    debug.add_argument("--target", choices=("vm", "native", "elf"),
                       help="output target override")
    debug.add_argument("argv", nargs=argparse.REMAINDER,
                       help="arguments passed to main(argv)")

    lko = subparsers.add_parser(
        "lko", parents=[common], help="compile to a hexadecimal .lko bytecode file"
    )
    lko.add_argument("path", nargs="?", default=argparse.SUPPRESS, help="project root or .lk file")
    lko.add_argument("-o", "--output", help="output .lko path (default: <name>.lko)")
    lko.add_argument("--stdout", action="store_true",
                     help="write the LKO container to stdout")
    lko.add_argument("--release", action="store_true",
                     help="optimisation level 3")

    nestle = subparsers.add_parser(
        "nestle", parents=[common], help="obfuscate a program into a .lko file (Nestle)"
    )
    nestle.add_argument("path", nargs="?", default=argparse.SUPPRESS, help="project root or .lk file")
    nestle.add_argument("-o", "--output", help="output .lko path")
    nestle.add_argument("--key", help="Nestle XOR key (default: project.yml or random)")
    nestle.add_argument("--strip-debug", dest="strip_debug", action="store_true",
                        default=None, help="override nestle.strip_debug to true")
    nestle.add_argument("--no-strip-debug", dest="strip_debug", action="store_false",
                        default=None, help="keep source paths, line tables and local names")
    nestle.add_argument("--mangle", dest="mangle", action="store_true",
                        default=None, help="override nestle.mangle to true")
    nestle.add_argument("--no-mangle", dest="mangle", action="store_false",
                        default=None, help="keep original function names")
    nestle.add_argument("--junk", dest="junk", action="store_true",
                        default=None, help="override nestle.junk to true")
    nestle.add_argument("--no-junk", dest="junk", action="store_false",
                        default=None, help="do not append dead junk functions")
    nestle.add_argument("--encrypt", dest="encrypt", action="store_true",
                        default=None, help="override nestle.encrypt to true")
    nestle.add_argument("--no-encrypt", dest="encrypt", action="store_false",
                        default=None, help="do not encrypt the LKO payload")

    decompile = subparsers.add_parser(
        "decompile", parents=[common], aliases=["flowerlarkin"],
        help="decompile a .lko file (FlowerLarkin)"
    )
    decompile.add_argument("file", help=".lko bytecode file")
    decompile.add_argument("-o", "--output", help="write decompiled text to a file")
    decompile.add_argument("--asm", action="store_true",
                           help="emit the exact bytecode listing instead of pseudo-source")
    decompile.add_argument("--no-restore-names", action="store_true",
                           help="keep Nestle-mangled names")

    lmm = subparsers.add_parser(
        "lmm",
        help="Larkin module manager: install, pack and publish third-party packages",
    )
    lmm.add_argument(
        "lmm_args", nargs=argparse.REMAINDER,
        help="lmm arguments (run `larkin lmm --help`)",
    )

    subparsers.add_parser(
        "repl", parents=[common], help="start the instant-programming environment"
    )

    lsp = subparsers.add_parser(
        "lsp", help="run the language server on stdin/stdout (for editors)"
    )
    lsp.add_argument(
        "--stdio",
        action="store_true",
        help="communicate over stdin/stdout (the only supported transport)",
    )
    return parser


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _arg(args: argparse.Namespace, name: str, default: Any = None) -> Any:
    return getattr(args, name, default)


def _project_default() -> Path:
    """Default ``path`` for project-oriented commands.

    ``LARKIN_PROJECT`` (0.2.5-Snapshot3) points at the user project so the
    toolchain can be started from any working directory. An explicit ``path``
    argument always wins; the environment only replaces the implicit ``.``.
    """
    from . import project

    return project.project_env_root() or Path(".")


def _target(args: argparse.Namespace) -> Path:
    path = Path(_arg(args, "path", _project_default())).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"path not found: {path}")
    return path


def _load_config(target: Path, bag: DiagnosticBag) -> Any:
    """Load the project config for ``target`` (directory or ``.lk`` file)."""
    from . import project

    if target.is_file():
        root = project.find_project(target.parent)
        if root is not None:
            config = project.load_project_for_target(target, bag)
        else:
            # Standalone single-file mode: no project.yml is required for
            # build/run/check on one file (project-root commands still report
            # E0601 for directories without project.yml).
            config = project.default_config(target.parent)
            config.entry = target.resolve()
    else:
        config = project.load_project_for_target(target, bag)
    if os.environ.get("LARKIN_SAFE") == "1":
        try:
            config.incremental.enabled = False
        except AttributeError:  # pragma: no cover - defensive
            pass
    return config


def _make_i18n(cli_lang: str | None, config: Any = None) -> I18n:
    from . import header

    project_lang = getattr(config, "lang", None) if config is not None else None
    header_lang: str | None = None
    if config is not None:
        try:
            entry = Path(getattr(config, "entry", ""))
        except TypeError:  # pragma: no cover - unusual config object
            entry = None
        if entry is not None and entry.is_file():
            header_lang = header.read_context(entry).lang
    try:
        if cli_lang:
            lang = resolve_language(cli_lang, project_lang, None)
        elif header_lang:
            lang = resolve_language(header_lang, project_lang, None)
        else:
            lang = resolve_language(None, project_lang, None)
    except ValueError:
        lang = "en"
    return I18n(lang)


def _report(
    bag: DiagnosticBag,
    renderer: Renderer,
    *,
    warnings_as_errors: bool = False,
) -> bool:
    """Print diagnostics; return True when the build should fail."""
    diagnostics = bag.sorted()
    if diagnostics:
        print(renderer.render_all(diagnostics), file=sys.stderr)
    errors = sum(1 for d in diagnostics if d.effective_severity == "error")
    warnings = sum(1 for d in diagnostics if d.effective_severity == "warning")
    if errors:
        print("", file=sys.stderr)
        print(renderer.footer(diagnostics), file=sys.stderr)
        return True
    if warnings and warnings_as_errors:
        print("", file=sys.stderr)
        print(renderer.footer(diagnostics), file=sys.stderr)
        print("warnings are treated as errors by project.yml "
              "(compiler.warnings_as_errors)", file=sys.stderr)
        return True
    if warnings:
        print(renderer.footer(diagnostics), file=sys.stderr)
    return False


def _internal_error(exc: BaseException) -> int:
    print("error[E9000]: internal compiler error", file=sys.stderr)
    print(f"  {type(exc).__name__}: {exc}", file=sys.stderr)
    print("  please report this with the backtrace below:", file=sys.stderr)
    traceback.print_exc(file=sys.stderr)
    return 3


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _cmd_build(args: argparse.Namespace) -> int:
    from . import build as build_mod

    target = _target(args)
    bag = DiagnosticBag()
    try:
        config = _load_config(target, bag)
    except Exception:  # noqa: BLE001 - project loader should not raise
        return _internal_error(sys.exc_info()[1])
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    bag.diagnostics.clear()
    if _arg(args, "release"):
        config.compiler.optimization = 3
    result = build_mod.build_project(
        config,
        bag,
        do_codegen=True,
        verbose=bool(_arg(args, "verbose")),
        require_main=True,
        target_override=_arg(args, "target"),
    )
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    if not result.ok or result.bundle is None:
        return 1
    emit_lko = _arg(args, "emit_lko")
    if emit_lko:
        from .lko import write_lko

        try:
            lko_path = write_lko(emit_lko, result.bundle, compiler=__version__)
        except OSError as error:
            print(f"error: cannot write LKO file: {error}", file=sys.stderr)
            return 1
        print(f"wrote {lko_path} (LKO bytecode, hexadecimal)")
    output = build_mod.package_program(result.bundle, config, __version__)
    kind = (
        "ELF executable"
        if config.compiler.target == "elf"
        else "executable"
        if config.compiler.target == "native"
        else "bytecode bundle"
    )
    print(f"built {output} ({kind}, target={config.compiler.target})")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    from . import build as build_mod

    target = _target(args)
    if _is_lko_target(target):
        return _run_lko(target, args)
    bag = DiagnosticBag()
    config = _load_config(target, bag)
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    bag.diagnostics.clear()
    if _arg(args, "release"):
        config.compiler.optimization = 3
    result = build_mod.build_project(
        config,
        bag,
        do_codegen=True,
        verbose=bool(_arg(args, "verbose")),
        require_main=True,
        target_override=_arg(args, "target"),
    )
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    if not result.ok or result.bundle is None:
        return 1
    program_args = list(getattr(args, "argv", []) or [])
    if program_args and program_args[0] == "--":
        program_args = program_args[1:]
    return build_mod.run_program(result.bundle, bag, i18n, argv=program_args)


def _cmd_debug(args: argparse.Namespace) -> int:
    from . import build as build_mod
    from .debugger import Debugger, DebuggerQuit
    from .vm import LarkinRuntimeError, LarkinThrown

    target = _target(args)
    if _is_lko_target(target):
        return _debug_lko(target, args)
    bag = DiagnosticBag()
    config = _load_config(target, bag)
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    bag.diagnostics.clear()
    if _arg(args, "release"):
        config.compiler.optimization = 3
    result = build_mod.build_project(
        config,
        bag,
        do_codegen=True,
        verbose=bool(_arg(args, "verbose")),
        require_main=True,
        target_override=_arg(args, "target"),
    )
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    if not result.ok or result.bundle is None:
        return 1
    program_args = list(getattr(args, "argv", []) or [])
    if program_args and program_args[0] == "--":
        program_args = program_args[1:]
    try:
        return Debugger(result.bundle, program_args,
                        color=_arg(args, "color", ColorMode.AUTO)).run()
    except DebuggerQuit:
        return 0
    except LarkinThrown as error:
        print(build_mod.render_custom_error(error, i18n), file=sys.stderr)
        return 0 if error.error.kind == "W" else 1
    except LarkinRuntimeError as error:
        print(error.render(renderer), file=sys.stderr)
        return 1


def _is_lko_target(target: Path) -> bool:
    if not target.is_file():
        return False
    if target.suffix.lower() == ".lko":
        return True
    try:
        with target.open("r", encoding="utf-8", errors="replace") as stream:
            return stream.readline().strip() == "LKO1"
    except OSError:
        return False


def _program_args(args: argparse.Namespace) -> list[str]:
    values = list(getattr(args, "argv", []) or [])
    if values and values[0] == "--":
        values = values[1:]
    return values


def _run_lko(target: Path, args: argparse.Namespace) -> int:
    from . import build as build_mod
    from .diag import DiagnosticBag
    from .i18n import I18n
    from .lko import LkoError, load_lko

    try:
        bundle = load_lko(target)
    except LkoError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    i18n = _make_i18n(_arg(args, "lang"))
    return build_mod.run_program(
        bundle, DiagnosticBag(), i18n, argv=_program_args(args)
    )


def _debug_lko(target: Path, args: argparse.Namespace) -> int:
    from . import build as build_mod
    from .debugger import Debugger, DebuggerQuit
    from .diag import DiagnosticBag
    from .i18n import I18n
    from .lko import LkoError, load_lko
    from .vm import LarkinRuntimeError, LarkinThrown

    try:
        bundle = load_lko(target)
    except LkoError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    i18n = _make_i18n(_arg(args, "lang"))
    try:
        return Debugger(bundle, _program_args(args),
                        color=_arg(args, "color", ColorMode.AUTO)).run()
    except DebuggerQuit:
        return 0
    except LarkinThrown as error:
        print(build_mod.render_custom_error(error, i18n), file=sys.stderr)
        return 0 if error.error.kind == "W" else 1
    except LarkinRuntimeError as error:
        print(error.render(Renderer(i18n)), file=sys.stderr)
        return 1


def _artifact_bundle(
    args: argparse.Namespace,
) -> tuple[dict[str, Any] | None, Any]:
    """Compile the project selected by ``args.path`` for an lko artifact.

    Returns ``(bundle, config)``; both are ``None`` when compilation failed.
    """
    from . import build as build_mod

    target = _target(args)
    bag = DiagnosticBag()
    config = _load_config(target, bag)
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return None, None
    bag.diagnostics.clear()
    if _arg(args, "release"):
        config.compiler.optimization = 3
    result = build_mod.build_project(
        config, bag, do_codegen=True, require_main=True, target_override="vm"
    )
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return None, None
    if not result.ok or result.bundle is None:
        return None, None
    return result.bundle, config


def _default_lko_path(target: Path) -> Path:
    if target.is_dir():
        return target / f"{target.name}.lko"
    return target.with_suffix(".lko")


def _cmd_lko(args: argparse.Namespace) -> int:
    from .lko import encode_bundle

    bundle, _config = _artifact_bundle(args)
    if bundle is None:
        return 1
    text = encode_bundle(bundle, compiler=__version__)
    if _arg(args, "stdout"):
        sys.stdout.write(text)
        return 0
    target = _target(args)
    output = Path(_arg(args, "output") or _default_lko_path(target))
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    except OSError as error:
        print(f"error: cannot write LKO file: {error}", file=sys.stderr)
        return 1
    print(f"wrote {output} (LKO hexadecimal bytecode, {len(text)} bytes)")
    return 0


def _cmd_nestle(args: argparse.Namespace) -> int:
    from .lko import encode_bundle
    from .nestle import nestle_bundle

    bundle, config = _artifact_bundle(args)
    if bundle is None or config is None:
        return 1
    rules = config.nestle
    strip_debug = (
        rules.strip_debug if _arg(args, "strip_debug") is None
        else bool(_arg(args, "strip_debug"))
    )
    mangle = (
        rules.mangle if _arg(args, "mangle") is None
        else bool(_arg(args, "mangle"))
    )
    junk = rules.junk if _arg(args, "junk") is None else bool(_arg(args, "junk"))
    encrypt = (
        rules.encrypt if _arg(args, "encrypt") is None
        else bool(_arg(args, "encrypt"))
    )
    key = _arg(args, "key") or rules.key
    obfuscated, symbols = nestle_bundle(
        bundle,
        strip_debug=strip_debug,
        mangle=mangle,
        junk=junk,
        junk_count=rules.junk_count,
    )
    text = encode_bundle(
        obfuscated,
        nestle=encrypt,
        key=key or None,
        strip_debug=strip_debug,
        mangle=mangle,
        symbols=symbols,
        compiler=__version__,
    )
    target = _target(args)
    if _arg(args, "output"):
        output = Path(_arg(args, "output"))
    elif rules.output:
        configured = Path(rules.output).expanduser()
        output = configured if configured.is_absolute() else config.root / configured
    else:
        output = _default_lko_path(target).with_name(
            _default_lko_path(target).stem + ".nestle.lko"
        )
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    except OSError as error:
        print(f"error: cannot write Nestle file: {error}", file=sys.stderr)
        return 1
    print(
        f"wrote {output} (Nestle LKO, {len(text)} bytes, "
        f"{len(symbols)} mangled/junk symbol(s))"
    )
    return 0


def _cmd_decompile(args: argparse.Namespace) -> int:
    from .decompiler import decompile_bundle
    from .lko import LkoError, parse_lko

    try:
        bundle, header = parse_lko(args.file)
    except LkoError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    symbols = None if _arg(args, "no_restore_names") else header.get("symbols")
    text = decompile_bundle(
        bundle,
        symbols=symbols,
        assembly=bool(_arg(args, "asm")),
        source_name=str(args.file),
    )
    output = _arg(args, "output")
    if output:
        try:
            Path(output).write_text(text, encoding="utf-8")
        except OSError as error:
            print(f"error: cannot write decompiled output: {error}", file=sys.stderr)
            return 1
        print(f"wrote {output} (FlowerLarkin output)")
    else:
        sys.stdout.write(text)
    return 0


def _cmd_lmm(args: argparse.Namespace) -> int:
    from . import lmm

    rest = list(getattr(args, "lmm_args", []) or [])
    return lmm.main(
        rest,
        lang=_arg(args, "lang"),
        color=_arg(args, "color"),
    )


def _cmd_lsp(args: argparse.Namespace) -> int:
    from .lsp import main as lsp_main

    return lsp_main([])


def _cmd_repl(args: argparse.Namespace) -> int:
    from .i18n import resolve_language
    from .repl import run_repl

    lang = _arg(args, "lang") or resolve_language()
    level = getattr(args, "contract_level", None) or "enforce"
    os.environ["LARKIN_CONTRACT_LEVEL"] = level
    return run_repl(lang=lang, contract_level=level)


def _cmd_check(args: argparse.Namespace) -> int:
    from . import build as build_mod

    target = _target(args)
    bag = DiagnosticBag()
    config = _load_config(target, bag)
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    bag.diagnostics.clear()
    result = build_mod.build_project(
        config,
        bag,
        do_codegen=False,
        verbose=bool(_arg(args, "verbose")),
        require_main=target.is_dir(),
    )
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    if not result.ok:
        return 1
    count = len(result.loaded.order) if result.loaded else 0
    print(f"check passed: {count} module(s)")
    return 0


def _cmd_test(args: argparse.Namespace) -> int:
    from . import build as build_mod

    explicit = _arg(args, "path", None)
    target = _target(args) if explicit else Path(_project_default())
    bag = DiagnosticBag()
    config = _load_config(target, bag)
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    bag.diagnostics.clear()
    targets = [_target(args)] if explicit else None
    return build_mod.run_tests(
        config, bag, i18n,
        verbose=bool(_arg(args, "verbose")),
        targets=targets,
    )


def _cmd_fmt(args: argparse.Namespace) -> int:
    from . import fmt as fmt_mod
    from . import project as project_mod

    raw_targets = _arg(args, "path", None) or [_project_default()]
    if isinstance(raw_targets, str):
        raw_targets = [raw_targets]
    targets = [Path(item).expanduser() for item in raw_targets]
    bag = DiagnosticBag()
    from . import project as project_mod

    missing = [target for target in targets if not target.exists()]
    if missing:
        for target in missing:
            print(f"error: path not found: {target}", file=sys.stderr)
        return 1
    dir_targets = [target for target in targets if target.is_dir()]
    anchor = dir_targets[0] if dir_targets else targets[0].parent
    root = project_mod.find_project(anchor)
    config = (
        project_mod.load_project(root, bag)
        if root is not None
        else project_mod.default_config(anchor)
    )
    i18n = _make_i18n(_arg(args, "lang"), config)
    renderer = Renderer(i18n, _arg(args, "color", ColorMode.AUTO))
    options = config.format
    files: list[Path] = []
    for target in targets:
        if target.is_file():
            files.append(target)
        else:
            files.extend(
                path
                for path in sorted(target.rglob("*.lk"))
                if ".larkin-cache" not in path.parts
                and ".larkin-venv" not in path.parts
                and "build" not in path.parts
                and ".git" not in path.parts
            )
    changed: list[Path] = []
    lexical_errors = False
    for path in files:
        try:
            source_text = path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {path}: {exc}", file=sys.stderr)
            lexical_errors = True
            continue
        lex_bag = DiagnosticBag()
        from .lexer import tokenize

        tokenize(source_text, str(path), lex_bag)
        if lex_bag.has_errors:
            if _report(lex_bag, renderer):
                lexical_errors = True
                continue
        result = fmt_mod.format_file(
            path,
            options,
            write=not _arg(args, "check") and not _arg(args, "stdout"),
        )
        if _arg(args, "stdout"):
            sys.stdout.write(result.text)
            if not result.text.endswith("\n"):
                sys.stdout.write("\n")
        elif result.changed:
            changed.append(path)
    if _report(bag, renderer) or lexical_errors:
        return 1
    if _arg(args, "check"):
        if changed:
            for path in changed:
                print(f"would reformat {path}", file=sys.stderr)
            print(f"{len(changed)} file(s) need formatting", file=sys.stderr)
            return 1
        print(f"format check passed ({len(files)} file(s))")
        return 0
    if not _arg(args, "stdout"):
        for path in changed:
            print(f"formatted {path}")
    return 0


def _cmd_task(args: argparse.Namespace) -> int:
    """Run (or list) a named command from the ``task:`` section of the config."""
    from . import project

    bag = DiagnosticBag()
    root = project.find_project(_project_default())
    if root is None:
        print("error: no project config found in this directory or its parents",
              file=sys.stderr)
        return 1
    config = project.load_project(root, bag)
    renderer = Renderer(_make_i18n(_arg(args, "lang"), config),
                        _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    name = _arg(args, "name")
    tasks = config.tasks
    if _arg(args, "list") or not name:
        if not tasks:
            print("no tasks declared in the project config")
            return 0
        print("Available tasks:")
        for task_name in sorted(tasks):
            description = tasks[task_name].description
            suffix = f"  # {description}" if description else ""
            print(f"  {task_name}{suffix}")
        return 0
    task = tasks.get(name)
    if task is None:
        available = ", ".join(sorted(tasks)) if tasks else "none"
        print(f"error: unknown task '{name}' (available: {available})",
              file=sys.stderr)
        return 1
    extra = list(getattr(args, "args", []) or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    command = task.command
    if extra:
        command += " " + " ".join(shlex.quote(part) for part in extra)
    completed = subprocess.run(command, shell=True, cwd=str(config.root),
                               check=False)
    return int(completed.returncode)


def _cmd_doc(args: argparse.Namespace) -> int:
    """Create the documentation links described by ``larkin doc``."""
    import json

    from . import doclinks, project

    target = _target(args)
    root = project.find_project(target.parent if target.is_file() else target)
    if root is None:
        print("error: no project config found", file=sys.stderr)
        return 1
    bag = DiagnosticBag()
    config = project.load_project(root, bag)
    renderer = Renderer(_make_i18n(_arg(args, "lang"), config),
                        _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    check = bool(_arg(args, "check"))
    try:
        plan = doclinks.link_documentation(
            config,
            force=bool(_arg(args, "force")),
            check_only=check,
        )
    except doclinks.DocLinkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if _arg(args, "json"):
        print(json.dumps([item.as_dict() for item in plan], indent=2))
    else:
        for item in plan:
            print(f"{item.status}: {item.link} -> {item.source}")
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    """Inspect, validate or convert the effective Larkin project config."""
    import json

    from . import config_dsl, project

    target = Path(_arg(args, "path", _project_default())).expanduser()
    try:
        is_file = target.is_file()
    except OSError:  # pragma: no cover - defensive
        is_file = False
    root = project.find_project(target.parent if is_file else target.resolve())
    if root is None:
        print("error: no project config found", file=sys.stderr)
        return 1
    bag = DiagnosticBag()
    config = project.load_project(root, bag)
    renderer = Renderer(_make_i18n(_arg(args, "lang"), config),
                        _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer,
               warnings_as_errors=config.compiler.warnings_as_errors):
        return 1
    if _arg(args, "check"):
        name = config.config_path.name if config.config_path else "project.yml"
        print(f"config ok: {config.name} ({name})")
    else:
        data = config.raw if isinstance(config.raw, dict) else {}
        if _arg(args, "json"):
            print(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True))
        else:
            print(config_dsl.lkc_to_yaml(data), end="")
    emit = _arg(args, "emit")
    if emit:
        out = Path(emit).expanduser()
        data = config.raw if isinstance(config.raw, dict) else {}
        out.write_text(config_dsl.lkc_to_yaml(data), encoding="utf-8")
        print(f"wrote {out}", file=sys.stderr)
    return 0


def _cmd_new(args: argparse.Namespace) -> int:
    from . import project as project_mod

    name = args.name.strip()
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        print(f"error: invalid project name: {args.name!r}", file=sys.stderr)
        return 2
    parent = Path(_arg(args, "dir", ".")).expanduser().resolve()
    root = (parent / name).resolve()
    if root.exists() and (root / "project.yml").exists():
        print(f"error: project already exists: {root}", file=sys.stderr)
        return 1
    root.mkdir(parents=True, exist_ok=True)
    config_path = project_mod.write_default_project(root)
    print(f"created Larkin project {root}")
    print(f"  {config_path}")
    print("  next: larkin run .")
    return 0


def _cmd_dump_tokens(args: argparse.Namespace) -> int:
    from .lexer import tokenize

    path = Path(args.file)
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    bag = DiagnosticBag()
    tokens = tokenize(source, str(path), bag)
    renderer = Renderer(_make_i18n(_arg(args, "lang")),
                        _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer):
        return 1
    print(f"{'KIND':<12} {'SPAN':<16} {'VALUE':<24} TEXT")
    for token in tokens:
        if token.kind == "NEWLINE":
            continue
        location = f"{token.span.start_line}:{token.span.start_col}"
        value = "" if token.value is None else repr(token.value)
        text = token.text.replace("\n", "\\n")
        print(f"{token.kind:<12} {location:<16} {value:<24} {text}")
    return 0


def _cmd_dump_ast(args: argparse.Namespace) -> int:
    from . import astdump
    from .parser import parse_source

    path = Path(args.file)
    try:
        source = path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 1
    bag = DiagnosticBag()
    module = parse_source(source, str(path), path.stem, bag)
    renderer = Renderer(_make_i18n(_arg(args, "lang")),
                        _arg(args, "color", ColorMode.AUTO))
    if _report(bag, renderer):
        return 1
    print(astdump.dump_ast_json(module))
    return 0


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

_COMMANDS = {
    "build": _cmd_build,
    "run": _cmd_run,
    "check": _cmd_check,
    "lsp": _cmd_lsp,
    "repl": _cmd_repl,
    "lmm": _cmd_lmm,
    "debug": _cmd_debug,
    "lko": _cmd_lko,
    "nestle": _cmd_nestle,
    "decompile": _cmd_decompile,
    "flowerlarkin": _cmd_decompile,
    "fmt": _cmd_fmt,
    "test": _cmd_test,
    "new": _cmd_new,
    "dump-tokens": _cmd_dump_tokens,
    "dump-ast": _cmd_dump_ast,
    "task": _cmd_task,
    "config": _cmd_config,
    "doc": _cmd_doc,
}


def _install_watchdog() -> None:
    """Dump a Python stack trace if ``LARKIN_WATCHDOG`` seconds pass.

    This turns an unexplained hang into actionable evidence without changing
    normal behaviour; set e.g. ``LARKIN_WATCHDOG=10``.  ``SIGUSR1`` also dumps
    the current stack at any time when faulthandler is available.
    """
    raw = os.environ.get("LARKIN_WATCHDOG")
    if not raw:
        return
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 10.0
    if seconds <= 0:
        return
    faulthandler.enable()
    faulthandler.dump_traceback_later(seconds, repeat=True)
    for name in ("SIGUSR1", "SIGUSR2"):
        number = getattr(signal, name, None)
        if number is None:
            continue
        try:
            faulthandler.register(number, all_threads=True)
        except (RuntimeError, OSError):  # pragma: no cover - platform specific
            pass


def _max_rss_kb() -> int | None:
    try:
        import resource

        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    except Exception:  # pragma: no cover - platform specific
        return None


def _langdebug_startup(command: str | None) -> None:
    """Log environment and compiler facts at the start of a subcommand."""
    langdebug.log(
        "startup",
        command=command,
        pid=os.getpid(),
        version=__version__,
        python=platform.python_version(),
        implementation=platform.python_implementation(),
        platform=sys.platform,
        machine=platform.machine(),
        cwd=os.getcwd(),
        executable=sys.executable,
        argv=sys.argv[1:],
        elf_arch=os.environ.get("LARKIN_ELF_ARCH"),
        maxrss_kb=_max_rss_kb(),
    )
    # A stack dump every few seconds is the fastest way to identify a compiler
    # hang.  Explicit LARKIN_WATCHDOG still overrides this; LSP is excluded
    # because it is intentionally a long-lived idle server.
    if command != "lsp" and not os.environ.get("LARKIN_WATCHDOG"):
        try:
            faulthandler.enable()
            faulthandler.dump_traceback_later(5.0, repeat=True)
        except Exception:  # pragma: no cover - platform specific
            pass


def _lmm_argv(raw_argv: list[str]):
    """Recognise ``larkin [--lang X] [--color Y] lmm ...`` before argparse.

    ``lmm`` has its own argument parser and must receive its full argument list
    verbatim (including ``--help`` and options that overlap with larkin's), so
    the subcommand is dispatched directly.  Returns ``(args, lang, color)`` or
    ``None`` when the command is not ``lmm``.
    """
    index = 0
    lang: str | None = None
    color: str | None = None
    length = len(raw_argv)
    while index < length:
        token = raw_argv[index]
        if token == "--lang":
            if index + 1 >= length:
                return None
            lang = raw_argv[index + 1]
            index += 2
            continue
        if token.startswith("--lang="):
            lang = token.split("=", 1)[1]
            index += 1
            continue
        if token == "--color":
            if index + 1 >= length:
                return None
            color = raw_argv[index + 1]
            index += 2
            continue
        if token.startswith("--color="):
            color = token.split("=", 1)[1]
            index += 1
            continue
        break
    if index < length and raw_argv[index] == "lmm":
        return raw_argv[index + 1 :], lang, color
    return None


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Hidden flag: stripped before argparse so it works for every subcommand
    # (before or after the command) and never appears in ``-h`` output.
    cleaned_argv, debug_enabled = langdebug.command_line(raw_argv)
    langdebug.set_langdebug(debug_enabled)
    _install_watchdog()
    parser = build_parser()
    lmm_call = _lmm_argv(cleaned_argv)
    if lmm_call is not None:
        rest, lang, color = lmm_call
        args = argparse.Namespace(command="lmm", lmm_args=rest)
        if lang:
            setattr(args, "lang", lang)
        if color:
            setattr(args, "color", color)
    else:
        args = parser.parse_args(cleaned_argv)
    level = getattr(args, "contract_level", None)
    if level is not None:
        os.environ["LARKIN_CONTRACT_LEVEL"] = level
    command = getattr(args, "command", None)
    if not command:
        parser.print_help()
        return 0
    handler = _COMMANDS.get(command)
    if handler is None:  # pragma: no cover - argparse guards this
        parser.print_help()
        return 2
    if langdebug.is_enabled():
        _langdebug_startup(command)
    started = time.monotonic()
    langdebug.log("dispatch", command=command)
    try:
        code = handler(args)
        langdebug.log(
            "done",
            command=command,
            exit=code,
            elapsed_ms=f"{(time.monotonic() - started) * 1000.0:.1f}",
            maxrss_kb=_max_rss_kb(),
        )
        return code
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print("interrupted", file=sys.stderr)
        return 130
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - top-level guard
        langdebug.log(
            "exception",
            command=command,
            type=type(exc).__name__,
            message=str(exc),
        )
        return _internal_error(exc)
    finally:
        try:
            faulthandler.cancel_dump_traceback_later()
        except Exception:  # pragma: no cover - defensive
            pass


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

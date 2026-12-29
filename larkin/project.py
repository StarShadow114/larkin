"""The ``project.yml`` model, loader and validator (specification section 7).

The module provides the configuration dataclasses, the defaults documented in
``docs/{en,zh}/project-config.md``, project discovery and validation.  All
paths stored on :class:`ProjectConfig` are absolute: ``root``, ``entry``,
``output`` and every :attr:`Dependency.path`.

Diagnostics
-----------
Every diagnostic is appended through :meth:`DiagnosticBag.add`; the message
tables in ``messages/`` own the user-visible text.  This module fixes the
following argument names:

========  ===========================================================
Code      Arguments
========  ===========================================================
E0601     ``path`` -- the missing ``project.yml`` path
E0602     ``path``, ``expected``, ``actual`` (and ``value``) -- YAML path
          and type names (``string``, ``integer``, ``boolean``, ``float``,
          ``sequence``, ``mapping``, ``null``)
E0603     ``path``, ``value``, ``expected`` -- YAML path of the field,
          the offending value and a human readable expectation
E0604     ``path`` -- absolute path of the missing entry file
E0605     ``path``, ``value``, ``expected`` -- YAML path (e.g. ``output``)
E0611     ``message``, ``line``, ``col``, ``path`` -- from ``YamlError``
W0601     ``path`` -- YAML path of the unknown key
========  ===========================================================
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config_dsl
from .diag import DiagnosticBag
from .span import Span, synthetic_span
from .yamlparse import YamlError, dump_scalar, parse_yaml

__all__ = [
    "CONFIG_FILENAME",
    "CONFIG_SCRIPT_NAME",
    "LKC_SUFFIXES",
    "DEFAULT_ENTRY",
    "DEFAULT_VERSION",
    "SUPPORTED_LANGS",
    "SUPPORTED_TARGETS",
    "CompilerOptions",
    "IncrementalOptions",
    "FormatOptions",
    "TestOptions",
    "Dependency",
    "PackageSpec",
    "LmmOptions",
    "ProjectConfig",
    "Task",
    "find_project",
    "locate_config",
    "default_config",
    "load_project",
    "load_project_for_target",
    "write_default_project",
]

CONFIG_FILENAME = "project.yml"
CONFIG_SCRIPT_NAME = config_dsl.CONFIG_SCRIPT_NAME
LKC_SUFFIXES = config_dsl.LKC_SUFFIXES
DEFAULT_ENTRY = "src/main.lk"
DEFAULT_VERSION = "0.2.5"
DEFAULT_LANG = "en"
DEFAULT_CACHE_DIR = ".larkin-cache"
DEFAULT_TEST_DIR = "tests"
DEFAULT_TEST_PATTERN = "*_test.lk"
DEFAULT_LMM_REGISTRY = (
    "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main"
)
DEFAULT_LMM_VENV = ".larkin-venv"
DEFAULT_LMM_TIMEOUT = 20.0

SUPPORTED_LANGS: tuple[str, ...] = ("en", "zh")
SUPPORTED_TARGETS: tuple[str, ...] = ("vm", "native", "elf")

_MIN_OPTIMIZATION = 0
_MAX_OPTIMIZATION = 3
_MIN_FORMAT_INDENT = 1
_MAX_FORMAT_INDENT = 8
_DEFAULT_LOCK_TIMEOUT_MS = 5000
_DEFAULT_MAX_WIDTH = 100

_MISSING = object()


# ---------------------------------------------------------------------------
# Configuration dataclasses
# ---------------------------------------------------------------------------


@dataclass
class CompilerOptions:
    """Code generation settings (``compiler:`` section)."""

    optimization: int = 2
    debug_info: bool = True
    warnings_as_errors: bool = False
    target: str = "vm"


@dataclass
class IncrementalOptions:
    """Incremental build settings (``incremental:`` section)."""

    enabled: bool = True
    cache_dir: str = DEFAULT_CACHE_DIR
    lock_timeout_ms: int = _DEFAULT_LOCK_TIMEOUT_MS


@dataclass
class FormatOptions:
    """Formatter settings (``format:`` section)."""

    indent: int = 4
    max_width: int = _DEFAULT_MAX_WIDTH
    trailing_comma: bool = True


@dataclass
class TestOptions:
    """Test discovery settings (``test:`` section)."""

    dir: str = DEFAULT_TEST_DIR
    pattern: str = DEFAULT_TEST_PATTERN


@dataclass
class NestleOptions:
    """Obfuscation rules for :command:`larkin nestle` (``nestle:`` section)."""

    output: str = ""
    key: str = ""
    encrypt: bool = True
    strip_debug: bool = True
    mangle: bool = True
    junk: bool = True
    junk_count: int = 1


@dataclass
class BareOptions:
    """Bare-metal target settings (``bare:`` section).

    ``target`` names the AOT bare-metal image target, ``qemu`` is the QEMU
    command with an ``{elf}`` placeholder, ``serial`` records the output
    device and ``stdlib`` names the bare-metal standard library (``osdev``).
    Kept in lockstep with the C++ line's ``project.cpp`` reader and
    ``spec/config-schema.yml``.
    """

    target: str = "bare-amd64"
    qemu: str = ""
    serial: str = "com1"
    framebuffer: str = ""
    stdlib: str = ""


@dataclass
class Dependency:
    """One entry of the ``dependencies:`` map.

    Exactly one of :attr:`git` and :attr:`path` is set.  ``git`` dependencies
    always carry a ``tag``; ``path`` dependencies store an absolute path.
    """

    name: str
    git: str | None = None
    tag: str | None = None
    path: Path | None = None


@dataclass
class PackageSpec:
    """One third-party package declared under ``packages:``.

    ``version`` is a requirement string: an exact version such as ``1.0.0`` or
    ``*``/``latest`` for the newest version in the registry.  ``registry``
    optionally overrides the project-level registry for this package.
    """

    name: str
    version: str = "*"
    registry: str | None = None


@dataclass
class LmmOptions:
    """Package-manager settings (``lmm:`` section)."""

    registry: str = DEFAULT_LMM_REGISTRY
    venv: str = DEFAULT_LMM_VENV
    timeout: float = DEFAULT_LMM_TIMEOUT


@dataclass
class Task:
    """One named command from the ``task:`` section of ``project.yml``.

    ``command`` is a shell command executed from the project root by
    ``larkin task <name>``; ``description`` is optional human-readable text
    shown by ``larkin task --list``.
    """

    name: str
    command: str
    description: str = ""


@dataclass
class ProjectConfig:
    """A fully loaded, validated project configuration."""

    root: Path
    config_path: Path | None
    name: str
    version: str
    authors: list[str]
    description: str
    lang: str
    entry: Path
    output: Path
    compiler: CompilerOptions
    dependencies: dict[str, Dependency]
    incremental: IncrementalOptions
    format: FormatOptions
    test: TestOptions
    nestle: NestleOptions = field(default_factory=NestleOptions)
    bare: BareOptions = field(default_factory=BareOptions)
    packages: dict[str, PackageSpec] = field(default_factory=dict)
    lmm: LmmOptions = field(default_factory=LmmOptions)
    tasks: dict[str, Task] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    #: Additional module search roots (used by ``larkin test`` so test files
    #: can import the project's own modules).
    extra_source_roots: list[Path] = field(default_factory=list)

    @property
    def has_dependencies(self) -> bool:
        """``True`` when the project declares at least one dependency."""
        return bool(self.dependencies)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def _abs(path: Path | str) -> Path:
    """Return an absolute, normalised :class:`Path` without touching the disk."""
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _resolved(root: Path, raw: str) -> Path:
    """Resolve a configuration path value against ``root``."""
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        return _abs(candidate)
    return _abs(root / candidate)


def _within(root: Path, candidate: Path) -> bool:
    """``True`` when ``candidate`` is ``root`` or lives below it."""
    root_text = os.path.normcase(os.path.normpath(os.fspath(root)))
    candidate_text = os.path.normcase(os.path.normpath(os.fspath(candidate)))
    if candidate_text == root_text:
        return True
    prefix = root_text if root_text.endswith(os.sep) else root_text + os.sep
    return candidate_text.startswith(prefix)


def _type_name(value: Any) -> str:
    """Return the configuration-facing name of a Python value's type."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "float"
    if isinstance(value, list):
        return "sequence"
    if isinstance(value, dict):
        return "mapping"
    return type(value).__name__


def _span_at(source: str, file: str, line: int, col: int) -> Span:
    """Build a zero-width :class:`Span` for ``line``/``col`` in ``source``."""
    safe_line = max(1, int(line))
    safe_col = max(1, int(col))
    raw_lines = source.splitlines(keepends=True)
    if raw_lines and safe_line > len(raw_lines):
        safe_line = len(raw_lines)
        raw_lines = source.splitlines(keepends=True)
    offset = 0
    if raw_lines:
        for index in range(min(safe_line - 1, len(raw_lines))):
            offset += len(raw_lines[index])
        line_text = raw_lines[safe_line - 1] if safe_line <= len(raw_lines) else ""
        max_col = len(line_text.rstrip("\r\n")) + 1
        safe_col = min(safe_col, max(1, max_col))
    offset = min(offset + safe_col - 1, len(source))
    return Span(file, safe_line, safe_col, safe_line, safe_col, offset, offset)


# ---------------------------------------------------------------------------
# Environment-selected locations (0.2.5-Snapshot3)
# ---------------------------------------------------------------------------

#: Root of the Larkin toolchain checkout (the compiler repository). The
#: ``bin/larkin`` and ``bin/lmm`` launchers read it instead of assuming a fixed
#: ``~/codes/larkin`` path.
TOOLCHAIN_ENV = "LARKIN_ROOT"
#: Root of the *user* project. Used as the default ``path`` for CLI commands so
#: starting the toolchain no longer depends on the current working directory.
PROJECT_ENV = "LARKIN_PROJECT"


def _env_path(name: str) -> Path | None:
    raw = os.environ.get(name)
    if not raw or not raw.strip():
        return None
    return _abs(Path(raw.strip()).expanduser())


def toolchain_root() -> Path | None:
    """Directory selected by ``LARKIN_ROOT`` (validated as a directory)."""
    candidate = _env_path(TOOLCHAIN_ENV)
    if candidate is None:
        return None
    try:
        return candidate if candidate.is_dir() else None
    except OSError:  # pragma: no cover - defensive
        return None


def project_env_root() -> Path | None:
    """Directory or config file selected by ``LARKIN_PROJECT``.

    ``None`` means the caller should keep its normal ``.`` / cwd default.
    Invalid values are ignored rather than turning a normal invocation into a
    hard failure; a command that needs a real project will report its usual
    "path not found" error.
    """
    candidate = _env_path(PROJECT_ENV)
    if candidate is None:
        return None
    try:
        if candidate.is_dir() or candidate.is_file():
            return candidate
    except OSError:  # pragma: no cover - defensive
        pass
    return None


# ---------------------------------------------------------------------------
# Project discovery
# ---------------------------------------------------------------------------


def find_project(start: Path) -> Path | None:
    """Walk upwards from ``start`` and return the directory with a config file.

    ``project.yml`` has priority; otherwise ``.config.lks``, ``*.lkc`` or
    ``*.lkconfig`` (the 0.2.5 config DSL) marks the root.  ``start`` may be a
    directory or a file (its parent directory is used).
    """
    path = _abs(Path(start))
    try:
        if path.is_file():
            path = path.parent
    except OSError:  # pragma: no cover - defensive against broken symlinks
        return None
    while True:
        try:
            if config_dsl.find_config_file(path) is not None:
                return path
        except OSError:  # pragma: no cover - defensive
            return None
        parent = path.parent
        if parent == path:
            return None
        path = parent


def locate_config(target: Path) -> Path | None:
    """Return the config file that governs ``target``, if any."""
    path = _abs(Path(target))
    try:
        is_file = path.is_file()
    except OSError:  # pragma: no cover - defensive
        is_file = False
    root = find_project(path.parent if is_file else path)
    if root is None:
        return None
    return config_dsl.find_config_file(root)


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------


def default_config(root: Path) -> ProjectConfig:
    """Return the documented defaults for a project rooted at ``root``."""
    absolute_root = _abs(Path(root))
    name = absolute_root.name or "project"
    return ProjectConfig(
        root=absolute_root,
        config_path=None,
        name=name,
        version=DEFAULT_VERSION,
        authors=[],
        description="",
        lang=DEFAULT_LANG,
        entry=_abs(absolute_root / DEFAULT_ENTRY),
        output=_abs(absolute_root / "build" / name),
        compiler=CompilerOptions(),
        dependencies={},
        incremental=IncrementalOptions(),
        format=FormatOptions(),
        test=TestOptions(),
        nestle=NestleOptions(),
        packages={},
        lmm=LmmOptions(),
        tasks={},
        raw={},
    )


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

_TOP_LEVEL_KEYS = frozenset(
    {
        "name",
        "version",
        "authors",
        "description",
        "lang",
        "entry",
        "output",
        "compiler",
        "dependencies",
        "incremental",
        "format",
        "test",
        "nestle",
        "packages",
        "lmm",
        "task",
        "bare",
    }
)
_COMPILER_KEYS = frozenset(
    {"optimization", "debug_info", "warnings_as_errors", "target"}
)
_INCREMENTAL_KEYS = frozenset({"enabled", "cache_dir", "lock_timeout_ms"})
_FORMAT_KEYS = frozenset({"indent", "max_width", "trailing_comma"})
_TEST_KEYS = frozenset({"dir", "pattern"})
_NESTLE_KEYS = frozenset(
    {"output", "key", "encrypt", "strip_debug", "mangle", "junk", "junk_count"}
)
_DEPENDENCY_KEYS = frozenset({"git", "tag", "path"})
_PACKAGE_KEYS = frozenset({"version", "registry"})
_LMM_KEYS = frozenset({"registry", "venv", "timeout"})
_BARE_KEYS = frozenset(
    {"target", "qemu", "serial", "framebuffer", "stdlib"}
)
_TASK_KEYS = frozenset({"command", "description"})
_PACKAGE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_TASK_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


class _ConfigValidator:
    """Validate the parsed YAML tree and build a :class:`ProjectConfig`."""

    def __init__(
        self, raw: dict[str, Any], source: str, file: str, bag: DiagnosticBag
    ) -> None:
        self.raw = raw
        self.source = source
        self.file = file
        self.bag = bag
        self._lines: list[str] | None = None

    # -- spans ---------------------------------------------------------
    def _locate(self, yaml_path: str) -> tuple[int, int]:
        if self._lines is None:
            self._lines = self.source.splitlines()
        components = yaml_path.split(".")
        key = re.sub(r"\[.*?\]$", "", components[-1])
        depth = max(0, len(components) - 1)
        target_indent = 2 * depth
        pattern = re.compile(
            r"^ *(" + re.escape(key) + r"|[\"']" + re.escape(key) + r"[\"'])\s*:"
        )
        fallback: tuple[int, int] | None = None
        for number, line in enumerate(self._lines, start=1):
            match = pattern.match(line)
            if match is None:
                continue
            indent = len(match.group(0)) - len(match.group(0).lstrip(" "))
            candidate = (number, indent + 1)
            if fallback is None:
                fallback = candidate
            if indent == target_indent:
                return candidate
        if fallback is not None:
            return fallback
        return 1, 1

    def _span(self, yaml_path: str) -> Span:
        line, col = self._locate(yaml_path)
        return _span_at(self.source, self.file, line, col)

    # -- diagnostics ---------------------------------------------------
    def _add(self, code: str, yaml_path: str, **args: Any) -> None:
        self.bag.add(code, self._span(yaml_path), **args)

    def _type_error(self, yaml_path: str, expected: str, value: Any) -> None:
        self._add(
            "E0602",
            yaml_path,
            path=yaml_path,
            expected=expected,
            actual=_type_name(value),
            value=value,
        )

    def _unknown(self, mapping: dict, prefix: str, known: frozenset[str]) -> None:
        for key in mapping:
            if key in known:
                continue
            full = f"{prefix}.{key}" if prefix else str(key)
            self._add("W0601", full, path=full)

    # -- typed field access -------------------------------------------
    def _string(
        self,
        mapping: dict,
        key: str,
        yaml_path: str,
        default: str | None,
        *,
        allow_empty: bool = True,
    ) -> str | None:
        value = mapping.get(key, _MISSING)
        if value is _MISSING or value is None:
            return default
        if not isinstance(value, str):
            self._type_error(yaml_path, "string", value)
            return default
        if not allow_empty and not value.strip():
            self._add(
                "E0603",
                yaml_path,
                path=yaml_path,
                value=value,
                expected="a non-empty string",
            )
            return default
        return value

    def _integer(self, mapping: dict, key: str, yaml_path: str, default: int) -> int:
        value = mapping.get(key, _MISSING)
        if value is _MISSING or value is None:
            return default
        if isinstance(value, bool) or not isinstance(value, int):
            self._type_error(yaml_path, "integer", value)
            return default
        return value

    def _boolean(self, mapping: dict, key: str, yaml_path: str, default: bool) -> bool:
        value = mapping.get(key, _MISSING)
        if value is _MISSING or value is None:
            return default
        if not isinstance(value, bool):
            self._type_error(yaml_path, "boolean", value)
            return default
        return value

    def _string_list(
        self, mapping: dict, key: str, yaml_path: str, default: list[str]
    ) -> list[str]:
        value = mapping.get(key, _MISSING)
        if value is _MISSING or value is None:
            return list(default)
        if not isinstance(value, list):
            self._type_error(yaml_path, "sequence", value)
            return list(default)
        result: list[str] = []
        for index, item in enumerate(value):
            item_path = f"{yaml_path}[{index}]"
            if not isinstance(item, str):
                self._type_error(item_path, "string", item)
                continue
            result.append(item)
        return result

    def _mapping(self, mapping: dict, key: str, yaml_path: str) -> dict:
        value = mapping.get(key, _MISSING)
        if value is _MISSING or value is None:
            return {}
        if not isinstance(value, dict):
            self._type_error(yaml_path, "mapping", value)
            return {}
        return value

    # -- sections ------------------------------------------------------
    def _compiler(self) -> CompilerOptions:
        node = self._mapping(self.raw, "compiler", "compiler")
        self._unknown(node, "compiler", _COMPILER_KEYS)
        optimization = self._integer(
            node, "optimization", "compiler.optimization", 2
        )
        if not _MIN_OPTIMIZATION <= optimization <= _MAX_OPTIMIZATION:
            self._add(
                "E0603",
                "compiler.optimization",
                path="compiler.optimization",
                value=optimization,
                expected=(
                    f"an integer between {_MIN_OPTIMIZATION} and "
                    f"{_MAX_OPTIMIZATION}"
                ),
            )
            optimization = 2
        debug_info = self._boolean(
            node, "debug_info", "compiler.debug_info", True
        )
        warnings_as_errors = self._boolean(
            node, "warnings_as_errors", "compiler.warnings_as_errors", False
        )
        target = self._string(node, "target", "compiler.target", "vm")
        assert target is not None
        if target not in SUPPORTED_TARGETS:
            self._add(
                "E0603",
                "compiler.target",
                path="compiler.target",
                value=target,
                expected="`vm`, `native` or `elf`",
            )
            target = "vm"
        return CompilerOptions(
            optimization=optimization,
            debug_info=debug_info,
            warnings_as_errors=warnings_as_errors,
            target=target,
        )

    def _incremental(self) -> IncrementalOptions:
        node = self._mapping(self.raw, "incremental", "incremental")
        self._unknown(node, "incremental", _INCREMENTAL_KEYS)
        enabled = self._boolean(node, "enabled", "incremental.enabled", True)
        cache_dir = self._string(
            node,
            "cache_dir",
            "incremental.cache_dir",
            DEFAULT_CACHE_DIR,
            allow_empty=False,
        )
        assert cache_dir is not None
        lock_timeout_ms = self._integer(
            node,
            "lock_timeout_ms",
            "incremental.lock_timeout_ms",
            _DEFAULT_LOCK_TIMEOUT_MS,
        )
        if lock_timeout_ms <= 0:
            self._add(
                "E0603",
                "incremental.lock_timeout_ms",
                path="incremental.lock_timeout_ms",
                value=lock_timeout_ms,
                expected="a positive number of milliseconds",
            )
            lock_timeout_ms = _DEFAULT_LOCK_TIMEOUT_MS
        return IncrementalOptions(
            enabled=enabled,
            cache_dir=cache_dir,
            lock_timeout_ms=lock_timeout_ms,
        )

    def _format(self) -> FormatOptions:
        node = self._mapping(self.raw, "format", "format")
        self._unknown(node, "format", _FORMAT_KEYS)
        indent = self._integer(node, "indent", "format.indent", 4)
        if not _MIN_FORMAT_INDENT <= indent <= _MAX_FORMAT_INDENT:
            self._add(
                "E0603",
                "format.indent",
                path="format.indent",
                value=indent,
                expected=(
                    f"an integer between {_MIN_FORMAT_INDENT} and "
                    f"{_MAX_FORMAT_INDENT}"
                ),
            )
            indent = 4
        max_width = self._integer(node, "max_width", "format.max_width", _DEFAULT_MAX_WIDTH)
        if max_width <= 0:
            self._add(
                "E0603",
                "format.max_width",
                path="format.max_width",
                value=max_width,
                expected="a positive number of columns",
            )
            max_width = _DEFAULT_MAX_WIDTH
        trailing_comma = self._boolean(
            node, "trailing_comma", "format.trailing_comma", True
        )
        return FormatOptions(
            indent=indent,
            max_width=max_width,
            trailing_comma=trailing_comma,
        )

    def _test(self) -> TestOptions:
        node = self._mapping(self.raw, "test", "test")
        self._unknown(node, "test", _TEST_KEYS)
        directory = self._string(
            node, "dir", "test.dir", DEFAULT_TEST_DIR, allow_empty=False
        )
        assert directory is not None
        pattern = self._string(
            node,
            "pattern",
            "test.pattern",
            DEFAULT_TEST_PATTERN,
            allow_empty=False,
        )
        assert pattern is not None
        if not pattern.endswith(".lk"):
            self._add(
                "E0603",
                "test.pattern",
                path="test.pattern",
                value=pattern,
                expected="a glob pattern ending in `.lk`",
            )
            pattern = DEFAULT_TEST_PATTERN
        return TestOptions(dir=directory, pattern=pattern)

    def _bare(self) -> BareOptions:
        node = self._mapping(self.raw, "bare", "bare")
        self._unknown(node, "bare", _BARE_KEYS)
        return BareOptions(
            target=self._string(node, "target", "bare.target", "bare-amd64"),
            qemu=self._string(node, "qemu", "bare.qemu", ""),
            serial=self._string(node, "serial", "bare.serial", "com1"),
            framebuffer=self._string(
                node, "framebuffer", "bare.framebuffer", ""
            ),
            stdlib=self._string(node, "stdlib", "bare.stdlib", ""),
        )

    def _nestle(self) -> NestleOptions:
        node = self._mapping(self.raw, "nestle", "nestle")
        self._unknown(node, "nestle", _NESTLE_KEYS)
        output = self._string(node, "output", "nestle.output", "")
        assert output is not None
        key = self._string(node, "key", "nestle.key", "")
        assert key is not None
        encrypt = self._boolean(node, "encrypt", "nestle.encrypt", True)
        strip_debug = self._boolean(
            node, "strip_debug", "nestle.strip_debug", True
        )
        mangle = self._boolean(node, "mangle", "nestle.mangle", True)
        junk = self._boolean(node, "junk", "nestle.junk", True)
        junk_count = self._integer(
            node, "junk_count", "nestle.junk_count", 1
        )
        if junk_count < 0 or junk_count > 64:
            self._add(
                "E0603",
                "nestle.junk_count",
                path="nestle.junk_count",
                value=junk_count,
                expected="an integer between 0 and 64",
            )
            junk_count = 1
        return NestleOptions(
            output=output,
            key=key,
            encrypt=encrypt,
            strip_debug=strip_debug,
            mangle=mangle,
            junk=junk,
            junk_count=junk_count,
        )

    def _packages(self) -> dict[str, PackageSpec]:
        node = self._mapping(self.raw, "packages", "packages")
        dependencies = self.raw.get("dependencies")
        dependency_names = (
            set(dependencies.keys()) if isinstance(dependencies, dict) else set()
        )
        packages: dict[str, PackageSpec] = {}
        for name, spec in node.items():
            spec_path = f"packages.{name}"
            if not isinstance(name, str) or not _PACKAGE_NAME_RE.match(name):
                self._add(
                    "E0603",
                    spec_path,
                    path=spec_path,
                    value=name,
                    expected=(
                        "a package name matching [a-z][a-z0-9_]* "
                        "(valid module segment)"
                    ),
                )
                continue
            if name in dependency_names:
                self._add(
                    "E0603",
                    spec_path,
                    path=spec_path,
                    value=name,
                    expected=(
                        "a package name that is not also declared under "
                        "`dependencies`"
                    ),
                )
                continue
            if isinstance(spec, str):
                version = spec.strip()
                if not version:
                    self._add(
                        "E0603",
                        spec_path,
                        path=spec_path,
                        value=spec,
                        expected="a version requirement such as `1.0.0` or `*`",
                    )
                    continue
                packages[name] = PackageSpec(name=name, version=version)
                continue
            if not isinstance(spec, dict):
                self._type_error(spec_path, "string or mapping", spec)
                continue
            self._unknown(spec, spec_path, _PACKAGE_KEYS)
            raw_version = spec.get("version", "*")
            if raw_version is None:
                raw_version = "*"
            if not isinstance(raw_version, str):
                self._type_error(f"{spec_path}.version", "string", raw_version)
                raw_version = "*"
            version = raw_version.strip() or "*"
            raw_registry = spec.get("registry")
            registry: str | None = None
            if raw_registry is not None:
                if not isinstance(raw_registry, str):
                    self._type_error(
                        f"{spec_path}.registry", "string", raw_registry
                    )
                elif not raw_registry.strip():
                    self._add(
                        "E0603",
                        f"{spec_path}.registry",
                        path=f"{spec_path}.registry",
                        value=raw_registry,
                        expected="a non-empty registry URL or directory",
                    )
                else:
                    registry = raw_registry.strip()
            packages[name] = PackageSpec(
                name=name, version=version, registry=registry
            )
        return packages

    def _lmm(self) -> LmmOptions:
        node = self._mapping(self.raw, "lmm", "lmm")
        self._unknown(node, "lmm", _LMM_KEYS)
        registry = self._string(
            node,
            "registry",
            "lmm.registry",
            DEFAULT_LMM_REGISTRY,
            allow_empty=False,
        )
        assert registry is not None
        venv = self._string(
            node,
            "venv",
            "lmm.venv",
            DEFAULT_LMM_VENV,
            allow_empty=False,
        )
        assert venv is not None
        raw_timeout = node.get("timeout", _MISSING)
        timeout = DEFAULT_LMM_TIMEOUT
        if raw_timeout is not _MISSING and raw_timeout is not None:
            if isinstance(raw_timeout, bool) or not isinstance(
                raw_timeout, (int, float)
            ):
                self._type_error("lmm.timeout", "number", raw_timeout)
            elif raw_timeout <= 0:
                self._add(
                    "E0603",
                    "lmm.timeout",
                    path="lmm.timeout",
                    value=raw_timeout,
                    expected="a positive number of seconds",
                )
            else:
                timeout = float(raw_timeout)
        return LmmOptions(registry=registry, venv=venv, timeout=timeout)

    def _tasks(self) -> dict[str, Task]:
        """Validate ``task:`` and return its named commands."""
        node = self._mapping(self.raw, "task", "task")
        tasks: dict[str, Task] = {}
        for name, spec in node.items():
            name = str(name)
            path = f"task.{name}"
            if not _TASK_NAME_RE.match(name):
                self._add("E0603", path, path=path, value=name,
                          expected="a task name of letters, digits, '_' or '-'")
                continue
            if isinstance(spec, str):
                if not spec.strip():
                    self._add("E0603", path, path=path, value=spec,
                              expected="a non-empty command string")
                    continue
                tasks[name] = Task(name=name, command=spec)
                continue
            if not isinstance(spec, dict):
                self._type_error(path, "a command string or a mapping", spec)
                continue
            self._unknown(spec, path, _TASK_KEYS)
            command = self._string(spec, "command", f"{path}.command", None,
                                   allow_empty=False)
            if command is None:
                self._add("E0603", f"{path}.command", path=f"{path}.command",
                          value="", expected="a non-empty command string")
                continue
            description = self._string(
                spec, "description", f"{path}.description", ""
            ) or ""
            tasks[name] = Task(name=name, command=command,
                               description=description)
        return tasks

    def _dependencies(self, root: Path) -> dict[str, Dependency]:
        node = self._mapping(self.raw, "dependencies", "dependencies")
        dependencies: dict[str, Dependency] = {}
        for name, spec in node.items():
            spec_path = f"dependencies.{name}"
            if not isinstance(spec, dict):
                self._type_error(spec_path, "mapping", spec)
                continue
            self._unknown(spec, spec_path, _DEPENDENCY_KEYS)
            before = len(self.bag.diagnostics)
            git = self._string(spec, "git", f"{spec_path}.git", None, allow_empty=False)
            tag = self._string(spec, "tag", f"{spec_path}.tag", None, allow_empty=False)
            raw_path = self._string(
                spec, "path", f"{spec_path}.path", None, allow_empty=False
            )
            if len(self.bag.diagnostics) != before:
                continue
            has_git = git is not None
            has_path = raw_path is not None
            if has_git and has_path:
                self._add(
                    "E0603",
                    spec_path,
                    path=spec_path,
                    value=spec,
                    expected="exactly one of `git` or `path`",
                )
                continue
            if not has_git and not has_path:
                self._add(
                    "E0603",
                    spec_path,
                    path=spec_path,
                    value=spec,
                    expected="exactly one of `git` or `path`",
                )
                continue
            if has_git:
                assert git is not None
                if tag is None:
                    self._add(
                        "E0603",
                        f"{spec_path}.tag",
                        path=f"{spec_path}.tag",
                        value=None,
                        expected="a `tag` for every `git` dependency",
                    )
                    continue
                dependencies[name] = Dependency(name=name, git=git, tag=tag)
                continue
            assert raw_path is not None
            if tag is not None:
                self._add(
                    "E0603",
                    f"{spec_path}.tag",
                    path=f"{spec_path}.tag",
                    value=tag,
                    expected="`tag` is only valid for `git` dependencies",
                )
                continue
            # Path dependencies may live anywhere on disk (siblings such as
            # `../lib` are the common case); only *output* must stay inside the
            # project root.  Resolve relative to the root and require a
            # directory to exist.
            dependency_path = _resolved(root, raw_path)
            if not dependency_path.is_dir():
                self._add(
                    "E0603",
                    f"{spec_path}.path",
                    path=f"{spec_path}.path",
                    value=raw_path,
                    expected="an existing directory",
                )
                continue
            dependencies[name] = Dependency(name=name, path=dependency_path)
        return dependencies

    # -- whole document ------------------------------------------------
    def load(self, root: Path, entry_override: Path | None = None,
             config_file: Path | None = None) -> ProjectConfig:
        self._unknown(self.raw, "", _TOP_LEVEL_KEYS)
        name = self._string(
            self.raw, "name", "name", root.name or "project", allow_empty=False
        )
        assert name is not None
        version = self._string(
            self.raw, "version", "version", DEFAULT_VERSION, allow_empty=False
        )
        assert version is not None
        authors = self._string_list(self.raw, "authors", "authors", [])
        description = self._string(self.raw, "description", "description", "")
        assert description is not None
        lang = self._string(self.raw, "lang", "lang", DEFAULT_LANG)
        assert lang is not None
        if lang not in SUPPORTED_LANGS:
            self._add(
                "E0603",
                "lang",
                path="lang",
                value=lang,
                expected="`en` or `zh`",
            )
            lang = DEFAULT_LANG

        entry_before = len(self.bag.diagnostics)
        entry_raw = self._string(
            self.raw, "entry", "entry", DEFAULT_ENTRY, allow_empty=False
        )
        assert entry_raw is not None
        if entry_override is not None:
            entry = _abs(Path(entry_override))
        else:
            entry = _resolved(root, entry_raw)
            if (
                len(self.bag.diagnostics) == entry_before
                and not entry.is_file()
            ):
                self.bag.add(
                    "E0604", self._span("entry"), path=str(entry)
                )

        output_raw = self._string(
            self.raw, "output", "output", f"build/{name}", allow_empty=False
        )
        assert output_raw is not None
        fallback_output = _abs(root / "build" / name)
        if Path(output_raw).is_absolute():
            self._add(
                "E0605",
                "output",
                path="output",
                value=output_raw,
                expected="a relative path inside the project root",
            )
            output = fallback_output
        else:
            candidate = _resolved(root, output_raw)
            if not _within(root, candidate):
                self._add(
                    "E0605",
                    "output",
                    path="output",
                    value=output_raw,
                    expected="a path inside the project root",
                )
                output = fallback_output
            else:
                output = candidate

        return ProjectConfig(
            root=root,
            config_path=config_file or (root / CONFIG_FILENAME),
            name=name,
            version=version,
            authors=authors,
            description=description,
            lang=lang,
            entry=entry,
            output=output,
            compiler=self._compiler(),
            dependencies=self._dependencies(root),
            incremental=self._incremental(),
            format=self._format(),
            test=self._test(),
            nestle=self._nestle(),
            bare=self._bare(),
            packages=self._packages(),
            lmm=self._lmm(),
            tasks=self._tasks(),
            raw=self.raw,
        )


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def _load_project(
    root: Path, bag: DiagnosticBag, entry_override: Path | None = None
) -> ProjectConfig:
    absolute_root = _abs(Path(root))
    config_path = config_dsl.find_config_file(absolute_root)
    if config_path is None:
        config_path = absolute_root / CONFIG_FILENAME
        bag.add("E0601", synthetic_span(str(config_path)), path=str(config_path))
        return default_config(absolute_root)
    try:
        source = config_path.read_text(encoding="utf-8")
    except OSError:  # pragma: no cover - unreadable configuration
        bag.add("E0601", synthetic_span(str(config_path)), path=str(config_path))
        return default_config(absolute_root)
    if config_dsl.is_lkc_path(config_path):
        # Larkin config DSL: parse to a project.yml-shaped dict, then reuse the
        # normal schema validator (defaults, types, E060x/W0601 diagnostics).
        parsed, issues = config_dsl.parse_lkc(source, str(config_path))
        for issue in issues:
            bag.add(
                "E0603",
                _span_at(source, str(config_path), issue.line, issue.col),
                path=f"{config_path.name}:{issue.line}:{issue.col}",
                value=issue.message,
                expected="valid Larkin config DSL syntax",
            )
        if issues:
            return _partial_default(absolute_root, config_path, source)
    else:
        try:
            parsed = parse_yaml(source)
        except YamlError as exc:
            span = _span_at(source, str(config_path), exc.line, exc.col)
            bag.add(
                "E0611",
                span,
                message=exc.message,
                line=exc.line,
                col=exc.col,
                path=exc.path,
            )
            return _partial_default(absolute_root, config_path, source)
    if parsed is None:
        parsed = {}
    if not isinstance(parsed, dict):
        bag.add(
            "E0602",
            _span_at(source, str(config_path), 1, 1),
            path="<root>",
            expected="mapping",
            actual=_type_name(parsed),
            value=parsed,
        )
        return _partial_default(absolute_root, config_path, source)
    validator = _ConfigValidator(parsed, source, str(config_path), bag)
    return validator.load(absolute_root, entry_override, config_file=config_path)


def _partial_default(root: Path, config_path: Path, source: str) -> ProjectConfig:
    """Default configuration carrying the discovered ``project.yml`` location."""
    config = default_config(root)
    config.config_path = config_path
    config.raw = {}
    return config


def load_project(root: Path, bag: DiagnosticBag) -> ProjectConfig:
    """Load and validate ``<root>/project.yml``.

    Missing files, YAML syntax errors, type mismatches, invalid values and
    missing entry files are reported through ``bag``; the returned
    configuration always contains usable defaults for the failed fields.
    """
    return _load_project(root, bag)


def load_project_for_target(target: Path, bag: DiagnosticBag) -> ProjectConfig:
    """Load the project that governs ``target``.

    ``target`` is either a project directory or a ``.lk`` file.  For a file the
    enclosing project is loaded and ``config.entry`` is overridden with that
    file's absolute path (no duplicate ``E0604`` for the configured entry).
    """
    path = _abs(Path(target))
    try:
        is_file = path.is_file()
    except OSError:  # pragma: no cover - defensive
        is_file = False
    if is_file or path.suffix == ".lk":
        root = find_project(path.parent)
        if root is None:
            root = path.parent
        return _load_project(root, bag, entry_override=path)
    root = find_project(path)
    if root is None:
        root = path
    return _load_project(root, bag)


# ---------------------------------------------------------------------------
# `larkin new` scaffolding
# ---------------------------------------------------------------------------

_GITIGNORE = "build/\n.larkin-cache/\n.larkin-venv/\n"

_HELLO_WORLD = '''fn main() -> Void {
    println("Hello, Larkin!")
}
'''


def write_default_project(root: Path) -> Path:
    """Create a new project skeleton below ``root`` and return the config path.

    The directory tree (``src/``), a hello-world ``src/main.lk``, a
    ``project.yml`` using the documented defaults and a ``.gitignore`` are
    created.  Existing files are never overwritten.

    Raises:
        FileExistsError: when ``root/project.yml`` already exists.
    """
    absolute_root = _abs(Path(root))
    config_path = absolute_root / CONFIG_FILENAME
    if config_path.exists():
        raise FileExistsError(f"{config_path} already exists")
    name = absolute_root.name or "project"
    source_dir = absolute_root / "src"
    source_dir.mkdir(parents=True, exist_ok=True)
    absolute_root.mkdir(parents=True, exist_ok=True)
    entry_path = absolute_root / DEFAULT_ENTRY
    if not entry_path.exists():
        entry_path.write_text(_HELLO_WORLD, encoding="utf-8")
    gitignore_path = absolute_root / ".gitignore"
    if not gitignore_path.exists():
        gitignore_path.write_text(_GITIGNORE, encoding="utf-8")
    config_text = (
        f"name: {dump_scalar(name)}\n"
        f"version: {DEFAULT_VERSION}\n"
        "authors:\n"
        'description: ""\n'
        "lang: en\n"
        f"entry: {DEFAULT_ENTRY}\n"
        f"output: {dump_scalar('build/' + name)}\n"
        "compiler:\n"
        "  optimization: 2\n"
        "  debug_info: true\n"
        "  warnings_as_errors: false\n"
        "  target: vm\n"
        "dependencies:\n"
        "packages:\n"
        "lmm:\n"
        f"  registry: {dump_scalar(DEFAULT_LMM_REGISTRY)}\n"
        f"  venv: {DEFAULT_LMM_VENV}\n"
        f"  timeout: {int(DEFAULT_LMM_TIMEOUT)}\n"
        "incremental:\n"
        "  enabled: true\n"
        f"  cache_dir: {DEFAULT_CACHE_DIR}\n"
        f"  lock_timeout_ms: {_DEFAULT_LOCK_TIMEOUT_MS}\n"
        "nestle:\n"
        f"  output: {dump_scalar('build/' + name + '.nestle.lko')}\n"
        "  encrypt: true\n"
        "  strip_debug: true\n"
        "  mangle: true\n"
        "  junk: true\n"
        "  junk_count: 1\n"
        "format:\n"
        "  indent: 4\n"
        f"  max_width: {_DEFAULT_MAX_WIDTH}\n"
        "  trailing_comma: true\n"
        "test:\n"
        f"  dir: {DEFAULT_TEST_DIR}\n"
        f'  pattern: "{DEFAULT_TEST_PATTERN}"\n'
    )
    config_path.write_text(config_text, encoding="utf-8")
    return config_path

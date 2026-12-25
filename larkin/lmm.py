"""lmm -- the Larkin Module Manager (``larkin lmm`` / ``bin/lmm``).

The module implements the ``.lm`` package format (a deterministic zip archive
with a ``larkin-package.json`` manifest), the per-project ``.larkin-venv``
environment, registry access (local directory, ``file://`` and ``http(s)``),
dependency resolution and the command line front end (``install``, ``add``,
``remove``, ``list``, ``search``, ``info``, ``pack``, ``publish``).

Design notes
------------
* Standard library only, Python 3.8 compatible, no third-party imports.
* Environment layout (``.larkin-venv``)::

      packages/<name>/            extracted package (manifest + src/...)
      packages.json               installed package database
      cache/<name>-<version>.lm   downloaded archives
      lock                        O_EXCL lock file held during mutation

* Registry layout::

      index.json
      packages/<name>/<name>-<version>.lm

  ``index.json`` is ``{"format": "larkin-index", "format_version": 1,
  "packages": {name: {"description": ..., "versions": {version: {...}}}}}``.
* Diagnostics use the shared ``E12xx`` catalog; the argument names are fixed
  here (and documented in the user docs):

  ======  =========================================================
  code    arguments
  ======  =========================================================
  E1201   ``name``, ``requirement``, ``registry``
  E1202   ``name``, ``source``, ``reason``
  E1203   ``path``, ``reason``
  E1204   ``name``, ``requirement``, ``selected``
  E1205   ``chain``
  E1206   ``path``, ``reason``
  ======  =========================================================

* Expected failures never propagate as exceptions from the public helpers:
  they are appended to the supplied :class:`~larkin.diag.DiagnosticBag` and
  ``None``/partial results are returned.
"""

from __future__ import annotations

from . import config_dsl

import argparse
import base64
import datetime as _dt
import hashlib
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
import types
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .diag import ColorMode, DiagnosticBag, Renderer
from .i18n import I18n, resolve_language
from .span import synthetic_span

__all__ = [
    "REGISTRY_OWNER",
    "REGISTRY_REPO",
    "REGISTRY_BRANCH",
    "DEFAULT_REGISTRY",
    "DEFAULT_VENV",
    "DEFAULT_TIMEOUT",
    "MANIFEST_NAME",
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "VENV_FORMAT",
    "InstalledPackage",
    "PublishResult",
    "venv_root",
    "installed_packages",
    "package_roots",
    "ensure_installed",
    "pack_project",
    "validate_package",
    "read_package_manifest",
    "publish_package",
    "edit_project_packages",
    "main",
    "cli_main",
]

# ---------------------------------------------------------------------------
# Public constants
# ---------------------------------------------------------------------------

REGISTRY_OWNER = "StarShadow114"
REGISTRY_REPO = "larkin-packages"
REGISTRY_BRANCH = "main"
DEFAULT_REGISTRY = (
    f"https://raw.githubusercontent.com/{REGISTRY_OWNER}/{REGISTRY_REPO}/"
    f"{REGISTRY_BRANCH}"
)
DEFAULT_VENV = ".larkin-venv"
DEFAULT_TIMEOUT = 20.0
MANIFEST_NAME = "larkin-package.json"
FORMAT_NAME = "larkin-lm"
FORMAT_VERSION = 1
VENV_FORMAT = "larkin-venv"

#: Hard limits applied when reading a ``.lm`` archive.
MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 4096

#: A fixed, reproducible timestamp for every zip entry.
_ZIP_DATE_TIME = (1980, 1, 1, 0, 0, 0)

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION_RE = re.compile(
    r"^[0-9]+(?:\.[0-9]+){0,2}(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?"
    r"(?:\+[0-9A-Za-z][0-9A-Za-z.-]*)?$"
)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_RAW_GITHUB_RE = re.compile(
    r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)$"
)
_ALLOWED_TOP_LEVEL = ("README.md", "LICENSE")
_INDEX_FORMAT = "larkin-index"
_INDEX_FORMAT_VERSION = 1


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _tool_version() -> str:
    """Numeric ``MAJOR.MINOR.PATCH`` of the running Larkin (e.g. ``0.2.4``)."""
    try:
        from . import __version__ as package_version

        version = str(package_version)
    except Exception:  # pragma: no cover - defensive
        version = "0.2.5"
    for separator in ("-", "+"):
        version = version.split(separator, 1)[0]
    return version or "0.2.5"


def _user_agent() -> str:
    return f"larkin-lmm/{_tool_version()}"


def _abs(path: Any) -> Path:
    """Absolute, normalised path without resolving symlinks."""
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _canon_registry(value: str) -> str:
    return str(value).rstrip("/")


def _valid_name(name: Any) -> bool:
    return isinstance(name, str) and bool(_NAME_RE.match(name))


def _valid_version(version: Any) -> bool:
    return isinstance(version, str) and bool(_VERSION_RE.match(version))


def _valid_requirement(requirement: Any) -> bool:
    if not isinstance(requirement, str):
        return False
    if requirement in ("*", "latest"):
        return True
    return _valid_version(requirement)


def _version_key(version: str) -> Tuple[Tuple[int, int, int], int, tuple]:
    """Sort key implementing the numeric part of semantic versioning."""
    core = version.split("+", 1)[0]
    prerelease = ""
    if "-" in core:
        core, prerelease = core.split("-", 1)
    numbers = [int(part) for part in core.split(".") if part != ""]
    while len(numbers) < 3:
        numbers.append(0)
    if not prerelease:
        return (tuple(numbers[:3]), 1, ())
    identifiers = []
    for part in prerelease.split("."):
        if part.isdigit():
            identifiers.append((0, int(part)))
        else:
            identifiers.append((1, part))
    return (tuple(numbers[:3]), 0, tuple(identifiers))


def _satisfies(version: str, requirement: str) -> bool:
    if requirement in ("*", "latest"):
        return True
    return version == requirement


def _pick_version(versions: Dict[str, Any], requirement: str) -> Optional[str]:
    """Pick the version matching ``requirement`` (exact, or highest numeric)."""
    if requirement in ("*", "latest"):
        candidates = [v for v in versions if _valid_version(v)]
        if not candidates:
            return None
        return max(candidates, key=_version_key)
    return requirement if requirement in versions else None


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalize_deps(value: Any) -> Dict[str, str]:
    if not isinstance(value, dict):
        return {}
    result: Dict[str, str] = {}
    for key, requirement in value.items():
        if requirement is None:
            requirement = "*"
        result[str(key)] = str(requirement)
    return result


def _safe_relative(path: str) -> bool:
    """True for a clean relative path with no ``..`` or absolute parts."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    if path.startswith("/") or path.startswith("\\"):
        return False
    if "\\" in path or re.match(r"^[A-Za-z]:", path):
        return False
    parts = path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write ``data`` to ``path`` via a temporary file + :func:`os.replace`."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:  # pragma: no cover - e.g. some pseudo filesystems
                pass
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _atomic_write_text(path: Path, text: str) -> None:
    _atomic_write_bytes(path, text.encode("utf-8"))


# ---------------------------------------------------------------------------
# Configuration access (duck-typed, resilient to project.py evolution)
# ---------------------------------------------------------------------------


def _setting(config: Any, attribute: str, env_name: str, default: Any) -> Any:
    """Resolve an lmm setting: CLI explicit > environment > config > default."""
    explicit = getattr(config, "_lmm_explicit", None) or {}
    if isinstance(explicit, dict) and explicit.get(attribute) is not None:
        return explicit[attribute]
    env_value = os.environ.get(env_name)
    if env_value:
        if attribute == "timeout":
            try:
                return float(env_value)
            except ValueError:
                pass
        else:
            return env_value
    raw = getattr(config, "raw", None)
    raw_value: Any = None
    if isinstance(raw, dict):
        raw_lmm = raw.get("lmm")
        if isinstance(raw_lmm, dict):
            raw_value = raw_lmm.get(attribute)
    defaults = {"registry": DEFAULT_REGISTRY, "venv": DEFAULT_VENV, "timeout": DEFAULT_TIMEOUT}
    lmm_obj = getattr(config, "lmm", None)
    value: Any = None
    if lmm_obj is not None:
        value = getattr(lmm_obj, attribute, None)
    if value is None:
        value = raw_value
    elif (
        attribute in defaults
        and raw_value is not None
        and value == defaults[attribute]
        and raw_value != defaults[attribute]
    ):
        # Prefer an explicit project.yml value over a dataclass default if the
        # host project loader has not populated the attribute yet.
        value = raw_value
    if value is not None:
        if attribute == "timeout":
            try:
                return float(value)
            except (TypeError, ValueError):
                return default
        return value
    return default


def _config_root(config: Any) -> Path:
    root = getattr(config, "root", None)
    if root is None:
        return Path(os.getcwd())
    return _abs(root)


def venv_root(config: Any) -> Path:
    """Absolute path of the project environment directory."""
    root = _config_root(config)
    configured = _setting(config, "venv", "LMM_VENV", DEFAULT_VENV)
    candidate = Path(str(configured)).expanduser()
    if candidate.is_absolute():
        return _abs(candidate)
    return _abs(root / candidate)


def _default_registry(config: Any) -> str:
    value = _setting(config, "registry", "LMM_REGISTRY", DEFAULT_REGISTRY)
    return str(value) if value else DEFAULT_REGISTRY


def _normalize_package_entries(raw_packages: Any) -> Dict[str, Tuple[str, Optional[str]]]:
    """Normalise a ``packages`` mapping to ``{name: (requirement, registry)}``."""
    result: Dict[str, Tuple[str, Optional[str]]] = {}
    if not isinstance(raw_packages, dict):
        return result
    for name, spec in raw_packages.items():
        requirement: Any
        registry: Any
        if isinstance(spec, str):
            requirement, registry = spec, None
        elif isinstance(spec, dict):
            requirement = spec.get("version", "*")
            registry = spec.get("registry")
        else:
            requirement = getattr(spec, "version", None)
            registry = getattr(spec, "registry", None)
            if requirement is None:
                requirement = "*"
        if requirement is None:
            requirement = "*"
        name_text = str(name)
        requirement_text = str(requirement)
        registry_text = str(registry) if registry is not None else None
        result[name_text] = (requirement_text, registry_text)
    return result


def _declared_packages(config: Any) -> Dict[str, Tuple[str, Optional[str]]]:
    packages = getattr(config, "packages", None)
    raw = getattr(config, "raw", None)
    raw_packages = raw.get("packages") if isinstance(raw, dict) else None
    if packages is None:
        packages = raw_packages
    elif not packages and isinstance(raw_packages, dict) and raw_packages:
        # Host loader has not populated `packages` yet; fall back to raw YAML.
        packages = raw_packages
    return _normalize_package_entries(packages)


def _clone_config(config: Any, packages: Optional[Dict[str, Any]] = None) -> Any:
    """A lightweight config view with normalised ``packages`` (duck-typed)."""
    if packages is None:
        declared = _declared_packages(config)
        normalized = {
            name: types.SimpleNamespace(name=name, version=req, registry=reg)
            for name, (req, reg) in declared.items()
        }
    else:
        normalized = packages
    # Keep the raw YAML snapshot in sync with the normalised package map:
    # otherwise `_declared_packages` could resurrect entries that were just
    # added to or removed from a cloned/updated configuration (e.g. `remove`).
    raw_source = getattr(config, "raw", None)
    raw = dict(raw_source) if isinstance(raw_source, dict) else {}
    raw_packages: Dict[str, Any] = {}
    for name, spec in normalized.items():
        if isinstance(spec, str):
            requirement, registry = spec, None
        elif isinstance(spec, dict):
            requirement = spec.get("version", "*")
            registry = spec.get("registry")
        else:
            requirement = getattr(spec, "version", None)
            registry = getattr(spec, "registry", None)
        if requirement is None:
            requirement = "*"
        if registry is None:
            raw_packages[str(name)] = str(requirement)
        else:
            raw_packages[str(name)] = {
                "version": str(requirement),
                "registry": str(registry),
            }
    raw["packages"] = raw_packages
    return types.SimpleNamespace(
        root=_config_root(config),
        config_path=getattr(config, "config_path", None),
        entry=getattr(config, "entry", None),
        name=getattr(config, "name", "project"),
        version=getattr(config, "version", "0.1.0"),
        description=getattr(config, "description", ""),
        authors=list(getattr(config, "authors", []) or []),
        packages=normalized,
        dependencies=getattr(config, "dependencies", {}) or {},
        raw=raw,
        lmm=getattr(config, "lmm", None),
        _lmm_explicit=dict(getattr(config, "_lmm_explicit", {}) or {}),
    )


# ---------------------------------------------------------------------------
# Installed package model and the .larkin-venv database
# ---------------------------------------------------------------------------


@dataclass
class InstalledPackage:
    """One package recorded in ``.larkin-venv/packages.json``."""

    name: str
    version: str
    path: Path
    source_root: Path
    sha256: str = ""
    dependencies: Dict[str, str] = field(default_factory=dict)
    source: str = ""
    valid: bool = True


def _venv_packages_dir(venv: Path) -> Path:
    return Path(venv) / "packages"


def installed_packages(config: Any) -> Dict[str, InstalledPackage]:
    """Read installed packages from the environment; never touches the network."""
    venv = venv_root(config)
    database_path = venv / "packages.json"
    if not database_path.is_file():
        return {}
    try:
        data = json.loads(database_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("format") != VENV_FORMAT:
        return {}
    packages = data.get("packages")
    if not isinstance(packages, dict):
        return {}
    result: Dict[str, InstalledPackage] = {}
    for name, record in packages.items():
        if not isinstance(name, str) or not _valid_name(name):
            continue
        if not isinstance(record, dict):
            continue
        version = record.get("version")
        if not isinstance(version, str) or not _valid_version(version):
            continue
        path = venv / "packages" / name
        source_root = path / "src"
        dependencies = _normalize_deps(record.get("dependencies"))
        result[name] = InstalledPackage(
            name=name,
            version=version,
            path=path,
            source_root=source_root,
            sha256=str(record.get("sha256", "") or ""),
            dependencies=dependencies,
            source=str(record.get("source", "") or ""),
            valid=source_root.is_dir(),
        )
    return result


def package_roots(config: Any) -> Dict[str, Path]:
    """``{package name: source_root}`` for every valid installed package."""
    roots: Dict[str, Path] = {}
    for name, package in installed_packages(config).items():
        if package.valid:
            roots[name] = package.source_root
    return roots


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class _LmError(Exception):
    """A ``.lm`` archive/manifest validation failure."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _FetchError(Exception):
    """A registry transport failure."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _EditError(Exception):
    """A ``project.yml`` editing failure."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Manifest and archive validation
# ---------------------------------------------------------------------------


def _validate_manifest_object(obj: Any) -> Dict[str, Any]:
    """Validate a decoded manifest; return a normalised copy."""
    if not isinstance(obj, dict):
        raise _LmError("manifest must be a JSON object")
    if obj.get("format") != FORMAT_NAME:
        raise _LmError(
            f"manifest format must be `{FORMAT_NAME}`, got {obj.get('format')!r}"
        )
    if obj.get("format_version") != FORMAT_VERSION:
        raise _LmError(
            f"unsupported manifest format_version {obj.get('format_version')!r} "
            f"(expected {FORMAT_VERSION})"
        )
    name = obj.get("name")
    if not _valid_name(name):
        raise _LmError(f"invalid package name {name!r} in manifest")
    version = obj.get("version")
    if not _valid_version(version):
        raise _LmError(f"invalid package version {version!r} in manifest")
    description = obj.get("description", "")
    if description is None:
        description = ""
    if not isinstance(description, str):
        raise _LmError("manifest `description` must be a string")
    authors = obj.get("authors", [])
    if authors is None:
        authors = []
    if not isinstance(authors, list) or any(not isinstance(a, str) for a in authors):
        raise _LmError("manifest `authors` must be a list of strings")
    larkin_version = obj.get("larkin", "")
    if larkin_version is None:
        larkin_version = ""
    if not isinstance(larkin_version, str):
        raise _LmError("manifest `larkin` must be a string")
    dependencies = _normalize_deps(obj.get("dependencies", {}))
    for dep_name, requirement in dependencies.items():
        if not _valid_name(dep_name):
            raise _LmError(f"invalid dependency name {dep_name!r} in manifest")
        if not _valid_requirement(requirement):
            raise _LmError(
                f"invalid requirement {requirement!r} for dependency `{dep_name}` "
                "in manifest"
            )
    files = obj.get("files")
    if not isinstance(files, list) or any(not isinstance(f, str) for f in files):
        raise _LmError("manifest `files` must be a list of strings")
    normalised = dict(obj)
    normalised["name"] = name
    normalised["version"] = version
    normalised["description"] = description
    normalised["authors"] = list(authors)
    normalised["larkin"] = larkin_version
    normalised["dependencies"] = dict(dependencies)
    normalised["files"] = list(files)
    return normalised


def _entry_path_problem(name: str) -> Optional[str]:
    if not isinstance(name, str) or not name:
        return "empty entry name"
    if "\x00" in name:
        return "entry name contains a NUL byte"
    if "\\" in name:
        return f"unsafe entry path `{name}` (backslash)"
    if name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return f"unsafe entry path `{name}` (absolute)"
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return f"unsafe entry path `{name}` (empty, `.` or `..` segment)"
    return None


def _docs_entry_problem(rest: str) -> Optional[str]:
    """Validate the part of a documentation entry after ``docs/``.

    Only Markdown files are allowed: ``docs/<name>.md`` or safely nested
    ``docs/<dir>/<name>.md``.  Path segments must not be empty or hidden.
    """
    if not rest:
        return "documentation entry `docs/` is not allowed (missing file name)"
    parts = rest.split("/")
    for part in parts:
        if not part or part.startswith("."):
            return (
                f"documentation entry `docs/{rest}` is not allowed "
                "(hidden or empty path segment)"
            )
    filename = parts[-1]
    if not filename.endswith(".md") or len(filename) <= len(".md"):
        return (
            f"documentation entry `docs/{rest}` is not allowed "
            "(only `.md` files may be packed under `docs/`)"
        )
    return None


def _payload_entry_problem(name: str) -> Optional[str]:
    problem = _entry_path_problem(name)
    if problem is not None:
        return problem
    if name == MANIFEST_NAME:
        return None
    if name in _ALLOWED_TOP_LEVEL:
        return None
    if name.startswith("src/"):
        rest = name[len("src/"):]
        if rest.endswith(".lk") or rest.endswith(".lki"):
            return None
        return f"entry `{name}` is not allowed in a .lm package"
    if name.startswith("docs/"):
        return _docs_entry_problem(name[len("docs/"):])
    return f"entry `{name}` is not allowed in a .lm package"


def _read_zip_member(
    archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int
) -> bytes:
    chunks: List[bytes] = []
    size = 0
    try:
        with archive.open(info, "r") as handle:
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise _LmError(
                        "archive exceeds the 64 MiB uncompressed size limit"
                    )
                chunks.append(chunk)
    except _LmError:
        raise
    except (zipfile.BadZipFile, RuntimeError, OSError, ValueError) as exc:
        raise _LmError(f"cannot read entry `{info.filename}` ({exc})")
    return b"".join(chunks)


def _validate_lm_bytes(data: bytes) -> Tuple[Dict[str, Any], Dict[str, bytes]]:
    """Validate ``.lm`` bytes; return ``(manifest, {entry_name: bytes})``."""
    if not isinstance(data, (bytes, bytearray)):
        raise _LmError("package data must be bytes")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise _LmError(f"not a readable ZIP archive ({exc})")
    payload: Dict[str, bytes] = {}
    seen: set = set()
    read_total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise _LmError(
                f"too many archive entries ({len(infos)} > {MAX_ARCHIVE_ENTRIES})"
            )
        for info in infos:
            raw_name = info.filename
            mode = (info.external_attr >> 16) & 0xFFFF
            is_directory = info.is_dir() or raw_name.endswith("/")
            if is_directory:
                stripped = raw_name.rstrip("/")
                problem = _entry_path_problem(stripped)
                if problem is not None:
                    raise _LmError(problem)
                if not (
                    stripped == "src"
                    or stripped.startswith("src/")
                    or stripped == "docs"
                    or stripped.startswith("docs/")
                ):
                    raise _LmError(
                        f"directory entry `{raw_name}` is not allowed in a .lm package"
                    )
                file_type = stat.S_IFMT(mode)
                if file_type not in (0, stat.S_IFDIR):
                    raise _LmError(f"entry `{raw_name}` is not a directory")
                continue
            file_type = stat.S_IFMT(mode)
            if file_type not in (0, stat.S_IFREG):
                if stat.S_ISLNK(mode):
                    raise _LmError(
                        f"entry `{raw_name}` is a symbolic link (not allowed)"
                    )
                raise _LmError(f"entry `{raw_name}` is not a regular file")
            problem = _payload_entry_problem(raw_name)
            if problem is not None:
                raise _LmError(problem)
            if raw_name in seen:
                raise _LmError(f"duplicate archive entry `{raw_name}`")
            seen.add(raw_name)
            if info.file_size > MAX_ARCHIVE_BYTES - read_total:
                raise _LmError(
                    "archive exceeds the 64 MiB uncompressed size limit"
                )
            content = _read_zip_member(
                archive, info, MAX_ARCHIVE_BYTES - read_total
            )
            read_total += len(content)
            payload[raw_name] = content
    if MANIFEST_NAME not in payload:
        raise _LmError(f"missing `{MANIFEST_NAME}` manifest")
    try:
        manifest_obj = json.loads(payload[MANIFEST_NAME].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _LmError(f"manifest is not valid JSON ({exc})")
    manifest = _validate_manifest_object(manifest_obj)
    payload_names = sorted(n for n in payload if n != MANIFEST_NAME)
    declared_files = sorted(manifest["files"])
    if declared_files != payload_names:
        raise _LmError(
            "manifest `files` does not match the archive entries "
            f"(manifest: {declared_files}, archive: {payload_names})"
        )
    return manifest, payload


def _extract_payload(payload: Dict[str, bytes], dest: Path) -> None:
    """Extract validated payload entries into ``dest`` atomically."""
    dest = Path(dest)
    parent = dest.parent
    parent.mkdir(parents=True, exist_ok=True)
    suffix = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    temporary = parent / f".{dest.name}.tmp-{suffix}"
    backup = parent / f".{dest.name}.old-{suffix}"
    moved_old = False
    try:
        temporary.mkdir(parents=True)
        for relative in sorted(payload):
            target = temporary / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload[relative])
        if dest.exists():
            os.replace(str(dest), str(backup))
            moved_old = True
        os.replace(str(temporary), str(dest))
    except OSError:
        shutil.rmtree(temporary, ignore_errors=True)
        if moved_old and not dest.exists() and backup.exists():
            try:
                os.replace(str(backup), str(dest))
            except OSError:  # pragma: no cover - best effort restore
                pass
        raise
    else:
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)


def validate_package(archive: Any, bag: Optional[DiagnosticBag] = None) -> Optional[Dict[str, Any]]:
    """Validate a ``.lm`` file; return its manifest or ``None`` (E1203)."""
    path = Path(archive)
    try:
        data = path.read_bytes()
    except OSError as exc:
        if bag is not None:
            bag.add(
                "E1203",
                synthetic_span(str(path)),
                path=str(path),
                reason=f"cannot read package file ({exc})",
            )
        return None
    try:
        manifest, _payload = _validate_lm_bytes(data)
    except _LmError as exc:
        if bag is not None:
            bag.add(
                "E1203",
                synthetic_span(str(path)),
                path=str(path),
                reason=exc.reason,
            )
        return None
    return manifest


def read_package_manifest(archive: Any) -> Dict[str, Any]:
    """Return the manifest of a valid ``.lm`` file; raise :class:`_LmError`."""
    path = Path(archive)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise _LmError(f"cannot read package file ({exc})")
    manifest, _payload = _validate_lm_bytes(data)
    return manifest


# ---------------------------------------------------------------------------
# Packing
# ---------------------------------------------------------------------------


def _collect_package_files(project_root: Path) -> Tuple[Dict[str, bytes], List[str]]:
    """Return payload bytes by arcname and the sorted list of arcnames."""
    files: Dict[str, bytes] = {}
    src_root = project_root / "src"
    if src_root.is_dir():
        for path in sorted(src_root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            if path.suffix not in (".lk", ".lki"):
                continue
            relative = path.relative_to(project_root).as_posix()
            files[relative] = path.read_bytes()
    for extra in _ALLOWED_TOP_LEVEL:
        candidate = project_root / extra
        if candidate.is_file() and not candidate.is_symlink():
            files[extra] = candidate.read_bytes()
    docs_root = project_root / "docs"
    if docs_root.is_dir():
        for path in sorted(docs_root.rglob("*")):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(project_root).as_posix()
            if not relative.startswith("docs/"):
                continue
            if _docs_entry_problem(relative[len("docs/"):]) is not None:
                continue
            files[relative] = path.read_bytes()
    return files, sorted(files)


def _zip_bytes(manifest: Dict[str, Any], payload: Dict[str, bytes]) -> bytes:
    manifest_bytes = (
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    entries: Dict[str, bytes] = {MANIFEST_NAME: manifest_bytes}
    entries.update(payload)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=_ZIP_DATE_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name])
    return buffer.getvalue()


def pack_project(
    project_path: Any = ".",
    output: Any = None,
    bag: Optional[DiagnosticBag] = None,
) -> Optional[Path]:
    """Build a deterministic ``.lm`` archive from a Larkin project.

    Returns the archive path, or ``None`` after appending diagnostics to
    ``bag`` (configuration errors E06xx from the project loader, package
    errors E1203).
    """
    from . import project as project_module

    own_bag = bag is None
    bag = bag if bag is not None else DiagnosticBag()
    path = Path(project_path).expanduser()
    if not path.is_absolute():
        path = Path(os.getcwd()) / path
    if path.is_file():
        if path.name == project_module.CONFIG_FILENAME:
            root = path.parent
        else:
            found = project_module.find_project(path.parent)
            root = found if found is not None else path.parent
    else:
        found = project_module.find_project(path) if path.is_dir() else None
        root = found if found is not None else path
    config_path = root / project_module.CONFIG_FILENAME
    diagnostics_before = len(bag.diagnostics)
    config = project_module.load_project(root, bag)
    blocking = [
        diag
        for diag in bag.diagnostics[diagnostics_before:]
        if diag.effective_severity == "error"
        and diag.code not in ("E0604", "E0605")
    ]
    if blocking:
        return None
    package_name = getattr(config, "name", None)
    package_version = getattr(config, "version", None)
    description = getattr(config, "description", "") or ""
    authors = list(getattr(config, "authors", []) or [])
    if not _valid_name(package_name):
        bag.add(
            "E1203",
            synthetic_span(str(config_path)),
            path=str(config_path),
            reason=(
                f"invalid package name {package_name!r}: names must match "
                "`[a-z][a-z0-9_]*`"
            ),
        )
        return None
    if not _valid_version(package_version):
        bag.add(
            "E1203",
            synthetic_span(str(config_path)),
            path=str(config_path),
            reason=(
                f"invalid package version {package_version!r}: expected "
                "MAJOR[.MINOR[.PATCH]][-suffix][+build]"
            ),
        )
        return None
    # Path/git project dependencies cannot be shipped inside a package.
    legacy_dependencies = getattr(config, "dependencies", None) or {}
    raw_dependencies = None
    raw = getattr(config, "raw", None)
    if isinstance(raw, dict):
        raw_dependencies = raw.get("dependencies")
    if legacy_dependencies or (
        isinstance(raw_dependencies, dict) and raw_dependencies
    ):
        names = sorted(
            set(legacy_dependencies)
            | (
                set(raw_dependencies)
                if isinstance(raw_dependencies, dict)
                else set()
            )
        )
        bag.add(
            "E1203",
            synthetic_span(str(config_path)),
            path=str(config_path),
            reason=(
                "package projects cannot declare path/git dependencies "
                f"({', '.join(names)}); use `packages` instead"
            ),
        )
        return None
    declared = _declared_packages(config)
    dependencies: Dict[str, str] = {}
    for dep_name in sorted(declared):
        requirement, _registry = declared[dep_name]
        if not _valid_name(dep_name):
            bag.add(
                "E1203",
                synthetic_span(str(config_path)),
                path=str(config_path),
                reason=f"invalid dependency name {dep_name!r} in `packages`",
            )
            return None
        if not _valid_requirement(requirement):
            bag.add(
                "E1203",
                synthetic_span(str(config_path)),
                path=str(config_path),
                reason=(
                    f"invalid requirement {requirement!r} for dependency "
                    f"`{dep_name}`"
                ),
            )
            return None
        dependencies[dep_name] = requirement
    files, payload_names = _collect_package_files(root)
    if not any(name.startswith("src/") and name.endswith(".lk") for name in payload_names):
        bag.add(
            "E1203",
            synthetic_span(str(config_path)),
            path=str(root),
            reason="no .lk source files found under src/",
        )
        return None
    manifest = {
        "format": FORMAT_NAME,
        "format_version": FORMAT_VERSION,
        "name": package_name,
        "version": package_version,
        "description": description,
        "authors": authors,
        "larkin": _tool_version(),
        "dependencies": dependencies,
        "files": payload_names,
    }
    data = _zip_bytes(manifest, files)
    destination: Path
    if output is None:
        destination = root / "dist" / f"{package_name}-{package_version}.lm"
    else:
        candidate = Path(output).expanduser()
        if not candidate.is_absolute():
            candidate = Path(os.getcwd()) / candidate
        if candidate.is_dir() or str(output).endswith(("/", os.sep)):
            destination = candidate / f"{package_name}-{package_version}.lm"
        else:
            destination = candidate
    try:
        _atomic_write_bytes(destination, data)
    except OSError as exc:
        bag.add(
            "E1203",
            synthetic_span(str(destination)),
            path=str(destination),
            reason=f"cannot write package archive ({exc})",
        )
        return None
    return destination


# ---------------------------------------------------------------------------
# Registry access
# ---------------------------------------------------------------------------


def _local_registry_dir(registry: str, root: Path) -> Path:
    if registry.startswith("file://"):
        parsed = urllib.parse.urlparse(registry)
        return Path(urllib.parse.unquote(parsed.path))
    candidate = Path(registry).expanduser()
    if candidate.is_absolute():
        return candidate
    return Path(root) / candidate


def _registry_candidates(
    registry: str, root: Path, relative: str
) -> List[str]:
    """Ordered candidate locations for a registry-relative file."""
    registry = str(registry).strip()
    if registry.startswith(("http://", "https://")):
        base = registry.rstrip("/")
        candidates = [base + "/" + relative]
        match = _RAW_GITHUB_RE.match(base)
        if match is not None:
            owner, repo, branch = match.groups()
            quoted = urllib.parse.quote(relative, safe="/")
            api_url = (
                f"https://api.github.com/repos/{owner}/{repo}/contents/"
                f"{quoted}?ref={branch}"
            )
            candidates.append(
                f"https://github.com/{owner}/{repo}/raw/{branch}/{relative}"
            )
            candidates.append(
                f"https://cdn.jsdelivr.net/gh/{owner}/{repo}@{branch}/{relative}"
            )
            # Prefer the GitHub Contents API: it serves the current repository
            # content immediately (raw CDN and jsDelivr caches may lag behind a
            # just-merged package PR) and is reachable on networks where the
            # raw host is unreliable.  The raw/CDN URLs remain as fallbacks if
            # the API is rate-limited or unreachable.
            candidates.insert(0, api_url)
        return candidates
    local_dir = _local_registry_dir(registry, root)
    return [str(local_dir / relative)]


class _Ctx:
    """Per-operation state: paths, settings, caches and diagnostics."""

    def __init__(self, config: Any, bag: DiagnosticBag) -> None:
        self.config = config
        self.bag = bag
        self.root = _config_root(config)
        self.venv = venv_root(config)
        self.timeout = float(_setting(config, "timeout", "LMM_TIMEOUT", DEFAULT_TIMEOUT))
        self.default_registry = _default_registry(config)
        self._indexes: Dict[str, Optional[Dict[str, Any]]] = {}

    def diag(self, code: str, **args: Any) -> None:
        config_path = getattr(self.config, "config_path", None)
        anchor = config_path if config_path is not None else (self.root / "project.yml")
        self.bag.add(code, synthetic_span(str(anchor)), **args)

    # -- transport -----------------------------------------------------
    def read_registry_file(self, registry: str, relative: str) -> bytes:
        candidates = _registry_candidates(registry, self.root, relative)
        last_error = "no candidate locations"
        for candidate in candidates:
            if "://" in candidate:
                accept = (
                    "application/vnd.github.raw+json"
                    if candidate.startswith("https://api.github.com/")
                    else "*/*"
                )
                request = urllib.request.Request(
                    candidate,
                    headers={
                        "User-Agent": _user_agent(),
                        "Accept": accept,
                    },
                )
                try:
                    with urllib.request.urlopen(request, timeout=self.timeout) as response:
                        status = getattr(response, "status", 200)
                        if status != 200:
                            last_error = f"HTTP {status} for {candidate}"
                            continue
                        return response.read()
                except urllib.error.HTTPError as exc:
                    last_error = f"HTTP {exc.code} for {candidate}"
                    continue
                except (urllib.error.URLError, OSError, ValueError) as exc:
                    last_error = f"{exc} ({candidate})"
                    continue
            else:
                try:
                    return Path(candidate).read_bytes()
                except OSError as exc:
                    last_error = f"cannot read {candidate}: {exc}"
                    continue
        raise _FetchError(last_error)

    # -- index ---------------------------------------------------------
    def index(self, registry: str) -> Optional[Dict[str, Any]]:
        registry = str(registry)
        if registry in self._indexes:
            return self._indexes[registry]
        try:
            data = self.read_registry_file(registry, "index.json")
        except _FetchError as exc:
            self.diag(
                "E1202",
                name="registry",
                source=registry,
                reason=f"cannot fetch registry index: {exc.reason}",
            )
            self._indexes[registry] = None
            return None
        try:
            obj = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            self.diag(
                "E1202",
                name="registry",
                source=registry,
                reason=f"invalid registry index JSON: {exc}",
            )
            self._indexes[registry] = None
            return None
        try:
            _validate_index(obj)
        except _LmError as exc:
            self.diag(
                "E1202",
                name="registry",
                source=registry,
                reason=f"invalid registry index: {exc.reason}",
            )
            self._indexes[registry] = None
            return None
        self._indexes[registry] = obj
        return obj

    # -- package fetch -------------------------------------------------
    def fetch_lm(
        self,
        name: str,
        version: str,
        registry: str,
        entry: Dict[str, Any],
    ) -> Optional[Tuple[bytes, Path]]:
        expected_sha = entry.get("sha256")
        if not isinstance(expected_sha, str) or not _SHA256_RE.match(expected_sha):
            self.diag(
                "E1202",
                name=name,
                source=registry,
                reason=(
                    f"registry index has no valid sha256 for {name}@{version}"
                ),
            )
            return None
        expected_sha = expected_sha.lower()
        relative_file = entry.get("file")
        if not isinstance(relative_file, str) or not _safe_relative(relative_file):
            self.diag(
                "E1202",
                name=name,
                source=registry,
                reason=(
                    f"registry index has an invalid file path for {name}@{version}"
                ),
            )
            return None
        cache_path = self.venv / "cache" / f"{name}-{version}.lm"
        if cache_path.is_file():
            try:
                cached = cache_path.read_bytes()
            except OSError:
                cached = None
            if cached is not None and _sha256_hex(cached) == expected_sha:
                return cached, cache_path
        try:
            data = self.read_registry_file(registry, relative_file)
        except _FetchError as exc:
            self.diag(
                "E1202",
                name=name,
                source=registry,
                reason=f"cannot fetch {name}@{version}: {exc.reason}",
            )
            return None
        actual_sha = _sha256_hex(data)
        if actual_sha != expected_sha:
            self.diag(
                "E1202",
                name=name,
                source=registry,
                reason=(
                    f"sha256 mismatch for {name}-{version}.lm: expected "
                    f"{expected_sha}, got {actual_sha}"
                ),
            )
            return None
        try:
            _atomic_write_bytes(cache_path, data)
        except OSError as exc:
            self.diag(
                "E1206",
                path=str(cache_path),
                reason=f"cannot write package cache ({exc})",
            )
            return None
        return data, cache_path

    # -- venv database -------------------------------------------------
    def load_db(self) -> Optional[Dict[str, Dict[str, Any]]]:
        """Return ``{name: record}``; ``None`` after E1206 on corruption."""
        path = self.venv / "packages.json"
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            self.diag(
                "E1206",
                path=str(path),
                reason=f"corrupted packages.json ({exc})",
            )
            return None
        if not isinstance(data, dict) or data.get("format") != VENV_FORMAT:
            self.diag(
                "E1206",
                path=str(path),
                reason="corrupted packages.json (wrong format marker)",
            )
            return None
        packages = data.get("packages", {})
        if not isinstance(packages, dict):
            self.diag(
                "E1206",
                path=str(path),
                reason="corrupted packages.json (`packages` must be an object)",
            )
            return None
        return dict(packages)

    def write_db(self, records: Dict[str, Dict[str, Any]]) -> bool:
        path = self.venv / "packages.json"
        payload = {
            "format": VENV_FORMAT,
            "format_version": 1,
            "packages": records,
        }
        try:
            _atomic_write_text(
                path, json.dumps(payload, indent=2, sort_keys=True) + "\n"
            )
        except OSError as exc:
            self.diag(
                "E1206",
                path=str(path),
                reason=f"cannot write packages.json ({exc})",
            )
            return False
        return True


def _validate_index(obj: Any) -> None:
    if not isinstance(obj, dict):
        raise _LmError("index must be a JSON object")
    if obj.get("format") != _INDEX_FORMAT:
        raise _LmError(
            f"index format must be `{_INDEX_FORMAT}`, got {obj.get('format')!r}"
        )
    if obj.get("format_version") != _INDEX_FORMAT_VERSION:
        raise _LmError(
            f"unsupported index format_version {obj.get('format_version')!r}"
        )
    packages = obj.get("packages")
    if not isinstance(packages, dict):
        raise _LmError("index `packages` must be an object")
    for name, package in packages.items():
        if not _valid_name(name):
            raise _LmError(f"invalid package name {name!r} in index")
        if not isinstance(package, dict):
            raise _LmError(f"package `{name}`: entry must be an object")
        versions = package.get("versions")
        if not isinstance(versions, dict):
            raise _LmError(f"package `{name}`: `versions` must be an object")
        for version, entry in versions.items():
            if not _valid_version(version):
                raise _LmError(f"package `{name}`: invalid version {version!r}")
            if not isinstance(entry, dict):
                raise _LmError(
                    f"package `{name}`@{version}: version entry must be an object"
                )
            file_name = entry.get("file")
            if not isinstance(file_name, str) or not _safe_relative(file_name):
                raise _LmError(
                    f"package `{name}`@{version}: missing or unsafe `file` path"
                )
            sha = entry.get("sha256")
            if sha is not None and not isinstance(sha, str):
                raise _LmError(
                    f"package `{name}`@{version}: `sha256` must be a string"
                )
            dependencies = entry.get("dependencies", {})
            if dependencies is None:
                dependencies = {}
            if not isinstance(dependencies, dict):
                raise _LmError(
                    f"package `{name}`@{version}: `dependencies` must be an object"
                )
            for dep_name, requirement in dependencies.items():
                if not _valid_name(dep_name):
                    raise _LmError(
                        f"package `{name}`@{version}: invalid dependency name "
                        f"{dep_name!r}"
                    )
                if not _valid_requirement(requirement):
                    raise _LmError(
                        f"package `{name}`@{version}: invalid requirement "
                        f"{requirement!r} for dependency `{dep_name}`"
                    )


# ---------------------------------------------------------------------------
# Environment lock
# ---------------------------------------------------------------------------


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:  # pragma: no cover - platform specific
        return True
    return True


class _VenvLock:
    """Crash-aware ``O_EXCL`` lock file for the environment directory."""

    def __init__(self, path: Path, timeout: float) -> None:
        self.path = Path(path)
        self.timeout = max(1.0, float(timeout))
        self._held = False
        self._payload = ""

    def _read_owner(self) -> Optional[int]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return None
        try:
            data = json.loads(raw)
        except ValueError:
            return None
        pid = data.get("pid") if isinstance(data, dict) else None
        return int(pid) if isinstance(pid, int) else None

    def acquire(self) -> bool:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        deadline = time.monotonic() + self.timeout
        payload = json.dumps(
            {
                "pid": os.getpid(),
                "time": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }
        )
        while True:
            try:
                descriptor = os.open(
                    str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644
                )
            except FileExistsError:
                owner = self._read_owner()
                if owner is not None and not _pid_alive(owner):
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    continue
                if owner is None:
                    try:
                        age = time.time() - self.path.stat().st_mtime
                    except OSError:
                        age = 0.0
                    if age > max(2.0, min(self.timeout, 10.0)):
                        try:
                            self.path.unlink()
                        except OSError:
                            pass
                        continue
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.05)
                continue
            except OSError:
                return False
            else:
                try:
                    os.write(descriptor, payload.encode("utf-8"))
                except OSError:
                    try:
                        os.close(descriptor)
                    except OSError:
                        pass
                    try:
                        self.path.unlink()
                    except OSError:
                        pass
                    return False
                os.close(descriptor)
                self._payload = payload
                self._held = True
                return True

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            current = self.path.read_text(encoding="utf-8")
        except OSError:
            return
        if current.strip() == self._payload.strip():
            try:
                self.path.unlink()
            except OSError:  # pragma: no cover - race
                pass


# ---------------------------------------------------------------------------
# Dependency resolution
# ---------------------------------------------------------------------------


@dataclass
class _Selection:
    name: str
    version: str
    requirement: str
    registry: str
    entry: Dict[str, Any]
    dependencies: Dict[str, str]
    from_installed: bool = False
    installed: Optional[InstalledPackage] = None


class _Resolver:
    """Depth-first version resolution with conflicts and cycle detection."""

    def __init__(
        self,
        ctx: _Ctx,
        installed: Dict[str, InstalledPackage],
        declared: Dict[str, Tuple[str, Optional[str]]],
        dep_overrides: Optional[Dict[Tuple[str, str], Dict[str, str]]] = None,
    ) -> None:
        self.ctx = ctx
        self.installed = installed
        self.declared = declared
        self.dep_overrides = dep_overrides or {}
        self.selected: Dict[str, _Selection] = {}
        self.failed = False

    def resolve_all(self) -> bool:
        for name in sorted(self.declared):
            requirement, registry_override = self.declared[name]
            registry = registry_override or self.ctx.default_registry
            if not self._resolve(name, requirement, registry, []):
                self.failed = True
        return not self.failed

    def _resolve(
        self,
        name: str,
        requirement: str,
        registry: str,
        path: List[str],
    ) -> bool:
        ctx = self.ctx
        if not _valid_name(name):
            ctx.diag(
                "E1201",
                name=name,
                requirement=requirement,
                registry=registry,
            )
            return False
        if not _valid_requirement(requirement):
            ctx.diag(
                "E1201",
                name=name,
                requirement=requirement,
                registry=registry,
            )
            return False
        if name in path:
            ctx.diag("E1205", chain=" -> ".join(path + [name]))
            return False
        if name in self.selected:
            existing = self.selected[name]
            if _satisfies(existing.version, requirement):
                return True
            ctx.diag(
                "E1204",
                name=name,
                requirement=requirement,
                selected=existing.version,
            )
            return False
        installed = self.installed.get(name)
        if (
            installed is not None
            and installed.valid
            and _satisfies(installed.version, requirement)
        ):
            dependencies = dict(installed.dependencies)
            self.selected[name] = _Selection(
                name=name,
                version=installed.version,
                requirement=requirement,
                registry=registry,
                entry={},
                dependencies=dependencies,
                from_installed=True,
                installed=installed,
            )
            for dep_name in sorted(dependencies):
                if not self._resolve(
                    dep_name, dependencies[dep_name], registry, path + [name]
                ):
                    return False
            return True
        index = ctx.index(registry)
        if index is None:
            return False
        packages = index.get("packages", {})
        package = packages.get(name)
        if not isinstance(package, dict):
            ctx.diag(
                "E1201", name=name, requirement=requirement, registry=registry
            )
            return False
        versions = package.get("versions", {})
        if not isinstance(versions, dict):
            ctx.diag(
                "E1202",
                name=name,
                source=registry,
                reason=f"package `{name}` has no `versions` map in the index",
            )
            return False
        version = _pick_version(versions, requirement)
        if version is None:
            ctx.diag(
                "E1201", name=name, requirement=requirement, registry=registry
            )
            return False
        entry = versions.get(version, {})
        if not isinstance(entry, dict):
            entry = {}
        override = self.dep_overrides.get((name, version))
        if override is not None:
            dependencies = dict(override)
        else:
            dependencies = _normalize_deps(entry.get("dependencies", {}))
        self.selected[name] = _Selection(
            name=name,
            version=version,
            requirement=requirement,
            registry=registry,
            entry=entry,
            dependencies=dependencies,
        )
        for dep_name in sorted(dependencies):
            if not self._resolve(
                dep_name, dependencies[dep_name], registry, path + [name]
            ):
                return False
        return True


def _offline_satisfied(
    declared: Dict[str, Tuple[str, Optional[str]]],
    installed: Dict[str, InstalledPackage],
) -> bool:
    """True when every declared package (+ transitive deps) is already valid."""
    seen: set = set()

    def check(name: str, requirement: str) -> bool:
        if not _valid_name(name) or not _valid_requirement(requirement):
            return False
        if name in seen:
            return False
        package = installed.get(name)
        if package is None or not package.valid:
            return False
        if not _satisfies(package.version, requirement):
            return False
        seen.add(name)
        for dep_name in sorted(package.dependencies):
            if not check(dep_name, package.dependencies[dep_name]):
                return False
        return True

    for name in sorted(declared):
        requirement = declared[name][0]
        if not check(name, requirement):
            return False
    return True


def _apply_install(
    ctx: _Ctx,
    installed: Dict[str, InstalledPackage],
    declared: Dict[str, Tuple[str, Optional[str]]],
) -> Dict[str, InstalledPackage]:
    """Resolve and install declared packages (lock already held)."""
    db_records = ctx.load_db()
    if db_records is None:
        return installed
    overrides: Dict[Tuple[str, str], Dict[str, str]] = {}
    selected: Dict[str, _Selection] = {}
    manifests: Dict[str, Dict[str, Any]] = {}
    archives: Dict[str, bytes] = {}
    for pass_index in range(3):
        resolver = _Resolver(ctx, installed, declared, overrides)
        if not resolver.resolve_all():
            return installed
        selected = resolver.selected
        manifests = {}
        archives = {}
        failed = False
        mismatch: Dict[Tuple[str, str], Dict[str, str]] = {}
        for name in sorted(selected):
            selection = selected[name]
            if selection.from_installed:
                continue
            fetched = ctx.fetch_lm(
                selection.name,
                selection.version,
                selection.registry,
                selection.entry,
            )
            if fetched is None:
                failed = True
                continue
            data, cache_path = fetched
            try:
                manifest, _payload = _validate_lm_bytes(data)
            except _LmError as exc:
                ctx.diag(
                    "E1203",
                    path=str(cache_path),
                    reason=f"{selection.name}-{selection.version}.lm: {exc.reason}",
                )
                try:
                    cache_path.unlink()
                except OSError:
                    pass
                failed = True
                continue
            if manifest["name"] != selection.name or manifest["version"] != selection.version:
                ctx.diag(
                    "E1203",
                    path=str(cache_path),
                    reason=(
                        f"manifest name/version ({manifest['name']}@"
                        f"{manifest['version']}) does not match the registry "
                        f"entry {selection.name}@{selection.version}"
                    ),
                )
                failed = True
                continue
            manifests[name] = manifest
            archives[name] = data
            manifest_deps = dict(manifest["dependencies"])
            if manifest_deps != selection.dependencies:
                mismatch[(name, selection.version)] = manifest_deps
        if failed:
            return installed
        if mismatch and pass_index < 2:
            overrides.update(mismatch)
            continue
        break
    records = dict(db_records)
    packages_dir = _venv_packages_dir(ctx.venv)
    for name in sorted(selected):
        selection = selected[name]
        if selection.from_installed:
            continue
        manifest = manifests.get(name)
        data = archives.get(name)
        if manifest is None or data is None:
            continue
        destination = packages_dir / name
        try:
            _payload_manifest, payload = _validate_lm_bytes(data)
            _extract_payload(payload, destination)
        except _LmError as exc:
            ctx.diag("E1203", path=str(destination), reason=exc.reason)
            continue
        except OSError as exc:
            ctx.diag(
                "E1206",
                path=str(destination),
                reason=f"cannot extract package `{name}` ({exc})",
            )
            continue
        records[name] = {
            "version": selection.version,
            "sha256": _sha256_hex(data),
            "source": selection.registry,
            "dependencies": dict(manifest["dependencies"]),
        }
    ctx.write_db(records)
    return installed_packages(ctx.config)


def ensure_installed(
    config: Any, bag: Optional[DiagnosticBag] = None
) -> Dict[str, InstalledPackage]:
    """Ensure the project's declared packages (and transitive deps) are installed.

    Up-to-date, valid installations are reused without any network access.
    Expected failures are appended to ``bag``; the map of available installed
    packages is returned in all cases.
    """
    active_bag = bag if bag is not None else DiagnosticBag()
    try:
        ctx = _Ctx(config, active_bag)
    except (OSError, TypeError, ValueError):  # pragma: no cover - defensive
        try:
            return installed_packages(config)
        except Exception:
            return {}
    declared = _declared_packages(config)
    installed = installed_packages(ctx.config)
    if not declared:
        return installed
    if _offline_satisfied(declared, installed):
        return installed
    try:
        ctx.venv.mkdir(parents=True, exist_ok=True)
        _venv_packages_dir(ctx.venv).mkdir(parents=True, exist_ok=True)
        (ctx.venv / "cache").mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        ctx.diag(
            "E1206",
            path=str(ctx.venv),
            reason=f"cannot create environment directory ({exc})",
        )
        return installed
    lock = _VenvLock(ctx.venv / "lock", ctx.timeout)
    if not lock.acquire():
        ctx.diag(
            "E1206",
            path=str(ctx.venv / "lock"),
            reason=(
                f"timed out waiting for the environment lock after "
                f"{ctx.timeout:g}s"
            ),
        )
        return installed
    try:
        result = _apply_install(ctx, installed_packages(ctx.config), declared)
        return result
    finally:
        lock.release()


# ---------------------------------------------------------------------------
# project.yml `packages` editing (comment-preserving)
# ---------------------------------------------------------------------------

_PACKAGES_KEY_RE = re.compile(r"""^(?:packages|"packages"|'packages')\s*:""")


def _format_packages_block(
    packages: Dict[str, Tuple[str, Optional[str]]]
) -> List[str]:
    if not packages:
        return ["packages: {}"]
    lines = ["packages:"]
    for name in sorted(packages):
        requirement, registry = packages[name]
        requirement_literal = json.dumps(requirement, ensure_ascii=False)
        if registry is None:
            lines.append(f"  {name}: {requirement_literal}")
        else:
            lines.append(f"  {name}:")
            lines.append(f"    version: {requirement_literal}")
            lines.append(
                f"    registry: {json.dumps(registry, ensure_ascii=False)}"
            )
    return lines


def _parse_packages_for_edit(
    text: str,
) -> Dict[str, Tuple[str, Optional[str]]]:
    """Parse ``packages`` from project.yml text; raise :class:`_EditError`."""
    from .yamlparse import YamlError, parse_yaml

    try:
        data = parse_yaml(text)
    except YamlError as exc:
        raise _EditError(
            f"project.yml is not valid YAML (line {exc.line}, column {exc.col}): "
            f"{exc.message}"
        )
    if not isinstance(data, dict):
        raise _EditError("project.yml must contain a top-level mapping")
    raw = data.get("packages")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise _EditError("`packages` must be a mapping of package name to requirement")
    return _normalize_package_entries(raw)


def _validate_edited_text(
    new_text: str, expected: Dict[str, Tuple[str, Optional[str]]]
) -> None:
    parsed = _parse_packages_for_edit(new_text)
    if parsed != expected:
        raise _EditError(
            "internal error: edited project.yml does not round-trip `packages`"
        )


def edit_project_packages(
    config_path: Any,
    packages: Dict[str, Tuple[str, Optional[str]]],
) -> str:
    """Return project.yml text with its ``packages`` section replaced.

    Comments outside the ``packages`` block are preserved.  Raises
    :class:`_EditError` without writing anything when the result would be
    invalid.
    """
    path = Path(config_path)
    try:
        original = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _EditError(f"cannot read project.yml ({exc})")
    # Validate the current document first.
    _parse_packages_for_edit(original)
    lines = original.splitlines()
    block_lines = _format_packages_block(packages)
    start: Optional[int] = None
    for index, line in enumerate(lines):
        if _PACKAGES_KEY_RE.match(line):
            start = index
            break
    if start is None:
        new_lines = list(lines)
        while new_lines and new_lines[-1].strip() == "":
            new_lines.pop()
        new_lines.extend(block_lines)
        new_text = "\n".join(new_lines) + "\n"
    else:
        end = start + 1
        while end < len(lines):
            line = lines[end]
            if line.strip() == "" or line[:1] in (" ", "\t"):
                end += 1
                continue
            break
        while end > start + 1 and lines[end - 1].strip() == "":
            end -= 1
        new_lines = lines[:start] + block_lines + lines[end:]
        new_text = "\n".join(new_lines) + "\n"
    _validate_edited_text(new_text, packages)
    return new_text


def _config_packages(path: Any) -> Dict[str, Tuple[str, Optional[str]]]:
    """Read ``packages`` from either flavour of the project config."""
    from pathlib import Path as _Path
    p = _Path(path)
    if config_dsl.is_lkc_path(p):
        return _normalize_package_entries(config_dsl.parse_config_packages(p))
    return _parse_packages_for_edit(p.read_text(encoding="utf-8"))


def _edit_config_packages(
    path: Any, packages: Dict[str, Tuple[str, Optional[str]]]
) -> str:
    """Rewrite ``packages`` in `.config.lk` (DSL) or project.yml (YAML)."""
    from pathlib import Path as _Path
    p = _Path(path)
    if config_dsl.is_lkc_path(p):
        mapping = {}
        for name, (requirement, registry) in packages.items():
            mapping[name] = ({"version": requirement, "registry": registry}
                             if registry is not None else requirement)
        return config_dsl.edit_lkc_packages(p, mapping)
    return edit_project_packages(p, packages)


def write_project_packages(
    config_path: Any, packages: Dict[str, Tuple[str, Optional[str]]]
) -> Optional[str]:
    """Atomically rewrite project.yml's ``packages`` section.

    Returns ``None`` on success or the error reason (file untouched).
    """
    path = Path(config_path)
    try:
        new_text = edit_project_packages(path, packages)
    except _EditError as exc:
        return exc.reason
    try:
        _atomic_write_text(path, new_text)
    except OSError as exc:
        return f"cannot write project.yml ({exc})"
    return None


# ---------------------------------------------------------------------------
# Publishing
# ---------------------------------------------------------------------------


@dataclass
class PublishResult:
    """Outcome of :func:`publish_package`."""

    name: str
    version: str
    registry: str
    kind: str = "local"
    target: str = ""
    pr_url: Optional[str] = None
    branch: Optional[str] = None
    dry_run: bool = False


class _GitHubError(Exception):
    pass


def _is_remote_registry(registry: str) -> bool:
    return str(registry).startswith(("http://", "https://"))


def _publish_local(
    ctx: _Ctx,
    manifest: Dict[str, Any],
    data: bytes,
    registry: str,
    *,
    force: bool,
    dry_run: bool,
) -> Optional[PublishResult]:
    registry_dir = _local_registry_dir(registry, ctx.root)
    name = manifest["name"]
    version = manifest["version"]
    target = registry_dir / "packages" / name / f"{name}-{version}.lm"
    index_path = registry_dir / "index.json"
    index: Dict[str, Any]
    if index_path.is_file():
        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            ctx.diag(
                "E1202",
                name="registry",
                source=registry,
                reason=f"invalid index.json in local registry: {exc}",
            )
            return None
        try:
            _validate_index(index)
        except _LmError as exc:
            ctx.diag(
                "E1202",
                name="registry",
                source=registry,
                reason=f"invalid index.json in local registry: {exc.reason}",
            )
            return None
    else:
        index = {
            "format": _INDEX_FORMAT,
            "format_version": _INDEX_FORMAT_VERSION,
            "packages": {},
        }
    packages = index.setdefault("packages", {})
    package_entry = packages.get(name)
    existing_versions = (
        package_entry.get("versions", {})
        if isinstance(package_entry, dict)
        else {}
    )
    already = version in existing_versions or target.exists()
    if already and not force:
        ctx.diag(
            "E1203",
            path=str(target),
            reason=(
                f"{name}@{version} is already published in this registry "
                "(use --force to overwrite)"
            ),
        )
        return None
    if dry_run:
        return PublishResult(
            name=name,
            version=version,
            registry=registry,
            kind="local",
            target=str(target),
            dry_run=True,
        )
    if not isinstance(package_entry, dict):
        package_entry = {}
        packages[name] = package_entry
    versions = package_entry.setdefault("versions", {})
    if not isinstance(versions, dict):
        versions = {}
        package_entry["versions"] = versions
    description = manifest.get("description", "")
    if description:
        package_entry["description"] = description
    authors = manifest.get("authors", [])
    versions[version] = {
        "file": f"packages/{name}/{name}-{version}.lm",
        "sha256": _sha256_hex(data),
        "dependencies": dict(manifest.get("dependencies", {})),
        "description": description,
        "authors": list(authors),
        "larkin": manifest.get("larkin", ""),
    }
    try:
        _atomic_write_bytes(target, data)
        _atomic_write_text(
            index_path, json.dumps(index, indent=2, sort_keys=True) + "\n"
        )
    except OSError as exc:
        ctx.diag(
            "E1206",
            path=str(target),
            reason=f"cannot publish to local registry ({exc})",
        )
        return None
    return PublishResult(
        name=name,
        version=version,
        registry=registry,
        kind="local",
        target=str(target),
        dry_run=False,
    )


def _github_request(
    method: str,
    url: str,
    token: Optional[str],
    payload: Optional[Dict[str, Any]] = None,
    timeout: float = 30.0,
) -> Any:
    headers = {
        "User-Agent": _user_agent(),
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            if not body.strip():
                return None
            try:
                return json.loads(body)
            except ValueError:
                return body
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:  # pragma: no cover - defensive
            detail = ""
        raise _GitHubError(f"GitHub API {method} {url} failed: HTTP {exc.code} {detail}")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise _GitHubError(f"GitHub API {method} {url} failed: {exc}")


def _publish_github(
    ctx: _Ctx,
    manifest: Dict[str, Any],
    data: bytes,
    registry: str,
    *,
    token: Optional[str],
    message: str,
    force: bool,
    dry_run: bool,
) -> Optional[PublishResult]:
    name = manifest["name"]
    version = manifest["version"]
    base = registry.rstrip("/")
    match = _RAW_GITHUB_RE.match(base)
    if match is None:
        ctx.diag(
            "E1202",
            name=name,
            source=registry,
            reason=(
                "publishing to this HTTP registry is not supported; use a "
                "local registry directory or a GitHub raw registry "
                "(https://raw.githubusercontent.com/<owner>/<repo>/<branch>)"
            ),
        )
        return None
    owner, repo, branch = match.groups()
    if dry_run:
        return PublishResult(
            name=name,
            version=version,
            registry=registry,
            kind="github",
            target=f"{owner}/{repo}@{branch}",
            dry_run=True,
        )
    if not token:
        ctx.diag(
            "E1202",
            name=name,
            source=registry,
            reason=(
                "a GitHub token is required to publish remotely; pass --token "
                "or set GITHUB_TOKEN / GH_TOKEN"
            ),
        )
        return None
    api = "https://api.github.com"
    timeout = ctx.timeout
    branch_name = (
        f"lmm/{name}-{version}-{int(time.time())}-{uuid.uuid4().hex[:6]}"
    )
    title = message or f"Add package {name} {version}"
    body_text = message or f"Publish `{name}` version `{version}` via lmm."
    try:
        user = _github_request("GET", f"{api}/user", token, timeout=timeout)
        fork_owner = user.get("login") if isinstance(user, dict) else None
        if not fork_owner:
            raise _GitHubError("cannot determine GitHub user from token")
        try:
            _github_request(
                "POST",
                f"{api}/repos/{owner}/{repo}/forks",
                token,
                {"default_branch_only": True},
                timeout=timeout,
            )
        except _GitHubError as exc:
            # A fork may already exist; that is fine.
            if "HTTP 422" not in str(exc):
                raise
        ref = _github_request(
            "GET",
            f"{api}/repos/{owner}/{repo}/git/ref/heads/{branch}",
            token,
            timeout=timeout,
        )
        base_sha = (
            ref.get("object", {}).get("sha")
            if isinstance(ref, dict)
            else None
        )
        if not base_sha:
            raise _GitHubError(f"cannot resolve base branch `{branch}`")
        # Make sure the fork is at the same commit as upstream before branching,
        # otherwise the index fetched below (from upstream) would conflict with
        # an older fork history when the pull request is merged.
        try:
            _github_request(
                "PATCH",
                f"{api}/repos/{fork_owner}/{repo}/git/refs/heads/{branch}",
                token,
                {"sha": base_sha, "force": False},
                timeout=timeout,
            )
        except _GitHubError as exc:
            # When publishing directly to a repository the token can write to
            # (fork_owner == owner), the base branch is already at base_sha; a
            # protected branch may reject the no-op PATCH, which is harmless.
            if fork_owner != owner:
                raise _GitHubError(
                    f"cannot synchronize your fork's `{branch}` branch with "
                    f"upstream; merge or reset the fork and retry ({exc})"
                )
        try:
            _github_request(
                "POST",
                f"{api}/repos/{fork_owner}/{repo}/git/refs",
                token,
                {"ref": f"refs/heads/{branch_name}", "sha": base_sha},
                timeout=timeout,
            )
        except _GitHubError as exc:
            raise _GitHubError(
                f"cannot create publish branch `{branch_name}`: {exc}"
            )
        # Read the *current* upstream index through the contents API rather
        # than a raw/CDN URL: raw caches can lag behind a just-merged package
        # PR, and publishing on top of a stale index would drop other packages
        # from the registry.
        index: Optional[Dict[str, Any]] = None
        try:
            current = _github_request(
                "GET",
                f"{api}/repos/{owner}/{repo}/contents/index.json?ref={branch}",
                token,
                timeout=timeout,
            )
            if isinstance(current, dict) and current.get("content"):
                decoded = base64.b64decode(current["content"]).decode("utf-8")
                index = json.loads(decoded)
                _validate_index(index)
            else:
                index = {
                    "format": _INDEX_FORMAT,
                    "format_version": _INDEX_FORMAT_VERSION,
                    "packages": {},
                }
        except _GitHubError as exc:
            if "HTTP 404" in str(exc):
                index = {
                    "format": _INDEX_FORMAT,
                    "format_version": _INDEX_FORMAT_VERSION,
                    "packages": {},
                }
            else:
                raise _GitHubError(f"cannot read remote index: {exc}")
        except (OSError, ValueError) as exc:
            raise _GitHubError(f"cannot read remote index: {exc}")
        if index is None:
            raise _GitHubError("cannot read remote index")
        packages = index.setdefault("packages", {})
        package_entry = packages.get(name)
        if not isinstance(package_entry, dict):
            package_entry = {}
            packages[name] = package_entry
        versions = package_entry.setdefault("versions", {})
        if version in versions and not force:
            raise _GitHubError(
                f"{name}@{version} already exists in the registry (use --force)"
            )
        description = manifest.get("description", "")
        if description:
            package_entry["description"] = description
        versions[version] = {
            "file": f"packages/{name}/{name}-{version}.lm",
            "sha256": _sha256_hex(data),
            "dependencies": dict(manifest.get("dependencies", {})),
            "description": description,
            "authors": list(manifest.get("authors", [])),
            "larkin": manifest.get("larkin", ""),
        }

        def put_file(relative: str, content: bytes, commit_message: str) -> None:
            url = f"{api}/repos/{fork_owner}/{repo}/contents/{relative}"
            payload: Dict[str, Any] = {
                "message": commit_message,
                "content": base64.b64encode(content).decode("ascii"),
                "branch": branch_name,
            }
            try:
                _github_request("PUT", url, token, payload, timeout=timeout)
            except _GitHubError:
                current = _github_request(
                    "GET", f"{url}?ref={branch_name}", token, timeout=timeout
                )
                if isinstance(current, dict) and current.get("sha"):
                    payload["sha"] = current["sha"]
                    _github_request("PUT", url, token, payload, timeout=timeout)
                else:
                    raise

        put_file(
            f"packages/{name}/{name}-{version}.lm",
            data,
            f"Add {name}-{version}.lm",
        )
        put_file(
            "index.json",
            (json.dumps(index, indent=2, sort_keys=True) + "\n").encode("utf-8"),
            f"Update index for {name} {version}",
        )
        pull = _github_request(
            "POST",
            f"{api}/repos/{owner}/{repo}/pulls",
            token,
            {
                "title": title,
                "head": f"{fork_owner}:{branch_name}",
                "base": branch,
                "body": body_text,
            },
            timeout=timeout,
        )
        pr_url = pull.get("html_url") if isinstance(pull, dict) else None
        return PublishResult(
            name=name,
            version=version,
            registry=registry,
            kind="github",
            target=registry,
            pr_url=pr_url,
            branch=branch_name,
            dry_run=False,
        )
    except _GitHubError as exc:
        ctx.diag(
            "E1202", name=name, source=registry, reason=str(exc)
        )
        return None


def publish_package(
    package_file: Any,
    registry: Optional[str] = None,
    *,
    token: Optional[str] = None,
    message: str = "",
    force: bool = False,
    dry_run: bool = False,
    bag: Optional[DiagnosticBag] = None,
    config: Any = None,
) -> Optional[PublishResult]:
    """Publish a built ``.lm`` file to a local or GitHub registry.

    ``dry_run`` validates the archive and computes the target without any
    network request and without requiring a token.
    """
    active_bag = bag if bag is not None else DiagnosticBag()
    path = Path(package_file)
    try:
        data = path.read_bytes()
    except OSError as exc:
        active_bag.add(
            "E1203",
            synthetic_span(str(path)),
            path=str(path),
            reason=f"cannot read package file ({exc})",
        )
        return None
    try:
        manifest, _payload = _validate_lm_bytes(data)
    except _LmError as exc:
        active_bag.add(
            "E1203",
            synthetic_span(str(path)),
            path=str(path),
            reason=exc.reason,
        )
        return None
    if config is None:
        from . import project as project_module

        root = path.parent
        try:
            config = project_module.default_config(root)
        except Exception:  # pragma: no cover - defensive
            config = types.SimpleNamespace(
                root=root, config_path=None, packages={}, raw={}, lmm=None
            )
    ctx = _Ctx(config, active_bag)
    target_registry = registry or ctx.default_registry
    if _is_remote_registry(target_registry):
        return _publish_github(
            ctx,
            manifest,
            data,
            target_registry,
            token=token,
            message=message,
            force=force,
            dry_run=dry_run,
        )
    return _publish_local(
        ctx,
        manifest,
        data,
        target_registry,
        force=force,
        dry_run=dry_run,
    )


# ---------------------------------------------------------------------------
# Command line interface
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "-C",
        "--project",
        dest="project",
        default=argparse.SUPPRESS,
        metavar="PATH",
        help="project root (default: current directory)",
    )
    common.add_argument(
        "--registry",
        dest="registry",
        default=argparse.SUPPRESS,
        metavar="URL",
        help="package registry (local directory, file:// or http(s) URL)",
    )
    common.add_argument(
        "--venv",
        dest="venv",
        default=argparse.SUPPRESS,
        metavar="PATH",
        help="environment directory (default: .larkin-venv)",
    )
    common.add_argument(
        "--lang",
        choices=("en", "zh"),
        default=argparse.SUPPRESS,
        help="diagnostic language",
    )
    common.add_argument(
        "--color",
        choices=("auto", "always", "never"),
        default=argparse.SUPPRESS,
        help="colour output",
    )
    common.add_argument(
        "--token",
        dest="token",
        default=argparse.SUPPRESS,
        metavar="TOKEN",
        help="GitHub token for `publish` (default: GITHUB_TOKEN / GH_TOKEN)",
    )
    common.add_argument(
        "--json",
        dest="json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="machine-readable JSON output",
    )
    common.add_argument(
        "--version",
        dest="show_version",
        action="store_true",
        default=argparse.SUPPRESS,
        help="print the lmm version and exit",
    )
    parser = argparse.ArgumentParser(
        prog="lmm",
        description="Larkin Module Manager: package, install and publish Larkin modules",
        parents=[common],
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    subparsers.add_parser(
        "install", parents=[common], help="install the project's declared packages"
    )

    add = subparsers.add_parser(
        "add", parents=[common], help="add a package to project.yml and install it"
    )
    add.add_argument("name", metavar="NAME[@VERSION]", help="package name and optional version")

    remove = subparsers.add_parser(
        "remove",
        aliases=["rm", "uninstall"],
        parents=[common],
        help="remove a package from project.yml and the environment",
    )
    remove.add_argument("name", metavar="NAME", help="package name")

    subparsers.add_parser(
        "list", parents=[common], help="list installed packages"
    )

    search = subparsers.add_parser(
        "search", parents=[common], help="search the registry index"
    )
    search.add_argument("query", nargs="?", default=None, help="name/description filter")

    info = subparsers.add_parser(
        "info", parents=[common], help="show registry information for a package"
    )
    info.add_argument("name", metavar="NAME[@VERSION]", help="package name and optional version")

    pack = subparsers.add_parser(
        "pack", parents=[common], help="build a .lm package archive from a project"
    )
    pack.add_argument("path", nargs="?", default=".", help="project directory")
    pack.add_argument("-o", "--output", default=None, help="output .lm path")

    publish = subparsers.add_parser(
        "publish", parents=[common], help="publish a .lm package to a registry"
    )
    publish.add_argument(
        "path", nargs="?", default=None, help="project directory or .lm file"
    )
    publish.add_argument("--file", default=None, help="pre-built .lm file to publish")
    publish.add_argument("--dry-run", action="store_true", help="show what would happen")
    publish.add_argument("--force", action="store_true", help="overwrite an existing version")
    publish.add_argument("-m", "--message", default="", help="commit/PR message")
    return parser


def _normalize_registry_argument(value: str) -> str:
    text = str(value).strip()
    if text.startswith(("http://", "https://", "file://")):
        return text
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = Path(os.getcwd()) / candidate
    return str(_abs(candidate))


def _apply_explicit(config: Any, namespace: argparse.Namespace) -> Any:
    """Attach ``--registry`` / ``--venv`` overrides to a config view."""
    explicit: Dict[str, Any] = dict(getattr(config, "_lmm_explicit", {}) or {})
    registry = getattr(namespace, "registry", None)
    if registry:
        explicit["registry"] = _normalize_registry_argument(registry)
    venv = getattr(namespace, "venv", None)
    if venv:
        candidate = Path(venv).expanduser()
        if not candidate.is_absolute():
            candidate = Path(os.getcwd()) / candidate
        explicit["venv"] = str(_abs(candidate))
    try:
        config._lmm_explicit = explicit
    except AttributeError:  # pragma: no cover - defensive
        config = _clone_config(config)
        config._lmm_explicit = explicit
    return config


class _Cli:
    """Implementation of the lmm subcommands."""

    def __init__(self, namespace: argparse.Namespace, renderer: Renderer) -> None:
        self.ns = namespace
        self.renderer = renderer

    # -- diagnostics ---------------------------------------------------
    def report(self, bag: DiagnosticBag) -> bool:
        diagnostics = bag.sorted()
        if diagnostics:
            print(self.renderer.render_all(diagnostics), file=sys.stderr)
        errors = sum(
            1 for d in diagnostics if d.effective_severity == "error"
        )
        warnings = sum(
            1 for d in diagnostics if d.effective_severity == "warning"
        )
        if errors:
            print("", file=sys.stderr)
            print(self.renderer.footer(diagnostics), file=sys.stderr)
            return True
        if warnings:
            print(self.renderer.footer(diagnostics), file=sys.stderr)
        return False

    # -- config loading ------------------------------------------------
    def project_argument(self) -> str:
        return getattr(self.ns, "project", None) or "."

    def load_config(
        self,
        bag: DiagnosticBag,
        *,
        require_project: bool,
        path_override: Optional[str] = None,
    ) -> Any:
        from . import project as project_module

        raw_path = path_override or self.project_argument()
        path = Path(raw_path).expanduser()
        if not path.is_absolute():
            path = Path(os.getcwd()) / path
        if path.is_file():
            if path.name == project_module.CONFIG_FILENAME:
                root = path.parent
            else:
                found = project_module.find_project(path.parent)
                root = found if found is not None else path.parent
        else:
            found = project_module.find_project(path) if path.is_dir() else None
            root = found if found is not None else path
        temporary = DiagnosticBag()
        config = project_module.load_project_for_target(root, temporary)
        has_missing = any(d.code == "E0601" for d in temporary.diagnostics)
        if require_project:
            for diag in temporary.diagnostics:
                if diag.code in ("E0601", "E0602", "E0603", "E0611"):
                    bag.diagnostics.append(diag)
            return config
        if has_missing:
            return project_module.default_config(root)
        return config

    def with_overrides(self, config: Any) -> Any:
        view = _clone_config(config)
        return _apply_explicit(view, self.ns)

    # -- helpers -------------------------------------------------------
    def _json(self, payload: Any) -> None:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))

    def _installed_json(self, packages: Dict[str, InstalledPackage]) -> Dict[str, Any]:
        return {
            name: {
                "version": package.version,
                "sha256": package.sha256,
                "path": str(package.path),
                "source": package.source,
                "dependencies": dict(package.dependencies),
            }
            for name, package in sorted(packages.items())
        }

    def _token(self) -> Optional[str]:
        token = getattr(self.ns, "token", None)
        if token:
            return token
        return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    # -- commands ------------------------------------------------------
    def cmd_install(self) -> int:
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=True)
        if self.report(bag):
            return 1
        config = self.with_overrides(config)
        before = installed_packages(config)
        bag = DiagnosticBag()
        after = ensure_installed(config, bag)
        failed = self.report(bag)
        prune_failed = False
        if not failed:
            # `lmm install` syncs the environment: packages that are no longer
            # declared or reachable from the declared set are pruned.  When the
            # install failed nothing is removed (no destructive partial prune).
            reachable = self._reachable(config, after)
            prune_bag = DiagnosticBag()
            self._prune(config, after, reachable, prune_bag)
            prune_failed = self.report(prune_bag)
            if prune_failed or any(name not in reachable for name in after):
                after = installed_packages(config)
        fresh = sorted(
            name
            for name in after
            if name not in before or before[name].version != after[name].version
        )
        pruned = sorted(name for name in before if name not in after)
        if getattr(self.ns, "json", False):
            self._json(
                {
                    "installed": [
                        {"name": name, "version": after[name].version}
                        for name in fresh
                    ],
                    "pruned": [
                        {"name": name, "version": before[name].version}
                        for name in pruned
                    ],
                    "packages": self._installed_json(after),
                }
            )
        else:
            for name in fresh:
                print(f"installed {name} {after[name].version}")
            for name in pruned:
                print(f"pruned {name} {before[name].version}")
            if not fresh and not pruned:
                print("all packages are up to date")
        return 1 if (failed or prune_failed) else 0

    def cmd_add(self) -> int:
        raw_spec = str(self.ns.name)
        if "@" in raw_spec:
            name, requirement = raw_spec.rsplit("@", 1)
            if not requirement:
                requirement = "*"
        else:
            name, requirement = raw_spec, "*"
        if not _valid_name(name):
            print(
                f"error: invalid package name {name!r} "
                "(names must match [a-z][a-z0-9_]*)",
                file=sys.stderr,
            )
            return 2
        if not _valid_requirement(requirement):
            print(
                f"error: invalid version requirement {requirement!r} "
                "(use an exact version, `*` or `latest`)",
                file=sys.stderr,
            )
            return 2
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=True)
        if self.report(bag):
            return 1
        config_path = getattr(config, "config_path", None)
        if config_path is None:
            print("error: project.yml not found", file=sys.stderr)
            return 1
        config_path = Path(config_path)
        try:
            text = config_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {config_path}: {exc}", file=sys.stderr)
            return 1
        try:
            existing = _config_packages(config_path)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        explicit_registry = getattr(self.ns, "registry", None)
        old_entry = existing.get(name)
        if explicit_registry:
            registry: Optional[str] = _normalize_registry_argument(explicit_registry)
        elif old_entry is not None:
            registry = old_entry[1]
        else:
            registry = None
        root_registry = _default_registry(config)
        store_registry: Optional[str]
        if registry is not None and _canon_registry(registry) != _canon_registry(root_registry):
            store_registry = registry
        else:
            store_registry = None
        new_packages = dict(existing)
        new_packages[name] = (requirement, store_registry)
        try:
            new_text = _edit_config_packages(config_path, new_packages)
        except (ValueError, _EditError) as exc:
            reason = getattr(exc, "reason", str(exc))
            print(f"error: {reason}", file=sys.stderr)
            return 1
        try:
            _atomic_write_text(config_path, new_text)
        except OSError as exc:
            print(f"error: cannot write {config_path}: {exc}", file=sys.stderr)
            return 1
        updated = {
            pkg_name: types.SimpleNamespace(
                name=pkg_name, version=req, registry=reg
            )
            for pkg_name, (req, reg) in new_packages.items()
        }
        updated_config = self.with_overrides(_clone_config(config, updated))
        before = installed_packages(updated_config)
        ensure_bag = DiagnosticBag()
        after = ensure_installed(updated_config, ensure_bag)
        failed = self.report(ensure_bag)
        fresh = sorted(
            pkg_name
            for pkg_name in after
            if pkg_name not in before
            or before[pkg_name].version != after[pkg_name].version
        )
        if getattr(self.ns, "json", False):
            self._json(
                {
                    "added": {"name": name, "requirement": requirement},
                    "installed": [
                        {"name": pkg_name, "version": after[pkg_name].version}
                        for pkg_name in fresh
                    ],
                    "packages": self._installed_json(after),
                }
            )
        else:
            print(f"added {name} {requirement}")
            for pkg_name in fresh:
                print(f"installed {pkg_name} {after[pkg_name].version}")
        return 1 if failed else 0

    def cmd_remove(self) -> int:
        name = str(self.ns.name)
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=True)
        if self.report(bag):
            return 1
        config_path = getattr(config, "config_path", None)
        if config_path is None:
            print("error: project.yml not found", file=sys.stderr)
            return 1
        config_path = Path(config_path)
        try:
            text = config_path.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot read {config_path}: {exc}", file=sys.stderr)
            return 1
        try:
            existing = _config_packages(config_path)
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if name not in existing:
            print(
                f"error: package `{name}` is not declared in project.yml",
                file=sys.stderr,
            )
            return 1
        new_packages = dict(existing)
        del new_packages[name]
        try:
            new_text = _edit_config_packages(config_path, new_packages)
        except (ValueError, _EditError) as exc:
            reason = getattr(exc, "reason", str(exc))
            print(f"error: {reason}", file=sys.stderr)
            return 1
        try:
            _atomic_write_text(config_path, new_text)
        except OSError as exc:
            print(f"error: cannot write {config_path}: {exc}", file=sys.stderr)
            return 1
        updated = {
            pkg_name: types.SimpleNamespace(
                name=pkg_name, version=req, registry=reg
            )
            for pkg_name, (req, reg) in new_packages.items()
        }
        updated_config = self.with_overrides(_clone_config(config, updated))
        ensure_bag = DiagnosticBag()
        if updated:
            ensure_installed(updated_config, ensure_bag)
        sync_failed = self.report(ensure_bag)
        installed = installed_packages(updated_config)
        reachable = self._reachable(updated_config, installed)
        if sync_failed:
            keep = set(installed)
            if name not in reachable:
                keep.discard(name)
        else:
            keep = set(reachable)
        prune_bag = DiagnosticBag()
        self._prune(updated_config, installed, keep, prune_bag)
        prune_failed = self.report(prune_bag)
        if getattr(self.ns, "json", False):
            self._json(
                {
                    "removed": name,
                    "packages": self._installed_json(
                        installed_packages(updated_config)
                    ),
                }
            )
        else:
            print(f"removed {name}")
        return 1 if (sync_failed or prune_failed) else 0

    @staticmethod
    def _reachable(
        config: Any, installed: Dict[str, InstalledPackage]
    ) -> set:
        declared = _declared_packages(config)
        stack = list(declared)
        seen: set = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            package = installed.get(current)
            if package is not None:
                stack.extend(package.dependencies)
        return seen

    def _prune(
        self,
        config: Any,
        installed: Dict[str, InstalledPackage],
        keep: set,
        bag: DiagnosticBag,
    ) -> bool:
        venv = venv_root(config)
        ctx = _Ctx(config, bag)
        records = ctx.load_db()
        if records is None:
            return False
        changed = False
        for pkg_name in sorted(installed):
            if pkg_name in keep:
                continue
            destination = _venv_packages_dir(venv) / pkg_name
            try:
                if destination.exists():
                    shutil.rmtree(destination)
            except OSError as exc:
                ctx.diag(
                    "E1206",
                    path=str(destination),
                    reason=f"cannot remove package directory ({exc})",
                )
                continue
            if pkg_name in records:
                records.pop(pkg_name, None)
                changed = True
            changed = True
        if changed:
            ctx.write_db(records)
        return bool(bag.errors)

    def cmd_list(self) -> int:
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=False)
        config = self.with_overrides(config)
        installed = installed_packages(config)
        if getattr(self.ns, "json", False):
            self._json({"packages": self._installed_json(installed)})
            return 0
        if not installed:
            print("no packages installed")
            return 0
        for name, package in sorted(installed.items()):
            print(f"{name} {package.version}")
        return 0

    def cmd_search(self) -> int:
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=False)
        config = self.with_overrides(config)
        ctx = _Ctx(config, bag)
        registry = ctx.default_registry
        index = ctx.index(registry)
        if index is None:
            self.report(bag)
            return 1
        if self.report(bag):
            return 1
        query = (getattr(self.ns, "query", None) or "").strip().lower()
        rows: List[Dict[str, Any]] = []
        for name in sorted(index.get("packages", {})):
            package = index["packages"][name]
            description = ""
            if isinstance(package, dict) and isinstance(
                package.get("description"), str
            ):
                description = package["description"]
            versions = package.get("versions", {}) if isinstance(package, dict) else {}
            version_list = sorted(versions, key=_version_key)
            latest = version_list[-1] if version_list else ""
            if query and query not in name.lower() and query not in description.lower():
                continue
            rows.append(
                {
                    "name": name,
                    "description": description,
                    "versions": version_list,
                    "latest": latest,
                }
            )
        if getattr(self.ns, "json", False):
            self._json({"registry": registry, "packages": rows})
            return 0
        if not rows:
            print("no matching packages")
            return 0
        for row in rows:
            description = f" - {row['description']}" if row["description"] else ""
            print(f"{row['name']} {row['latest']}{description}")
        return 0

    def cmd_info(self) -> int:
        raw_spec = str(self.ns.name)
        if "@" in raw_spec:
            name, requirement = raw_spec.rsplit("@", 1)
            if not requirement:
                requirement = "*"
        else:
            name, requirement = raw_spec, "*"
        bag = DiagnosticBag()
        config = self.load_config(bag, require_project=False)
        config = self.with_overrides(config)
        ctx = _Ctx(config, bag)
        registry = ctx.default_registry
        index = ctx.index(registry)
        if index is None:
            self.report(bag)
            return 1
        if self.report(bag):
            return 1
        package = index.get("packages", {}).get(name)
        if not isinstance(package, dict):
            ctx.diag("E1201", name=name, requirement=requirement, registry=registry)
            self.report(bag)
            return 1
        versions = package.get("versions", {})
        if not isinstance(versions, dict):
            versions = {}
        version_list = sorted(versions, key=_version_key)
        selected = _pick_version(versions, requirement)
        if selected is None:
            ctx.diag("E1201", name=name, requirement=requirement, registry=registry)
            self.report(bag)
            return 1
        entry = versions.get(selected, {})
        if not isinstance(entry, dict):
            entry = {}
        description = package.get("description", "")
        if not isinstance(description, str):
            description = ""
        latest = version_list[-1] if version_list else ""
        dependencies = _normalize_deps(entry.get("dependencies", {}))
        if getattr(self.ns, "json", False):
            self._json(
                {
                    "name": name,
                    "description": description,
                    "latest": latest,
                    "versions": version_list,
                    "selected": selected,
                    "dependencies": dependencies,
                    "registry": registry,
                }
            )
            return 0
        print(f"name: {name}")
        print(f"description: {description}")
        print(f"latest: {latest}")
        print(f"versions: {', '.join(version_list)}")
        print(f"selected: {selected}")
        if dependencies:
            rendered = ", ".join(
                f"{dep} {req}" for dep, req in sorted(dependencies.items())
            )
        else:
            rendered = "(none)"
        print(f"dependencies: {rendered}")
        return 0

    def cmd_pack(self) -> int:
        bag = DiagnosticBag()
        output = getattr(self.ns, "output", None)
        destination = pack_project(getattr(self.ns, "path", ".") or ".", output, bag)
        failed = self.report(bag)
        if destination is None or failed:
            return 1
        if getattr(self.ns, "json", False):
            self._json({"packed": str(destination)})
        else:
            print(f"packed {destination}")
        return 0

    def cmd_publish(self) -> int:
        bag = DiagnosticBag()
        file_argument = getattr(self.ns, "file", None)
        project_path = getattr(self.ns, "path", None)
        if file_argument:
            package_file = Path(file_argument).expanduser()
            if not package_file.is_absolute():
                package_file = Path(os.getcwd()) / package_file
        elif project_path and str(project_path).endswith(".lm"):
            package_file = Path(project_path).expanduser()
            if not package_file.is_absolute():
                package_file = Path(os.getcwd()) / package_file
        else:
            package_file = pack_project(project_path or ".", None, bag)
            if package_file is None:
                self.report(bag)
                return 1
        # Load the project config (if any) for lmm defaults; never fatal here.
        config_bag = DiagnosticBag()
        config_source = self.project_argument()
        if project_path and not file_argument:
            config_source = str(project_path)
        config = self.load_config(
            config_bag, require_project=False, path_override=config_source
        )
        config = self.with_overrides(config)
        dry_run = bool(getattr(self.ns, "dry_run", False))
        result = publish_package(
            package_file,
            registry=None,
            token=self._token(),
            message=getattr(self.ns, "message", "") or "",
            force=bool(getattr(self.ns, "force", False)),
            dry_run=dry_run,
            bag=bag,
            config=config,
        )
        failed = self.report(bag)
        if result is None or failed:
            return 1
        if getattr(self.ns, "json", False):
            self._json(
                {
                    "name": result.name,
                    "version": result.version,
                    "registry": result.registry,
                    "kind": result.kind,
                    "target": result.target,
                    "pr_url": result.pr_url,
                    "dry_run": result.dry_run,
                }
            )
            return 0
        if result.dry_run:
            print(
                f"dry-run: would publish {result.name}@{result.version} "
                f"to {result.target}"
            )
            return 0
        if result.kind == "github":
            print(f"published {result.name}@{result.version}")
            if result.pr_url:
                print(result.pr_url)
            return 0
        print(f"published {result.name}@{result.version} to {result.target}")
        return 0


#: Aliases mapping command-line spellings to handler method suffixes.
_COMMAND_ALIASES = {"rm": "remove", "uninstall": "remove"}

_LARKIN_VALUE_OPTIONS = {
    "--lang",
    "--color",
    "-C",
    "--project",
    "--registry",
    "--venv",
    "--token",
}
_LARKIN_FLAG_OPTIONS = {"--json", "--version", "--verbose"}


def _strip_lmm_prefix(arguments: List[str]) -> List[str]:
    """Drop a dispatch ``lmm`` token (e.g. ``larkin --lang en lmm install``)."""
    if not arguments:
        return arguments
    if arguments[0] == "lmm":
        return arguments[1:]
    if "lmm" not in arguments:
        return arguments
    index = arguments.index("lmm")
    position = 0
    while position < index:
        token = arguments[position]
        if token in _LARKIN_VALUE_OPTIONS:
            position += 2
            continue
        if token in _LARKIN_FLAG_OPTIONS:
            position += 1
            continue
        if "=" in token and token.split("=", 1)[0] in _LARKIN_VALUE_OPTIONS:
            position += 1
            continue
        return arguments
    return arguments[:index] + arguments[index + 1:]


def main(
    argv: Optional[List[str]] = None,
    *,
    lang: Optional[str] = None,
    color: Optional[str] = None,
) -> int:
    """Entry point for ``lmm`` and ``larkin lmm``; returns the exit code."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    arguments = _strip_lmm_prefix(arguments)
    parser = _build_parser()
    try:
        namespace = parser.parse_args(arguments)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        return 2
    if getattr(namespace, "show_version", False):
        print(f"lmm {_tool_version()}")
        return 0
    if not getattr(namespace, "command", None):
        parser.print_help()
        return 0
    effective_lang = getattr(namespace, "lang", None) or lang
    effective_color = getattr(namespace, "color", None) or color or ColorMode.AUTO
    try:
        resolved_lang = resolve_language(effective_lang, None, None)
    except ValueError:
        resolved_lang = effective_lang or "en"
    i18n = I18n(resolved_lang)
    try:
        renderer = Renderer(i18n, effective_color, stream=sys.stderr)
    except TypeError:  # pragma: no cover - defensive for older Renderer
        renderer = Renderer(i18n, effective_color)
    command = _COMMAND_ALIASES.get(namespace.command, namespace.command)
    handler_name = "cmd_" + command.replace("-", "_")
    runner = _Cli(namespace, renderer)
    handler = getattr(runner, handler_name, None)
    if handler is None:  # pragma: no cover - argparse guards choices
        parser.print_help()
        return 2
    try:
        return int(handler())
    except KeyboardInterrupt:  # pragma: no cover - interactive
        return 130
    except BrokenPipeError:  # pragma: no cover - piped output closed
        return 1
    except Exception as exc:  # noqa: BLE001 - report internal errors cleanly
        print(f"error: internal lmm error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def cli_main(
    argv: Optional[List[str]] = None,
    *,
    lang: Optional[str] = None,
    color: Optional[str] = None,
) -> int:
    """Alias for :func:`main` (used by ``larkin lmm``)."""
    return main(argv, lang=lang, color=color)


if __name__ == "__main__":  # pragma: no cover - direct execution
    sys.exit(main())

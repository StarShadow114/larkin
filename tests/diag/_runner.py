"""Shared pipeline for the diagnostic snapshot harness.

Both ``ci/update-snapshots.py`` and ``tests/diag/test_diagnostics.py`` import
this module, so the snapshots that are generated are exactly the output the
tests compare against.  The harness drives the real command line interface in
a subprocess (``python3 -m larkin check|run|build``), captures *stderr* and
normalises the unstable parts (absolute temporary paths, CR/LF, trailing
spaces).

Cases
-----
Every case is ``tests/diag/cases/<CODE>.lk`` (one trigger program per
diagnostic code, filename == code).  A case that needs extra modules ships
companion files named ``<CODE>__<segments joined by `__`>.lk``; for example
``E5002__util__math.lk`` is materialised as ``util/math.lk`` in the temporary
project next to the entry file.

The first lines of a case file may be directives.  They are Larkin ``//``
comments, so they never change the program:

``// @mode: check|run|build``
    Which CLI command to drive.  The default is ``check`` for compile-time
    codes and ``run`` for ``R*`` runtime codes.
``// @project.yml: <inline YAML>``
    Materialise a temporary project directory: the directive value (one line,
    ``\\n`` escapes allowed) becomes ``project.yml``, the case source becomes
    ``src/main.lk`` and the CLI runs on the directory instead of a single file.
``// @no-project.yml``
    Materialise a temporary directory that deliberately has *no*
    ``project.yml`` (used by E0601).
``// @setup: stale-lock|live-lock|corrupt-manifest|format-mismatch``
    Prepare the incremental cache before running ``build`` (cache diagnostics).
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CASE_DIR = Path(__file__).resolve().parent / "cases"
SNAPSHOT_DIR = Path(__file__).resolve().parent / "snapshots"
LANGS = ("en", "zh")

CASE_RE = re.compile(r"^([EWR][0-9]{4})\.lk$")
COMPANION_RE = re.compile(r"^([EWR][0-9]{4})__([A-Za-z0-9_]+)\.lk$")
_HEADER_RE = re.compile(r"^// @([A-Za-z0-9_.\-]+)(?::[ ]?(.*))?$")
_DIAGNOSTIC_HEADER_RE = re.compile(r"^(error|warning)\[([EWR][0-9]{4})\]:")

#: Lowered call depth used when exercising R0004 in-process.  The default VM
#: limit (10000) would render a 10000-frame stack trace into the snapshot.
R0004_MAX_CALL_DEPTH = 8

_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

_DIAGNOSTIC_HEADER = _DIAGNOSTIC_HEADER_RE


def _ensure_repo_on_path() -> None:
    root = str(REPO_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


@dataclass
class CaseSpec:
    """Parsed case file plus the directives found in its header."""

    code: str
    path: Path
    source: str
    mode: str = "check"
    project_yml: str | None = None
    project_mode: bool = False
    setup: str | None = None
    companions: dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Discovery and parsing
# ---------------------------------------------------------------------------


def case_path(code: str) -> Path:
    """Absolute path of the case file for ``code``."""
    return CASE_DIR / f"{code}.lk"


def discover_codes() -> list[str]:
    """All case codes, sorted (companion files are not cases)."""
    codes: list[str] = []
    for path in sorted(CASE_DIR.glob("*.lk")):
        match = CASE_RE.match(path.name)
        if match is not None:
            codes.append(match.group(1))
    return sorted(codes)


def _unescape(text: str) -> str:
    """Decode the small escape set used inside directive values."""
    out: list[str] = []
    index = 0
    escapes = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"'}
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            out.append(escapes.get(text[index + 1], text[index + 1]))
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _companions_of(code: str) -> dict[str, str]:
    companions: dict[str, str] = {}
    for path in sorted(CASE_DIR.glob(f"{code}__*.lk")):
        match = COMPANION_RE.match(path.name)
        if match is None:
            continue
        segments = match.group(2).split("__")
        relative = "/".join(segments) + ".lk"
        companions[relative] = path.read_text(encoding="utf-8")
    return companions


def load_case(code: str) -> CaseSpec:
    """Read and parse one case file."""
    path = case_path(code)
    if not path.is_file():
        raise FileNotFoundError(f"no diagnostic case for {code}: {path}")
    source = path.read_text(encoding="utf-8")
    spec = CaseSpec(
        code=code,
        path=path,
        source=source,
        mode="run" if code.startswith("R") else "check",
    )
    yaml_parts: list[str] = []
    for line in source.splitlines():
        match = _HEADER_RE.match(line)
        if match is None:
            break
        key = match.group(1)
        value = match.group(2) or ""
        if key == "mode":
            mode = value.strip()
            if mode not in ("check", "run", "build"):
                raise ValueError(f"{path}: unknown mode `{mode}`")
            spec.mode = mode
        elif key == "project.yml":
            spec.project_mode = True
            yaml_parts.append(_unescape(value))
        elif key == "no-project.yml":
            spec.project_mode = True
        elif key == "setup":
            setup = value.strip()
            if setup not in (
                "stale-lock",
                "live-lock",
                "corrupt-manifest",
                "format-mismatch",
                "lmm-empty",
                "lmm-conflict",
                "lmm-cycle",
                "lmm-bad-archive",
                "lmm-blocked-venv",
            ):
                raise ValueError(f"{path}: unknown setup `{setup}`")
            spec.setup = setup
        else:
            raise ValueError(f"{path}: unknown case directive `@{key}`")
    if yaml_parts:
        spec.project_yml = "\n".join(yaml_parts) + "\n"
    spec.companions = _companions_of(code)
    return spec


# ---------------------------------------------------------------------------
# Rendering one case
# ---------------------------------------------------------------------------


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    for key in ("LARKIN_LANG", "NO_COLOR", "LC_ALL", "LC_MESSAGES", "LANG"):
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    existing = env.get("PYTHONPATH", "")
    root = str(REPO_ROOT)
    env["PYTHONPATH"] = root + (os.pathsep + existing if existing else "")
    return env


def _command(spec: CaseSpec, lang: str, project_dir: Path) -> list[str]:
    target = str(project_dir) if spec.project_mode else str(project_dir / "main.lk")
    return [
        sys.executable,
        "-m",
        "larkin",
        spec.mode,
        "--color",
        "never",
        "--lang",
        lang,
        target,
    ]


def _run_cli(
    spec: CaseSpec, lang: str, project_dir: Path
) -> tuple[str, str, int]:
    completed = subprocess.run(
        _command(spec, lang, project_dir),
        cwd=str(REPO_ROOT),
        env=_environment(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )
    return completed.stdout, completed.stderr, completed.returncode


def _write_lock(project_dir: Path, pid: int) -> None:
    cache = project_dir / ".larkin-cache"
    cache.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": pid,
        "time": "2026-01-01T00:00:00+00:00",
    }
    (cache / "lock").write_text(json.dumps(payload), encoding="utf-8")


def _dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    return int(child.pid)


def _lmm_archive(name: str, version: str, deps: dict[str, str]) -> bytes:
    """Build a minimal valid ``.lm`` archive for an LMM diagnostic fixture."""
    import hashlib  # noqa: F401  (kept local to the fixture helper)
    import zipfile

    manifest = {
        "format": "larkin-lm",
        "format_version": 1,
        "name": name,
        "version": version,
        "description": f"{name} fixture",
        "authors": ["diagnostics"],
        "larkin": "0.2.4",
        "dependencies": dict(deps),
        "files": ["src/mod.lk"],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("larkin-package.json", json.dumps(manifest, sort_keys=True))
        archive.writestr("src/mod.lk", "export fn value() -> Int { return 1 }\n")
    return buffer.getvalue()


def _write_lmm_registry(
    project_dir: Path,
    packages: dict[str, dict[str, tuple[dict[str, str], bytes]]],
) -> None:
    """Write a local registry under ``<project>/registry`` for a fixture."""
    import hashlib

    registry = project_dir / "registry"
    registry.mkdir(parents=True, exist_ok=True)
    index: dict = {
        "format": "larkin-index",
        "format_version": 1,
        "packages": {},
    }
    for name, versions in sorted(packages.items()):
        entry = {"description": f"{name} fixture", "versions": {}}
        for version, (deps, data) in sorted(versions.items()):
            relative = f"packages/{name}/{name}-{version}.lm"
            target = registry / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            entry["versions"][version] = {
                "file": relative,
                "sha256": hashlib.sha256(data).hexdigest(),
                "dependencies": dict(deps),
                "description": f"{name} fixture",
                "authors": ["diagnostics"],
                "larkin": "0.2.4",
            }
        index["packages"][name] = entry
    (registry / "index.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _lmm_setup(setup: str, project_dir: Path) -> None:
    """Materialise the registry/environment used by an LMM diagnostic case."""
    if setup == "lmm-blocked-venv":
        (project_dir / "blocked").write_text("not a directory\n", encoding="utf-8")
        return
    if setup == "lmm-empty":
        _write_lmm_registry(project_dir, {})
        return
    if setup == "lmm-conflict":
        _write_lmm_registry(
            project_dir,
            {
                "base": {
                    "1.0.0": ({}, _lmm_archive("base", "1.0.0", {})),
                    "2.0.0": ({}, _lmm_archive("base", "2.0.0", {})),
                },
                "app1": {"1.0.0": ({"base": "1.0.0"}, _lmm_archive("app1", "1.0.0", {"base": "1.0.0"}))},
                "app2": {"1.0.0": ({"base": "2.0.0"}, _lmm_archive("app2", "1.0.0", {"base": "2.0.0"}))},
            },
        )
        return
    if setup == "lmm-cycle":
        _write_lmm_registry(
            project_dir,
            {
                "a": {"1.0.0": ({"b": "1.0.0"}, _lmm_archive("a", "1.0.0", {"b": "1.0.0"}))},
                "b": {"1.0.0": ({"a": "1.0.0"}, _lmm_archive("b", "1.0.0", {"a": "1.0.0"}))},
            },
        )
        return
    if setup == "lmm-bad-archive":
        _write_lmm_registry(
            project_dir,
            {"bad": {"1.0.0": ({}, b"this is not a zip archive")}},
        )
        return
    raise ValueError(f"unknown lmm setup `{setup}`")


def _run_with_setup(
    spec: CaseSpec, lang: str, project_dir: Path
) -> tuple[str, str, int]:
    setup = spec.setup
    if setup is None:
        return _run_cli(spec, lang, project_dir)
    if setup == "format-mismatch":
        cache = project_dir / ".larkin-cache"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "manifest.json").write_text(
            json.dumps({"format": 999, "compiler": "0.0.0", "units": {}}),
            encoding="utf-8",
        )
        return _run_cli(spec, lang, project_dir)
    if setup == "stale-lock":
        _write_lock(project_dir, _dead_pid())
        return _run_cli(spec, lang, project_dir)
    if setup == "live-lock":
        child = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"]
        )
        try:
            _write_lock(project_dir, int(child.pid))
            return _run_cli(spec, lang, project_dir)
        finally:
            child.kill()
            child.wait()
    if setup.startswith("lmm-"):
        _lmm_setup(setup, project_dir)
        return _run_cli(spec, lang, project_dir)
    if setup == "corrupt-manifest":
        # Populate the cache first, then corrupt the manifest and rebuild.
        _run_cli(spec, lang, project_dir)
        manifest = project_dir / ".larkin-cache" / "manifest.json"
        if not manifest.is_file():
            raise RuntimeError(
                f"{spec.code}: first build did not create {manifest}"
            )
        manifest.write_text("{ this is not json", encoding="utf-8")
        return _run_cli(spec, lang, project_dir)
    raise ValueError(f"{spec.code}: unknown setup `{setup}`")


def _materialise(spec: CaseSpec) -> Path:
    base = Path(tempfile.mkdtemp(prefix=f"larkin-diag-{spec.code.lower()}-"))
    project_dir = base.resolve()
    if spec.project_mode:
        source_dir = project_dir / "src"
        source_dir.mkdir(parents=True, exist_ok=True)
        (source_dir / "main.lk").write_text(spec.source, encoding="utf-8")
        if spec.project_yml is not None:
            (project_dir / "project.yml").write_text(
                spec.project_yml.replace("{{PROJECT}}", str(project_dir)),
                encoding="utf-8",
            )
    else:
        (project_dir / "main.lk").write_text(spec.source, encoding="utf-8")
    for relative, content in spec.companions.items():
        target = project_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return project_dir


def normalise(text: str, spec: CaseSpec, project_dir: Path) -> str:
    """Replace unstable absolute paths, CRs and trailing spaces."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if spec.project_mode:
        text = text.replace(str(project_dir), "<project>")
    else:
        text = text.replace(str(project_dir / "main.lk"), "<file>")
        text = text.replace(str(project_dir), "<tmp>")
    # Cache diagnostics name the owning process; PIDs differ between runs.
    text = re.sub(r"PID +[0-9]+", "PID <pid>", text)
    lines = [line.rstrip() for line in text.split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


def _render_r0004(spec: CaseSpec, lang: str) -> str:
    """Run R0004 in-process with a lowered call depth (small stack trace)."""
    _ensure_repo_on_path()
    from larkin import build as build_mod
    from larkin import project as project_mod
    from larkin.diag import ColorMode, Renderer
    from larkin.i18n import I18n
    from larkin.vm import LarkinRuntimeError, VM

    project_dir = _materialise(spec)
    try:
        from larkin.diag import DiagnosticBag

        bag = DiagnosticBag()
        config = project_mod.default_config(project_dir)
        config.entry = project_dir / "main.lk"
        config.incremental.enabled = False
        result = build_mod.build_project(
            config, bag, do_codegen=True, require_main=False
        )
        if not result.ok or result.bundle is None:
            codes = ", ".join(issue.code for issue in bag.diagnostics)
            raise RuntimeError(
                f"{spec.code}: fixture failed to compile ({codes})"
            )
        machine = VM(result.bundle)
        machine.max_call_depth = R0004_MAX_CALL_DEPTH
        renderer = Renderer(I18n(lang), ColorMode.NEVER)
        try:
            machine.run()
        except LarkinRuntimeError as error:
            rendered = error.render(renderer)
        else:  # pragma: no cover - the fixture always overflows
            raise RuntimeError(f"{spec.code}: fixture did not raise R0004")
        return normalise(rendered, spec, project_dir)
    finally:
        shutil.rmtree(project_dir, ignore_errors=True)


def render_case(code: str, lang: str) -> str:
    """Render the normalised diagnostic output for ``code`` in ``lang``."""
    if lang not in LANGS:
        raise ValueError(f"unsupported language `{lang}`")
    spec = load_case(code)
    if code == "R0004":
        return _render_r0004(spec, lang)
    project_dir = _materialise(spec)
    try:
        stdout, stderr, returncode = _run_with_setup(spec, lang, project_dir)
    finally:
        shutil.rmtree(project_dir, ignore_errors=True)
    if not stderr.strip():
        raise RuntimeError(
            f"{code} ({lang}): the compiler produced no diagnostics "
            f"(exit {returncode}); stdout:\n{stdout}"
        )
    return normalise(stderr, spec, project_dir)


# ---------------------------------------------------------------------------
# Snapshot helpers
# ---------------------------------------------------------------------------


def snapshot_path(code: str, lang: str) -> Path:
    return SNAPSHOT_DIR / lang / f"{code}.txt"


def index_path() -> Path:
    return SNAPSHOT_DIR / "index.json"


def contains_code(text: str, code: str) -> bool:
    """True when ``text`` contains the rendered diagnostic header for ``code``."""
    return f"error[{code}]" in text or f"warning[{code}]" in text


def severity_of(code: str) -> str:
    return "warning" if code.startswith("W") else "error"


def first_header(text: str) -> tuple[str, str] | None:
    """Return ``(severity, code)`` of the first rendered diagnostic header."""
    for line in text.splitlines():
        match = _DIAGNOSTIC_HEADER.match(line)
        if match is not None:
            return match.group(1), match.group(2)
    return None


def has_cjk(text: str) -> bool:
    return _CJK_RE.search(text) is not None


__all__ = [
    "CASE_DIR",
    "COMPANION_RE",
    "LANGS",
    "REPO_ROOT",
    "R0004_MAX_CALL_DEPTH",
    "SNAPSHOT_DIR",
    "CaseSpec",
    "case_path",
    "contains_code",
    "discover_codes",
    "first_header",
    "has_cjk",
    "index_path",
    "load_case",
    "normalise",
    "render_case",
    "severity_of",
    "snapshot_path",
]

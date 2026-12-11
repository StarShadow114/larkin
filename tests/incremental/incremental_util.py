"""Helpers for the incremental-compilation test suite.

The suite builds a three-module dependency chain ``main -> util -> core`` in a
temporary directory and inspects the ``build --verbose`` hit/miss report plus
the on-disk ``.larkin-cache`` layout documented in ARCHITECTURE section 8.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.integration.util import make_project_yml, run_cli

REPO_ROOT = Path(__file__).resolve().parents[2]

#: Dependency chain: main imports util, util imports core.
CORE_SOURCE = 'export fn core_value() -> Int {\n    10\n}\n'
UTIL_SOURCE = (
    "import core\n"
    "\n"
    "export fn util_value() -> Int {\n"
    "    core::core_value() + 1\n"
    "}\n"
)
MAIN_SOURCE = (
    "import util\n"
    "\n"
    "fn main() -> Void {\n"
    "    println(str(util::util_value()))\n"
    "}\n"
)

#: Matches a verbose cache line: ``[miss] core  (reason)`` / ``[hit ] core``.
STATUS_RE = re.compile(r"^\[(hit |miss)\] (\S+)(?:  \((.*)\))?$")


def write_chain_project(
    root: Path,
    *,
    name: str = "chain",
    incremental_extra: str | None = None,
    core_source: str = CORE_SOURCE,
    util_source: str = UTIL_SOURCE,
    main_source: str = MAIN_SOURCE,
) -> Path:
    """Create the three-module incremental test project and return its root."""
    root.mkdir(parents=True, exist_ok=True)
    files = {
        "project.yml": make_project_yml(name, incremental_extra=incremental_extra),
        "src/core.lk": core_source,
        "src/util.lk": util_source,
        "src/main.lk": main_source,
    }
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def build_verbose(root: Path, *extra: str):
    """Run ``larkin build . --verbose`` in ``root``."""
    return run_cli("build", ".", "--verbose", *extra, cwd=root)


def parse_statuses(stderr: str) -> list[tuple[bool, str, str]]:
    """Parse verbose lines into ``(hit, module, reason)`` tuples."""
    statuses: list[tuple[bool, str, str]] = []
    for line in stderr.splitlines():
        match = STATUS_RE.match(line.strip())
        if match is None:
            continue
        tag, module, reason = match.groups()
        statuses.append((tag == "hit ", module, reason or ""))
    return statuses


def status_map(stderr: str) -> dict[str, tuple[bool, str]]:
    """Map ``module -> (hit, reason)`` for easier assertions."""
    return {module: (hit, reason) for hit, module, reason in parse_statuses(stderr)}


def manifest_path(root: Path, cache_dir: str = ".larkin-cache") -> Path:
    """Path of the incremental manifest."""
    return root / cache_dir / "manifest.json"


def object_paths(root: Path, cache_dir: str = ".larkin-cache") -> list[Path]:
    """All serialised unit objects of the cache, sorted for determinism."""
    objects = root / cache_dir / "objects"
    if not objects.is_dir():
        return []
    return sorted(objects.glob("*.json"))


def lock_path(root: Path, cache_dir: str = ".larkin-cache") -> Path:
    """Path of the incremental build lock file."""
    return root / cache_dir / "lock"

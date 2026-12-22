"""Documentation links for a Larkin project (0.2.5-Snapshot3).

``larkin doc`` creates two things under the project's ``docs/`` directory:

* ``docs/larkin-docs`` — a symlink to the Larkin toolchain's bilingual ``docs/``
  tree (located via ``LARKIN_ROOT`` or next to the installed package);
* ``docs/larkin-mod-docs/<name>`` — one symlink per installed lmm package that
  ships documentation (``README.md`` and/or ``docs/*.md``), pointing at the
  installed package directory.

Links are absolute so they keep working when the project is opened through an
editor from another working directory. Existing user files are never removed:
a conflicting path is reported, and ``--force`` only replaces stale symlinks
and empty directories.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import lmm, project

__all__ = [
    "DOCS_LINK_NAME",
    "MOD_DOCS_DIR",
    "DocLinkError",
    "LinkItem",
    "larkin_docs_root",
    "link_documentation",
    "package_doc_source",
]

DOCS_LINK_NAME = "larkin-docs"
MOD_DOCS_DIR = "larkin-mod-docs"


class DocLinkError(Exception):
    """A documentation link could not be created safely."""


@dataclass(frozen=True)
class LinkItem:
    """One entry of the ``larkin doc`` plan/result."""

    link: str
    source: str
    status: str
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        result: dict[str, str] = {
            "link": self.link,
            "source": self.source,
            "status": self.status,
        }
        if self.detail:
            result["detail"] = self.detail
        return result


def larkin_docs_root() -> Path | None:
    """Locate the toolchain's bilingual ``docs/`` directory."""
    candidates: list[Path] = []
    toolchain = project.toolchain_root()
    if toolchain is not None:
        candidates.append(toolchain / "docs")
    candidates.append(Path(__file__).resolve().parent.parent / "docs")
    for candidate in candidates:
        try:
            if not candidate.is_dir():
                continue
            if any(candidate.glob("*.md")) or (candidate / "en" / "faq.md").is_file():
                return candidate.resolve()
        except OSError:  # pragma: no cover - defensive
            continue
    return None


def package_doc_source(package: lmm.InstalledPackage) -> Path | None:
    """Return the documented package directory, or ``None`` when it has none."""
    path = package.path
    try:
        if (path / "README.md").is_file() or (path / "docs").is_dir():
            return path.resolve()
    except OSError:  # pragma: no cover - defensive
        pass
    return None


def _documented_packages(config: Any) -> list[tuple[str, Path]]:
    result: list[tuple[str, Path]] = []
    for name, package in sorted(lmm.installed_packages(config).items()):
        if not package.valid:
            continue
        source = package_doc_source(package)
        if source is not None:
            result.append((name, source))
    return result


def _classify(link: Path, source: Path, *, force: bool) -> str:
    """State of an existing destination: keep / replace / conflict."""
    try:
        if link.is_symlink():
            if link.resolve() == source:
                return "unchanged"
            return "replace" if force else "conflict"
        if link.exists():
            if link.is_dir() and force and not any(link.iterdir()):
                return "replace"
            return "conflict"
    except OSError:  # pragma: no cover - defensive
        return "conflict"
    return "create"


def _make_link(link: Path, source: Path, state: str) -> str:
    if state == "unchanged":
        return "unchanged"
    if state == "replace":
        try:
            if link.is_dir() and not link.is_symlink():
                link.rmdir()
            else:
                link.unlink()
        except OSError as exc:
            raise DocLinkError(f"cannot replace {link}: {exc}") from None
        status = "relinked"
    else:
        status = "linked"
    try:
        link.symlink_to(source, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        raise DocLinkError(
            f"cannot create symlink {link} -> {source}: {exc}. "
            "On platforms without symlink support, enable developer mode or "
            "run with privileges that allow symbolic links."
        ) from None
    return status


def link_documentation(
    config: Any, *, force: bool = False, check_only: bool = False
) -> list[LinkItem]:
    """Create (or plan) the documentation links for ``config``'s project.

    Returns one :class:`LinkItem` per link. Raises :class:`DocLinkError` for
    errors that make the operation unsafe; a conflicting destination is
    returned with status ``conflict`` so callers can report the whole plan.
    """
    root = Path(config.root).resolve()
    docs_dir = root / "docs"
    docs = larkin_docs_root()
    if docs is None:
        raise DocLinkError(
            "cannot locate the Larkin documentation tree (set LARKIN_ROOT to "
            "the toolchain checkout containing docs/)"
        )

    wanted: list[tuple[str, Path]] = [(f"docs/{DOCS_LINK_NAME}", docs)]
    for name, source in _documented_packages(config):
        wanted.append((f"docs/{MOD_DOCS_DIR}/{name}", source))

    # Validate before touching the filesystem.
    states = [(name, source, _classify(root / name, source, force=force))
              for name, source in wanted]
    if check_only:
        return [
            LinkItem(name, str(source),
                     "unchanged" if state == "unchanged" else
                     "conflict" if state == "conflict" else "planned",
                     "existing path is not a link to the expected source"
                     if state == "conflict" else "")
            for name, source, state in states
        ]

    try:
        docs_dir.mkdir(parents=True, exist_ok=True)
        (docs_dir / MOD_DOCS_DIR).mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DocLinkError(f"cannot create {docs_dir}: {exc}") from None

    items: list[LinkItem] = []
    for name, source, state in states:
        link = root / name
        if state == "conflict":
            items.append(LinkItem(
                name, str(source), "conflict",
                "existing path is not a link to the expected source; use "
                "--force to replace stale links or empty directories",
            ))
            continue
        status = _make_link(link, source, state)
        items.append(LinkItem(name, str(source), status))
    return items

"""Lightweight project/module analysis for the Larkin language server.

The command-line build discovers modules by following imports from the entry
file.  The language server cannot do that alone: the user may open any file in
a project, unsaved editor buffers must override files on disk, and diagnostics
for *other* files (a changed dependency, a broken import, a cycle) are useful
too.  This module therefore scans source directories to derive the module
table and resolves imports against that table:

* project modules come from the project source root (the entry file's
  directory), the project root and any extra source roots;
* the standard library is discovered by scanning the bundled ``stdlib``
  directory, so ``std::*`` imports resolve without a hard-coded module list;
* a ``mod.lk`` file inside a directory is the module for that directory,
  matching the compiler's directory-module rule;
* files opened in the editor are overlaid on the scanned module table, so
  diagnostics always describe the buffer the user is looking at.

The module is deliberately UI-free: it returns raw compiler ``Diagnostic``
objects grouped by source file.  :mod:`larkin.lsp` translates them to LSP
diagnostics and decides which files to publish.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ast, header, modules
from .diag import Diagnostic, DiagnosticBag

__all__ = [
    "BUFFER_PATH",
    "IndexedModule",
    "ProjectIndex",
    "AnalysisResult",
    "VasIssue",
    "build_index",
    "analyze_modules",
    "analyze_vas_source",
    "analyze_vas_files",
    "stdlib_module_names",
]

#: Sentinel path used for an unsaved buffer that has no file on disk.
BUFFER_PATH = Path("<buffer>")

_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "build", "dist", "target", "node_modules",
    ".larkin-cache", "__pycache__", ".venv", "venv", ".idea", ".vscode",
})


def _is_virtual(path: Path) -> bool:
    text = str(path)
    return text == str(BUFFER_PATH) or (text.startswith("<") and text.endswith(">"))


def normalize_path(path: Path) -> Path:
    """Absolute, symlink-resolved key for a real path; virtual paths unchanged."""
    if _is_virtual(path):
        return path
    try:
        return path.resolve()
    except OSError:  # pragma: no cover - defensive against broken symlinks
        return Path(os.path.abspath(str(path)))


def _stdlib_root() -> Path:
    return Path(__file__).resolve().parent.parent / "stdlib"


def _is_broad_directory(directory: Path) -> bool:
    """True for scratch/home roots where recursive project scanning is unwise."""
    broad = {Path("/"), Path("/tmp"), Path("/var/tmp"), Path("/home"), Path.home()}
    try:
        return normalize_path(directory) in broad
    except Exception:  # pragma: no cover - defensive
        return False


def _module_name(relative: Path) -> str:
    """Module name for ``relative`` (a source path below a source root)."""
    parts = list(relative.with_suffix("").parts)
    if not parts:
        return "mod"
    if parts[-1] == "mod":
        parts = parts[:-1] or ["mod"]
    return "::".join(parts)


@dataclass
class IndexedModule:
    """One module found by directory scanning."""

    name: str
    path: Path
    root: Path
    is_stdlib: bool = False
    is_package: bool = False


@dataclass
class _ScanBudget:
    max_files: int | None = None
    max_bytes: int | None = None
    files: int = 0
    bytes: int = 0
    seen: set[Path] = field(default_factory=set)
    truncated: bool = False

    def admit(self, path: Path) -> bool:
        try:
            resolved = path.resolve()
            size = path.stat().st_size
        except OSError:
            return False
        if resolved in self.seen:
            return True
        if self.max_files is not None and self.files >= self.max_files:
            self.truncated = True
            return False
        if self.max_bytes is not None and self.bytes + size > self.max_bytes:
            self.truncated = True
            return False
        self.seen.add(resolved)
        self.files += 1
        self.bytes += size
        return True


def _scan_root(
    root: Path,
    budget: _ScanBudget | None,
    *,
    skip_nested_projects: bool = False,
    skip_paths: set[Path] | None = None,
) -> dict[str, Path]:
    """Scan ``root`` for ``.lk`` modules; returns ``{module_name: path}``."""
    result: dict[str, Path] = {}
    if not root.is_dir():
        return result
    base = root.resolve()
    skip = {normalize_path(path) for path in (skip_paths or set())}
    for directory, dirnames, filenames in os.walk(base):
        current = Path(directory)
        kept: list[str] = []
        for name in sorted(dirnames):
            if name in _SKIP_DIRS or name.startswith("."):
                continue
            child = current / name
            try:
                resolved_child = child.resolve()
            except OSError:  # pragma: no cover - defensive
                resolved_child = child
            if resolved_child in skip:
                continue
            if skip_nested_projects and (child / "project.yml").is_file():
                # A nested project is its own module graph; do not pull its
                # files into the enclosing project's scan.
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if not name.lower().endswith(".lk"):
                continue
            path = current / name
            if budget is not None and not budget.admit(path):
                continue
            try:
                relative = path.relative_to(base)
            except ValueError:  # pragma: no cover - defensive
                relative = Path(path.name)
            # First match wins, mirroring module lookup: `a.lk` is preferred
            # over `a/mod.lk` when both define module `a`.
            result.setdefault(_module_name(relative), path.resolve())
    return result


def _scan_vas_files(
    root: Path,
    budget: _ScanBudget | None,
    *,
    skip_nested_projects: bool = False,
    skip_paths: set[Path] | None = None,
) -> list[Path]:
    """Scan ``root`` for VirtualASM ``.vas`` files (sorted, budget-limited).

    Uses the same directory-pruning and ``_ScanBudget`` rules as
    :func:`_scan_root`; ``.vas`` files are not modules, they are only recorded
    so the language server can assemble them (``index.vas_files``).
    """
    result: list[Path] = []
    if not root.is_dir():
        return result
    base = root.resolve()
    skip = {normalize_path(path) for path in (skip_paths or set())}
    for directory, dirnames, filenames in os.walk(base):
        current = Path(directory)
        kept: list[str] = []
        for name in sorted(dirnames):
            if name in _SKIP_DIRS or name.startswith("."):
                continue
            child = current / name
            try:
                resolved_child = child.resolve()
            except OSError:  # pragma: no cover - defensive
                resolved_child = child
            if resolved_child in skip:
                continue
            if skip_nested_projects and (child / "project.yml").is_file():
                continue
            kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            if not name.lower().endswith(".vas"):
                continue
            path = current / name
            if budget is not None and not budget.admit(path):
                continue
            try:
                result.append(path.resolve())
            except OSError:  # pragma: no cover - defensive
                result.append(path)
    return result


@dataclass
class ProjectIndex:
    """Directory-derived module table used for import resolution and analysis."""

    project_root: Path | None
    source_root: Path | None
    project_roots: list[Path] = field(default_factory=list)
    stdlib_root: Path | None = None
    #: root directory -> {module name relative to that root: path}
    root_files: dict[Path, dict[str, Path]] = field(default_factory=dict)
    #: installed third-party package name -> its ``src`` root
    package_roots: dict[str, Path] = field(default_factory=dict)
    #: ``dependencies:`` name -> its source root (path / cached git clone)
    dependency_roots: dict[str, Path] = field(default_factory=dict)
    #: canonical module for every scanned file (project and standard library)
    modules_by_path: dict[Path, IndexedModule] = field(default_factory=dict)
    #: canonical project modules by module name
    project_modules: dict[str, IndexedModule] = field(default_factory=dict)
    #: canonical standard-library modules by module name
    stdlib_modules: dict[str, IndexedModule] = field(default_factory=dict)
    #: VirtualASM ``.vas`` files found under the project roots (v0.2.4)
    vas_files: list[Path] = field(default_factory=list)
    config: Any = None
    truncated: bool = False

    # -- queries -------------------------------------------------------
    def module_for_path(self, path: Path) -> IndexedModule | None:
        return self.modules_by_path.get(normalize_path(path))

    def root_for_path(self, path: Path) -> Path:
        """Source root that gives ``path`` its canonical module name.

        Files below the entry's source root always keep names relative to that
        root (``src/util/math.lk`` -> ``util::math``); other project files fall
        back to the project root or an extra source root.
        """
        resolved = normalize_path(path)
        if self.source_root is not None:
            try:
                resolved.relative_to(self.source_root)
                return self.source_root
            except ValueError:
                pass
        best: Path | None = None
        best_depth = -1
        for root in self.project_roots:
            try:
                relative = resolved.relative_to(root)
            except ValueError:
                continue
            if len(relative.parts) > best_depth:
                best = root
                best_depth = len(relative.parts)
        if best is not None:
            return best
        for root in list(self.package_roots.values()) + list(
            self.dependency_roots.values()
        ):
            try:
                resolved.relative_to(root)
            except ValueError:
                continue
            return root
        if self.project_root is not None:
            return self.project_root
        return resolved.parent

    def module_name_for_path(self, path: Path) -> str:
        """Module name for a file, including unsaved files not yet on disk."""
        resolved = normalize_path(path)
        info = self.modules_by_path.get(resolved)
        if info is not None:
            return info.name
        root = self.root_for_path(resolved)
        try:
            return _module_name(resolved.relative_to(root))
        except ValueError:
            return resolved.stem or "main"

    def register_overlay(self, path: Path) -> IndexedModule:
        """Make an unsaved project file known to import resolution.

        New files that only exist in the editor are not found by the directory
        scan, but other open buffers may already import them.  Registering the
        overlay lets ``resolve`` find it before the file is saved.
        """
        resolved = normalize_path(path)
        existing = self.modules_by_path.get(resolved)
        if existing is not None:
            return existing
        root = self.root_for_path(resolved)
        try:
            name = _module_name(resolved.relative_to(root))
        except ValueError:
            name = resolved.stem or "main"
        info = IndexedModule(name=name, path=resolved, root=root)
        self.modules_by_path[resolved] = info
        self.project_modules.setdefault(name, info)
        self.root_files.setdefault(root, {})[name] = resolved
        return info

    def resolve(
        self, segments: list[str], importer_root: Path | None = None
    ) -> tuple[str, Path] | None:
        """Resolve an import path to ``(canonical module, path)``.

        Mirrors :class:`larkin.modules._Discoverer.find_module_file`: the
        importing module's root is searched first, then the source root, the
        project root, extra roots and finally the scanned standard library.
        """
        if not segments:
            return None
        joined = "::".join(str(segment) for segment in segments)
        roots: list[Path] = []
        candidates: list[Path] = []
        if importer_root is not None:
            candidates.append(normalize_path(importer_root))
        candidates.extend(self.project_roots)
        candidates.extend(self.package_roots.values())
        candidates.extend(self.dependency_roots.values())
        if self.stdlib_root is not None:
            candidates.append(self.stdlib_root)
        for root in candidates:
            if root not in roots:
                roots.append(root)
        for root in roots:
            files = self.root_files.get(root)
            if files is None:
                continue
            path = files.get(joined)
            if path is None:
                continue
            info = self.modules_by_path.get(path)
            return (info.name if info is not None else joined), path
        return None

    def stdlib_module_names(self) -> list[str]:
        return sorted(self.stdlib_modules)

    def project_module_names(self) -> list[str]:
        return sorted(self.project_modules)


def build_index(
    path: Path | None,
    workspace_root: Path | None = None,
    *,
    max_files: int | None = None,
    max_bytes: int | None = None,
    scan_project: bool = True,
) -> ProjectIndex:
    """Build a module index for the project (or workspace) containing ``path``.

    ``path`` may be ``None`` (an unsaved buffer with no file), or a path that
    does not exist yet.  ``scan_project=False`` builds a standard-library-only
    index, used for standalone ``.lks`` scripts.
    """
    from . import project as project_module

    config: Any = None
    project_root: Path | None = None
    source_root: Path | None = None
    real_path = normalize_path(path) if path is not None and not _is_virtual(path) else None

    if real_path is not None and scan_project:
        try:
            found_root = project_module.find_project(real_path.parent)
        except Exception:  # pragma: no cover - defensive
            found_root = None
        if found_root is not None:
            project_root = normalize_path(found_root)
            try:
                config = project_module.load_project(project_root, DiagnosticBag())
            except Exception:  # pragma: no cover - defensive
                config = None
            if config is not None:
                try:
                    source_root = normalize_path(Path(config.entry)).parent
                except Exception:  # pragma: no cover - defensive
                    source_root = project_root
            else:
                source_root = project_root
        else:
            workspace: Path | None = None
            if workspace_root is not None:
                workspace = normalize_path(workspace_root)
            inside = False
            if workspace is not None:
                try:
                    real_path.relative_to(workspace)
                    inside = True
                except ValueError:
                    inside = False
            if inside and workspace is not None:
                project_root = workspace
                if (workspace / "src").is_dir():
                    source_root = normalize_path(workspace / "src")
                else:
                    source_root = workspace
            else:
                project_root = real_path.parent
                source_root = real_path.parent

    project_roots: list[Path] = []
    skip_project_scan = False
    if (
        scan_project
        and config is None
        and real_path is not None
        and _is_broad_directory(real_path.parent)
    ):
        # A lone file in /tmp or the home directory: do not treat every sibling
        # project in that directory as part of the same module tree.
        skip_project_scan = True
    if scan_project and not skip_project_scan:
        for candidate in [source_root, project_root]:
            if candidate is None:
                continue
            resolved = normalize_path(candidate)
            if resolved not in project_roots:
                project_roots.append(resolved)
        if config is not None:
            for extra in getattr(config, "extra_source_roots", []) or []:
                try:
                    resolved_extra = normalize_path(Path(extra))
                except Exception:  # pragma: no cover - defensive
                    continue
                if resolved_extra.is_dir() and resolved_extra not in project_roots:
                    project_roots.append(resolved_extra)

    budget = _ScanBudget(max_files=max_files, max_bytes=max_bytes)
    root_files: dict[Path, dict[str, Path]] = {}
    modules_by_path: dict[Path, IndexedModule] = {}
    project_modules: dict[str, IndexedModule] = {}
    stdlib_modules: dict[str, IndexedModule] = {}
    stdlib_root: Path | None = None
    package_roots: dict[str, Path] = {}

    stdlib_candidate = _stdlib_root()
    stdlib_abs = normalize_path(stdlib_candidate) if stdlib_candidate.is_dir() else None
    stdlib_skip = {stdlib_abs} if stdlib_abs is not None else set()

    if scan_project and not skip_project_scan:
        for root in project_roots:
            files = _scan_root(
                root,
                budget,
                skip_nested_projects=True,
                skip_paths=stdlib_skip,
            )
            root_files[root] = files
            for name, module_path in files.items():
                if module_path in modules_by_path:
                    # The same file is visible from two roots (for example
                    # ``src`` and the project root): keep the first canonical
                    # module name, but remember the alias in ``root_files``.
                    continue
                info = IndexedModule(name=name, path=module_path, root=root)
                modules_by_path[module_path] = info
                project_modules.setdefault(name, info)

    # VirtualASM ``.vas`` files are not Larkin modules: they are assembled by
    # ``larkin.vas`` and only recorded here so the LSP can include project
    # ``.vas`` files in its diagnostics (v0.2.4 VirtualASM).  The same scan
    # budget/limits as the module scan apply.
    vas_files: list[Path] = []
    if scan_project and not skip_project_scan:
        seen_vas: set[Path] = set()
        for root in project_roots:
            for vas_path in _scan_vas_files(
                root, budget, skip_nested_projects=True, skip_paths=stdlib_skip
            ):
                if vas_path in seen_vas:
                    continue
                seen_vas.add(vas_path)
                vas_files.append(vas_path)

    # Third-party packages installed in the project's ``.larkin-venv`` are
    # scanned as module namespaces: package ``mathx`` contributes the modules
    # ``mathx`` (``src/mod.lk``) and ``mathx::sub`` (``src/sub.lk``).
    if config is not None and scan_project and not skip_project_scan:
        declared_packages = getattr(config, "packages", None) or {}
        if declared_packages:
            try:
                from . import lmm

                lmm.ensure_installed(config, DiagnosticBag())
                venv_dir = lmm.venv_root(config)
            except Exception:  # pragma: no cover - package layer optional
                try:
                    venv_value = getattr(
                        getattr(config, "lmm", None), "venv", ".larkin-venv"
                    )
                    venv_dir = Path(venv_value)
                    if not venv_dir.is_absolute():
                        venv_dir = Path(config.root) / venv_dir
                except Exception:
                    venv_dir = Path(getattr(config, "root", ".")) / ".larkin-venv"
            packages_dir = Path(venv_dir) / "packages"
            if packages_dir.is_dir():
                for child in sorted(packages_dir.iterdir()):
                    if not child.is_dir() or child.name.startswith("."):
                        continue
                    if not (child / "larkin-package.json").is_file():
                        continue
                    source = child / "src"
                    if source.is_dir():
                        package_roots[child.name] = normalize_path(source)
        for package_name, package_root in package_roots.items():
            files = _scan_root(package_root, budget)
            mapped: dict[str, Path] = {}
            for relative_name, module_path in files.items():
                canonical = (
                    package_name
                    if relative_name == "mod"
                    else f"{package_name}::{relative_name}"
                )
                mapped[canonical] = module_path
                info = IndexedModule(
                    name=canonical,
                    path=module_path,
                    root=package_root,
                    is_package=True,
                )
                modules_by_path[module_path] = info
                project_modules[canonical] = info
            root_files[package_root] = mapped

    # ``dependencies:`` are source dependencies (path or already-cached git
    # clones).  The compiler materialises them in modules._prepare_dependencies;
    # the LSP never clones a repository and never writes the working tree, so
    # only existing roots are indexed.  Module names keep the dependency name
    # as their first segment, exactly like the compiler (``import http::client``).
    dependency_roots: dict[str, Path] = {}
    if config is not None and scan_project and not skip_project_scan:
        from .modules import _dependency_source_root

        deps = getattr(config, "dependencies", None) or {}
        for name, dep in deps.items():
            dep_path = getattr(dep, "path", None)
            if dep_path is None:
                tag = getattr(dep, "tag", None)
                cache_dir = getattr(
                    getattr(config, "incremental", None), "cache_dir",
                    ".larkin-cache",
                )
                base = Path(cache_dir)
                if not base.is_absolute():
                    base = Path(getattr(config, "root", ".")) / base
                candidate = base / "deps" / f"{name}-{tag or 'default'}"
                if candidate.is_dir():
                    dep_path = candidate
            if dep_path is None:
                continue
            root_path = Path(dep_path)
            if not root_path.is_absolute():
                root_path = Path(getattr(config, "root", ".")) / root_path
            if not root_path.is_dir():
                continue
            dependency_roots[name] = normalize_path(
                _dependency_source_root(root_path)
            )
        for dep_name, dep_root in dependency_roots.items():
            files = _scan_root(dep_root, budget)
            mapped: dict[str, Path] = {}
            for relative_name, module_path in files.items():
                canonical = (
                    dep_name
                    if relative_name == "mod"
                    else f"{dep_name}::{relative_name}"
                )
                mapped[canonical] = module_path
                info = IndexedModule(
                    name=canonical,
                    path=module_path,
                    root=dep_root,
                )
                modules_by_path[module_path] = info
                project_modules.setdefault(canonical, info)
            root_files.setdefault(dep_root, {}).update(mapped)

    if stdlib_abs is not None:
        stdlib_root = stdlib_abs
        stdlib_files = _scan_root(stdlib_root, None)
        root_files[stdlib_root] = stdlib_files
        for name, module_path in stdlib_files.items():
            info = modules_by_path.get(module_path)
            if info is None:
                info = IndexedModule(
                    name=name, path=module_path, root=stdlib_root, is_stdlib=True
                )
                modules_by_path[module_path] = info
            stdlib_modules.setdefault(name, info)

    return ProjectIndex(
        project_root=project_root,
        source_root=source_root,
        project_roots=project_roots,
        stdlib_root=stdlib_root,
        root_files=root_files,
        package_roots=package_roots,
        dependency_roots=dependency_roots,
        modules_by_path=modules_by_path,
        project_modules=project_modules,
        stdlib_modules=stdlib_modules,
        vas_files=vas_files,
        config=config,
        truncated=budget.truncated,
    )


def stdlib_module_names() -> list[str]:
    """Module names discovered by scanning the bundled standard library."""
    root = _stdlib_root()
    if not root.is_dir():
        return []
    return sorted(_scan_root(root, None))


@dataclass
class AnalysisResult:
    """Raw diagnostics grouped by source file, plus module metadata."""

    diagnostics: dict[Path, list[Diagnostic]] = field(default_factory=dict)
    sources: dict[Path, str] = field(default_factory=dict)
    index: ProjectIndex | None = None
    context: Any = None
    entry_module: str | None = None
    modules: dict[str, Path] = field(default_factory=dict)


def _resolve_decl(
    index: ProjectIndex, decl: ast.ImportDecl, importer_root: Path
) -> tuple[tuple[str, Path] | None, str]:
    """Resolve one import declaration; returns ``(hit, full import path)``."""
    segments = [str(segment) for segment in (decl.path or [])]
    if not segments:
        return None, ""
    full = "::".join(segments)
    hit = index.resolve(segments, importer_root)
    if hit is not None:
        return hit, full
    if len(segments) > 1:
        hit = index.resolve(segments[:-1], importer_root)
        if hit is not None:
            return hit, full
    return None, full


def analyze_modules(
    index: ProjectIndex,
    overlays: dict[Path, str] | None = None,
    current_path: Path | None = None,
    *,
    cross_file: bool = True,
) -> AnalysisResult:
    """Parse and type-check project modules with in-memory overlays.

    ``cross_file=True`` checks every project module found by the directory
    scan, plus the standard-library modules it imports.  ``cross_file=False``
    checks the open buffers (overlays) and the current module together with
    their transitive imports, without pulling in unrelated project files; this
    keeps the editor usable on very large or truncated projects.  Import
    resolution and standard-library lookup still use the scanned index in both
    modes.
    """
    from . import checker, parser
    from .typesys import Interface

    overlays = overlays or {}
    normalized_overlays: dict[Path, str] = {}
    for overlay_path, text in overlays.items():
        key = BUFFER_PATH if _is_virtual(overlay_path) else normalize_path(overlay_path)
        normalized_overlays[key] = text

    is_buffer = current_path is None or _is_virtual(current_path)
    current_key = BUFFER_PATH if is_buffer else normalize_path(current_path)
    is_script = (not is_buffer) and current_key.suffix.lower() == ".lks"

    if not is_script:
        for overlay_key in normalized_overlays:
            if overlay_key == BUFFER_PATH:
                continue
            if index.modules_by_path.get(overlay_key) is None and _under_roots(
                overlay_key, index
            ):
                index.register_overlay(overlay_key)

    bag = DiagnosticBag()
    sources: dict[Path, str] = {}
    asts: dict[str, ast.Module] = {}
    contexts: dict[str, header.CompileContext] = {}
    module_paths: dict[str, Path] = {}
    module_roots: dict[str, Path] = {}
    parse_failed: dict[str, bool] = {}
    graph_failed: dict[str, bool] = {}
    deps: dict[str, list[str]] = {}
    import_decls: dict[str, list[ast.ImportDecl]] = {}

    # Local name/path maps: normally a subset of the index, extended with the
    # current buffer when it is a new unsaved file.
    names_by_path: dict[Path, str] = {
        path: info.name for path, info in index.modules_by_path.items()
    }
    infos_by_path: dict[Path, IndexedModule] = dict(index.modules_by_path)

    if is_buffer:
        current_name = "main"
        infos_by_path[current_key] = IndexedModule(
            name=current_name, path=current_key, root=current_key.parent
        )
        names_by_path[current_key] = current_name
    else:
        info = index.module_for_path(current_key)
        if info is None:
            current_name = index.module_name_for_path(current_key)
            info = IndexedModule(
                name=current_name,
                path=current_key,
                root=index.root_for_path(current_key),
            )
            infos_by_path[current_key] = info
            names_by_path[current_key] = current_name
        else:
            current_name = info.name
            infos_by_path[current_key] = info

    seeds: dict[str, Path] = {}
    if cross_file and not is_script:
        for name, info in index.project_modules.items():
            seeds[name] = info.path
        for key in normalized_overlays:
            if key == BUFFER_PATH or key in names_by_path:
                continue
            # An overlay of a file that was not on disk during the scan (new
            # unsaved module).  Derive its name from the directory layout.
            if _under_roots(key, index):
                name = index.module_name_for_path(key)
                seeds.setdefault(name, key)
                names_by_path.setdefault(key, name)
                infos_by_path.setdefault(
                    key, IndexedModule(name=name, path=key, root=index.root_for_path(key))
                )
    elif not is_script:
        # Lightweight mode: check the open buffers together with their
        # transitive imports, without pulling in unrelated project files.
        for key in normalized_overlays:
            if key == BUFFER_PATH:
                continue
            name = names_by_path.get(key)
            if name is not None:
                seeds.setdefault(name, key)
    seeds.setdefault(current_name, current_key)

    queue: list[tuple[str, Path]] = list(seeds.items())
    while queue:
        name, path = queue.pop(0)
        if name in asts:
            continue
        if path not in sources:
            overlay = normalized_overlays.get(path)
            if overlay is not None:
                source = overlay
            else:
                try:
                    source = path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue
            sources[path] = source
        source = sources[path]
        file_label = str(path)
        before = len(bag.diagnostics)
        try:
            if path == BUFFER_PATH:
                cleaned, context = header.preprocess_source(source, file_label, bag)
            else:
                cleaned, context = header.preprocess_source_file(source, path, bag)
            if path.suffix.lower() == ".lks":
                module = parser.parse_script(cleaned, file_label, name, bag)
            else:
                module = parser.parse_source(cleaned, file_label, name, bag)
            module.header_context = context
        except Exception:  # pragma: no cover - parser is defensive
            parse_failed[name] = True
            contexts[name] = header.CompileContext()
            module_paths[name] = path
            continue
        asts[name] = module
        contexts[name] = context
        module_paths[name] = path
        root = infos_by_path.get(path, IndexedModule(name=name, path=path, root=path.parent)).root
        module_roots[name] = root
        new_diagnostics = bag.diagnostics[before:]
        if any(
            getattr(item, "effective_severity", "error") == "error"
            for item in new_diagnostics
        ):
            parse_failed[name] = True

        imports = modules.scan_imports(module)
        import_decls[name] = imports
        targets: list[str] = []
        for decl in imports:
            hit, full = _resolve_decl(index, decl, root)
            if hit is None:
                bag.add("E0502", decl.span, module=full)
                graph_failed[name] = True
                continue
            target_name, target_path = hit
            targets.append(target_name)
            if target_name in asts:
                continue
            if target_path not in names_by_path:
                # The resolved file was not part of the canonical scan (for
                # example an extra root added later); use its path name.
                names_by_path[target_path] = target_name
                infos_by_path[target_path] = IndexedModule(
                    name=target_name, path=target_path, root=root
                )
            queue.append((target_name, target_path))
        deps[name] = list(dict.fromkeys(targets))

    # -- topological order and cycle diagnostics -----------------------
    order: list[str] = []
    state: dict[str, int] = {}
    stack: list[str] = []

    def find_import(module: str, target: str) -> ast.ImportDecl | None:
        for decl in import_decls.get(module, []):
            hit, _full = _resolve_decl(index, decl, module_roots.get(module, Path(".")))
            if hit is not None and hit[0] == target:
                return decl
        return None

    def visit(module: str) -> None:
        marker = state.get(module, 0)
        if marker == 2:
            return
        if marker == 1:
            start = stack.index(module)
            cycle = stack[start:] + [module]
            decl = find_import(stack[-1] if stack else module, module)
            span = decl.span if decl is not None else asts[module].span
            bag.add("E0501", span, chain=" -> ".join(cycle))
            for member in cycle[:-1]:
                graph_failed[member] = True
            return
        state[module] = 1
        stack.append(module)
        for dep in deps.get(module, []):
            if dep in asts:
                visit(dep)
        stack.pop()
        state[module] = 2
        order.append(module)

    for module_name in list(asts):
        visit(module_name)

    # Entry module: configured project entry when present in the scan, else
    # the buffer being analysed.  It is checked last so dependencies provide
    # their interfaces first (matching ``larkin build``).
    config = index.config
    entry_path: Path | None = None
    if config is not None:
        try:
            entry_path = normalize_path(Path(config.entry))
        except Exception:  # pragma: no cover - defensive
            entry_path = None
    entry_module: str | None = None
    if entry_path is not None:
        for module_name, module_path in module_paths.items():
            if module_path == entry_path:
                entry_module = module_name
                break
    if entry_module is None and current_name in module_paths:
        entry_module = current_name
    if entry_module is not None and entry_module in order:
        order.remove(entry_module)
        order.append(entry_module)

    merged = header.CompileContext()
    for module_name in order:
        context = contexts.get(module_name)
        if context is not None:
            merged.merge(context, bag)

    entry_function_name = "__script" if is_script else merged.entry_name

    interfaces: dict[str, Any] = {}
    for module_name in order:
        module = asts[module_name]
        before = len(bag.diagnostics)
        try:
            interface = checker.check_module(
                module,
                interfaces,
                bag,
                entry_function=(
                    entry_function_name if module_name == entry_module else None
                ),
                compile_context=merged,
            )
        except Exception:  # pragma: no cover - checker is defensive
            interface = Interface(module_name)
        interfaces[module_name] = interface
        if parse_failed.get(module_name) or graph_failed.get(module_name):
            # A module with syntax/import errors is not type-checked in the
            # build either; keep its parse/import diagnostics and drop the
            # checker's cascades.
            del bag.diagnostics[before:]

    # -- group raw diagnostics by file ---------------------------------
    known_paths: set[Path] = set(module_paths.values())
    known_paths.update(normalized_overlays)
    known_paths.add(current_key)
    for module_path in module_paths.values():
        if not _is_virtual(module_path):
            lki = module_path.with_suffix(".lki")
            if lki.is_file():
                known_paths.add(normalize_path(lki))

    grouped: dict[Path, list[Diagnostic]] = {}
    for diagnostic in bag.diagnostics:
        span = getattr(diagnostic, "span", None)
        if span is None:
            continue
        raw_file = str(getattr(span, "file", ""))
        if raw_file == str(BUFFER_PATH) or raw_file == "<buffer>":
            key = BUFFER_PATH
        else:
            key = normalize_path(Path(raw_file))
        if key not in known_paths:
            continue
        grouped.setdefault(key, []).append(diagnostic)

    return AnalysisResult(
        diagnostics=grouped,
        sources=sources,
        index=index,
        context=merged,
        entry_module=entry_module,
        modules=dict(module_paths),
    )


def _under_roots(path: Path, index: ProjectIndex) -> bool:
    resolved = normalize_path(path)
    for root in list(index.project_roots) + list(index.package_roots.values()):
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


# ---------------------------------------------------------------------------
# VirtualASM (``.vas``) analysis (v0.2.4-PreRelease1)
# ---------------------------------------------------------------------------


@dataclass
class VasIssue:
    """One VirtualASM assembly error produced by :mod:`larkin.vas`."""

    code: str
    message: str
    line: int = 1
    severity: int = 1


def _vas_module() -> Any | None:
    """Import :mod:`larkin.vas` lazily; ``None`` when unavailable.

    The assembler is optional from the language server's point of view: an
    installation without the VirtualASM engine (or a partially written one)
    simply gets no ``.vas`` diagnostics instead of crashing the server.
    """
    try:
        from . import vas  # type: ignore[attr-defined]
    except Exception:
        return None
    if not callable(getattr(vas, "assemble", None)):
        return None
    return vas


def _vas_issues_for_source(source: str, vas: Any | None) -> list[VasIssue]:
    """Assemble ``source`` and translate ``VasError`` into a :class:`VasIssue`."""
    if vas is None:
        return []
    try:
        vas.assemble(source)
    except Exception as exc:
        error_type = getattr(vas, "VasError", None)
        is_vas_error = isinstance(error_type, type) and isinstance(exc, error_type)
        if is_vas_error:
            code = str(getattr(exc, "code", "") or "VASM100")
            raw_line = getattr(exc, "line", 1)
            try:
                line = int(raw_line)
            except (TypeError, ValueError):
                line = 1
            line = max(1, line)
            message = str(exc) or f"line {line}: {code}"
            return [VasIssue(code=code, message=message, line=line)]
        # An unexpected failure inside the assembler must not take the LSP
        # down; surface it as a diagnostic instead of silently swallowing it.
        return [VasIssue(code="VASM000",
                         message=f"VirtualASM assembler error: {exc}", line=1)]
    return []


def analyze_vas_source(source: str) -> list[VasIssue]:
    """Assemble one VirtualASM source string; returns ``[]`` when valid/absent."""
    return _vas_issues_for_source(source, _vas_module())


def analyze_vas_files(
    index: ProjectIndex | None,
    overlays: dict[Path | str, str] | None = None,
    *,
    include_project: bool = True,
) -> dict[Path, list[VasIssue]]:
    """Assemble open ``.vas`` overlays and (optionally) project ``.vas`` files.

    Open buffers are always analysed, even when ``include_project`` is false
    (low-memory mode / project analysis disabled); project files are taken
    from ``index.vas_files`` only when ``include_project`` is true, and the
    caller decides that from the project-analysis setting and truncation.
    Returns ``{}`` when :mod:`larkin.vas` cannot be imported, and otherwise one
    entry per analysed file (valid files map to an empty list).
    """
    vas = _vas_module()
    if vas is None:
        return {}
    overlays = overlays or {}
    sources: dict[Path, str] = {}
    candidates: list[Path] = []
    for raw_path, text in overlays.items():
        path = raw_path if isinstance(raw_path, Path) else Path(raw_path)
        key = path if _is_virtual(path) else normalize_path(path)
        if key.suffix.lower() != ".vas":
            continue
        if key in sources:
            continue
        sources[key] = text
        candidates.append(key)
    if include_project and index is not None:
        for raw_path in getattr(index, "vas_files", []) or []:
            key = normalize_path(Path(raw_path))
            if key in sources:
                continue
            try:
                sources[key] = key.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            candidates.append(key)
    result: dict[Path, list[VasIssue]] = {}
    for key in candidates:
        result[key] = _vas_issues_for_source(sources[key], vas)
    return result

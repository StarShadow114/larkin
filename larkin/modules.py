"""Module discovery and import-graph construction.

One module == one ``.lk`` file.  Module paths are derived from the location of
the entry file (the *source root* is the entry file's directory):

    src/main.lk        -> module "main"
    src/util/str.lk    -> module "util::str"

Imports are resolved against the source root and the source roots of declared
dependencies (``project.yml`` ``dependencies:``).  Dependency modules keep
their dependency name as the first path segment: ``import http::client``
resolves to the ``client.lk`` file of the ``http`` dependency.

Pass 1 (this module) only discovers files and the module dependency graph.  It
does not resolve imported *items* — that is the type checker's job, because it
needs the exported interfaces.
"""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from . import ast, header
from .diag import DiagnosticBag
from .span import Span

__all__ = [
    "LoadedProject",
    "discover",
    "module_name_for",
    "source_hash",
    "scan_imports",
]


@dataclass
class LoadedProject:
    """Result of discovery: parsed modules, their files and dependency graph."""

    root: Path
    config: object  # project.ProjectConfig (avoid an import cycle)
    entry_module: str
    modules: dict[str, ast.Module] = field(default_factory=dict)
    paths: dict[str, Path] = field(default_factory=dict)
    deps: dict[str, list[str]] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)
    src_root: Path = Path(".")
    dep_roots: dict[str, Path] = field(default_factory=dict)
    contexts: dict[str, header.CompileContext] = field(default_factory=dict)

    def merged_context(
        self, bag: DiagnosticBag | None = None
    ) -> header.CompileContext:
        """Merge the header context of every module (dependencies first)."""
        merged = header.CompileContext()
        for module in self.order:
            context = self.contexts.get(module)
            if context is not None:
                merged.merge(context, bag)
        return merged

    @property
    def entry(self) -> ast.Module:
        return self.modules[self.entry_module]


def module_name_for(path: Path, src_root: Path) -> str:
    """Return the ``a::b`` module path for a source file."""
    try:
        relative = path.resolve().relative_to(src_root.resolve())
    except ValueError:
        relative = Path(path.name)
    no_suffix = relative.with_suffix("")
    return "::".join(no_suffix.parts)


def source_hash(path: Path) -> str:
    """SHA-256 of the raw source bytes (used by the incremental cache)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def scan_imports(module: ast.Module) -> list[ast.ImportDecl]:
    return [decl for decl in module.decls if isinstance(decl, ast.ImportDecl)]


def _dependency_source_root(dep_path: Path) -> Path:
    """Source root of a path/git dependency (for import resolution)."""
    config_path = dep_path / "project.yml"
    if config_path.exists():
        try:
            from .project import load_project

            bag = DiagnosticBag()
            config = load_project(dep_path, bag)
            if config.entry.exists():
                return config.entry.parent
        except Exception:  # pragma: no cover - dependency config is best effort
            pass
    if (dep_path / "src").is_dir():
        return dep_path / "src"
    return dep_path


def _prepare_dependencies(config, bag: DiagnosticBag) -> dict[str, Path]:
    """Materialise dependency roots; returns ``{dep_name: source_root}``.

    LMM packages already installed in the project environment (``.larkin-venv``)
    are appended to the roots under their package name, so ``import pkg`` and
    ``import pkg::module`` resolve exactly like dependency-prefixed imports.
    """
    roots: dict[str, Path] = {}
    try:
        from . import lmm

        for name, root in lmm.package_roots(config).items():
            path = Path(root)
            if path.is_dir():
                roots[name] = path
    except Exception:  # pragma: no cover - defensive: package layer unavailable
        pass
    for name, dep in getattr(config, "dependencies", {}).items():
        dep_path = getattr(dep, "path", None)
        git_url = getattr(dep, "git", None)
        tag = getattr(dep, "tag", None)
        if dep_path is None and git_url:
            cache_dir = getattr(config.incremental, "cache_dir", ".larkin-cache")
            base = Path(cache_dir)
            if not base.is_absolute():
                base = Path(config.root) / base
            target = base / "deps" / f"{name}-{tag or 'default'}"
            if not (target / ".git").exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                command = ["git", "clone", "--depth", "1"]
                if tag:
                    command += ["--branch", tag]
                command += [git_url, str(target)]
                try:
                    result = subprocess.run(
                        command, capture_output=True, text=True, timeout=180
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    bag.add(
                        "E0603",
                        _dep_span(config),
                        path=f"dependencies.{name}.git",
                        value=git_url,
                        expected=f"a clonable git repository ({exc})",
                    )
                    continue
                if result.returncode != 0:
                    bag.add(
                        "E0603",
                        _dep_span(config),
                        path=f"dependencies.{name}.git",
                        value=git_url,
                        expected="a clonable git repository "
                        f"({(result.stderr or '').strip().splitlines()[-1] if result.stderr else 'git clone failed'})",
                    )
                    continue
            dep_path = target
        if dep_path is None:
            continue
        dep_root = Path(dep_path)
        if not dep_root.is_absolute():
            dep_root = Path(config.root) / dep_root
        if not dep_root.exists():
            bag.add(
                "E0603",
                _dep_span(config),
                path=f"dependencies.{name}.path",
                value=str(dep_root),
                expected="an existing directory",
            )
            continue
        roots[name] = _dependency_source_root(dep_root)
    return roots


def _dep_span(config) -> Span:
    path = getattr(config, "config_path", None) or (
        Path(getattr(config, "root", ".")) / "project.yml"
    )
    return Span(str(path), 1, 1, 1, 1, 0, 0)


class _Discoverer:
    def __init__(self, config, bag: DiagnosticBag) -> None:
        self.config = config
        self.bag = bag
        self.src_root = Path(config.entry).parent
        self.project_root = Path(getattr(config, "root", self.src_root))
        self.extra_roots = [
            Path(root) for root in getattr(config, "extra_source_roots", [])
        ]
        stdlib_root = Path(__file__).resolve().parent.parent / "stdlib"
        if stdlib_root.is_dir():
            self.extra_roots.append(stdlib_root)
        self.dep_roots = _prepare_dependencies(config, bag)
        self.module_roots: dict[str, Path] = {}
        self.modules: dict[str, ast.Module] = {}
        self.paths: dict[str, Path] = {}
        self.deps: dict[str, list[str]] = {}
        self.contexts: dict[str, header.CompileContext] = {}

    # -- file lookup ---------------------------------------------------
    def find_module_file(
        self, segments: list[str], importer_root: Path | None = None
    ) -> Path | None:
        """Resolve an import path to a source file.

        Search order: the importing module's own root (so dependency-internal
        imports stay inside the dependency), the project source root, any
        extra roots (test mode), then a dependency-name prefix.
        """
        if not segments:
            return None
        if segments[0] in self.dep_roots:
            root = self.dep_roots[segments[0]]
            rest = segments[1:]
            candidate = self._candidate(root, rest)
            return candidate
        roots: list[Path] = []
        if importer_root is not None:
            roots.append(importer_root)
        roots.append(self.src_root)
        if self.project_root not in roots:
            roots.append(self.project_root)
        roots.extend(self.extra_roots)
        from . import langdebug

        for root in roots:
            candidate = self._candidate(root, segments)
            if candidate is not None:
                langdebug.log(
                    "resolve", module="::".join(segments),
                    importer_root=str(importer_root),
                    found=str(candidate), root=str(root),
                )
                return candidate
        langdebug.log(
            "resolve-miss", module="::".join(segments),
            importer_root=str(importer_root),
            roots=",".join(str(root) for root in roots),
        )
        return None

    @staticmethod
    def _candidate(root: Path, segments: list[str]) -> Path | None:
        candidate = root
        for part in segments:
            candidate = candidate / part
        file_candidate = candidate.with_suffix(".lk")
        if file_candidate.is_file():
            return file_candidate
        # Directory modules: `path/to/mod.lk`.
        directory_candidate = candidate / "mod.lk"
        if directory_candidate.is_file():
            return directory_candidate
        return None

    def _resolve_import_targets(
        self, decl: ast.ImportDecl, importer_root: Path
    ) -> list[str]:
        """Return module paths this import needs (best effort, no item check)."""
        if not decl.path:
            return []
        targets: list[str] = []
        full = self.find_module_file(decl.path, importer_root)
        if full is not None:
            return ["::".join(decl.path)]
        # `import a::b::item`: item lives in module a::b
        if (
            len(decl.path) > 1
            and self.find_module_file(decl.path[:-1], importer_root) is not None
        ):
            targets.append("::".join(decl.path[:-1]))
        return targets

    # -- parsing -------------------------------------------------------
    def _root_for_file(self, path: Path, importer_root: Path) -> Path:
        """Deepest known source root containing ``path``."""
        candidates: list[Path] = list(self.dep_roots.values())
        candidates.append(self.src_root)
        candidates.extend(self.extra_roots)
        candidates.append(importer_root)
        resolved = path.resolve()
        best: Path | None = None
        best_depth = -1
        for root in candidates:
            try:
                relative = resolved.relative_to(root.resolve())
            except ValueError:
                continue
            if len(relative.parts) > best_depth:
                best = root
                best_depth = len(relative.parts)
        return best if best is not None else importer_root

    def _root_for_module(self, module_path: str, path: Path) -> Path:
        """Root directory a module's imports are resolved against."""
        if module_path in self.module_roots:
            return self.module_roots[module_path]
        return self._root_for_file(path, self.src_root)

    def load(self, path: Path, module_path: str, root: Path | None = None) -> ast.Module:
        if module_path in self.modules:
            return self.modules[module_path]
        from .parser import parse_script, parse_source

        from . import langdebug

        langdebug.log("module/parse-start", module=module_path, path=str(path))
        cleaned, context = header.preprocess_file(path, self.bag)
        if str(path).lower().endswith(".lks"):
            module = parse_script(cleaned, str(path), module_path, self.bag)
        else:
            module = parse_source(cleaned, str(path), module_path, self.bag)
        langdebug.log(
            "module/parse-done",
            module=module_path,
            declarations=len(module.decls),
            chars=len(cleaned),
        )
        module.header_context = context
        self.contexts[module_path] = context
        self.modules[module_path] = module
        self.paths[module_path] = path
        self.module_roots[module_path] = (
            root if root is not None else self._root_for_file(path, self.src_root)
        )
        return module

    # -- graph ---------------------------------------------------------
    def run(self) -> LoadedProject:
        entry_path = Path(self.config.entry)
        entry_module = module_name_for(entry_path, self.src_root)
        queue: list[tuple[str, Path, Path]] = [
            (entry_module, entry_path, self.src_root)
        ]
        from . import langdebug

        langdebug.log(
            "discover/start",
            entry=entry_module,
            entry_path=str(entry_path),
            src_root=str(self.src_root),
            roots=",".join(str(item) for item in self.extra_roots),
        )
        while queue:
            module_path, path, root = queue.pop(0)
            if module_path in self.modules:
                continue
            langdebug.log(
                "discover/module",
                module=module_path,
                path=str(path),
                queue_remaining=len(queue),
            )
            module = self.load(path, module_path, root)
            edges: list[str] = []
            for decl in scan_imports(module):
                langdebug.log(
                    "discover/import",
                    module=module_path,
                    import_path="::".join(decl.path),
                    import_kind=getattr(decl, "import_kind", ""),
                )
                targets = self._resolve_import_targets(decl, root)
                if not targets:
                    joined = "::".join(decl.path) if decl.path else "<empty>"
                    expected = (
                        f"a source file for module `{'::'.join(decl.path[:-1])}`"
                        if len(decl.path) > 1
                        else "an existing module file"
                    )
                    self.bag.add(
                        "E0502",
                        decl.span,
                        module=joined,
                    )
                    continue
                for target in targets:
                    edges.append(target)
                    target_file = self.find_module_file(target.split("::"))
                    if target_file is None:  # pragma: no cover - defensive
                        continue
                    if target not in self.modules:
                        queue.append(
                            (target, target_file,
                             self._root_for_file(target_file, root))
                        )
            self.deps[module_path] = list(dict.fromkeys(edges))
            langdebug.log(
                "discover/edges", module=module_path,
                deps=",".join(self.deps[module_path]),
            )

        order = self._topological_order(entry_module)
        langdebug.log(
            "discover/order",
            order=",".join(order),
            module_count=len(self.modules),
        )
        return LoadedProject(
            root=Path(self.config.root),
            config=self.config,
            entry_module=entry_module,
            modules=self.modules,
            paths=self.paths,
            deps=self.deps,
            order=order,
            src_root=self.src_root,
            dep_roots=self.dep_roots,
            contexts=self.contexts,
        )

    def _topological_order(self, entry_module: str) -> list[str]:
        order: list[str] = []
        state: dict[str, int] = {}  # 1 = visiting, 2 = done
        stack: list[str] = []

        def visit(module: str) -> None:
            marker = state.get(module, 0)
            if marker == 2:
                return
            if marker == 1:
                # Cycle: report the import declaration that closes it.
                cycle_start = stack.index(module)
                cycle = stack[cycle_start:] + [module]
                # The import that closes the cycle lives in the module that is
                # currently being visited (the top of the stack).
                decl = self._find_import_to(stack[-1] if stack else module, module)
                span = decl.span if decl else _dep_span(self.config)
                chain = " -> ".join(cycle)
                self.bag.add("E0501", span, chain=chain)
                return
            state[module] = 1
            stack.append(module)
            for dep in self.deps.get(module, []):
                if dep in self.modules:
                    visit(dep)
            stack.pop()
            state[module] = 2
            order.append(module)

        for module in list(self.modules):
            visit(module)
        if entry_module in order:
            # Entry last so dependencies are compiled first.
            order.remove(entry_module)
            order.append(entry_module)
        return order

    def _find_import_to(self, module: str, target: str) -> ast.ImportDecl | None:
        node = self.modules.get(module)
        if node is None:
            return None
        for decl in scan_imports(node):
            if "::".join(decl.path) == target:
                return decl
        return None


def discover(config, bag: DiagnosticBag) -> LoadedProject:
    """Parse the entry module and every transitively imported module.

    Declared third-party packages are ensured before module discovery: any
    missing package is downloaded and installed into the project environment
    automatically (``lmm.ensure_installed``).  Install failures are reported as
    ``E12xx`` diagnostics and abort discovery before import errors could cascade.

    Args:
        config: A :class:`larkin.project.ProjectConfig`.
        bag: Diagnostic sink; module/import errors are reported here.

    Returns:
        A :class:`LoadedProject` with parsed modules in dependency order.
    """
    packages = getattr(config, "packages", None)
    if packages:
        from . import lmm

        lmm.ensure_installed(config, bag)
        if bag.has_errors:
            entry = Path(getattr(config, "entry", Path("main.lk")))
            return LoadedProject(
                root=Path(getattr(config, "root", entry.parent)),
                config=config,
                entry_module=module_name_for(entry, entry.parent),
                src_root=entry.parent,
            )
    return _Discoverer(config, bag).run()

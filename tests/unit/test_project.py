"""Unit tests for the ``project.yml`` model and loader (section 7)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from larkin.diag import DiagnosticBag
from larkin.project import (
    CompilerOptions,
    FormatOptions,
    IncrementalOptions,
    LmmOptions,
    PackageSpec,
    TestOptions,
    Task,
    default_config,
    find_project,
    load_project,
    load_project_for_target,
    locate_config,
    write_default_project,
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class ProjectConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "demo"
        self.root.mkdir()

    def _config(self, text: str) -> Path:
        return _write(self.root / "project.yml", text)

    def _entry(self, name: str = "src/main.lk") -> Path:
        return _write(self.root / name, "fn main() -> Void {\n}\n")

    def _load(self) -> tuple[object, DiagnosticBag]:
        bag = DiagnosticBag()
        config = load_project(self.root, bag)
        return config, bag

    @staticmethod
    def _by_code(bag: DiagnosticBag, code: str) -> list:
        return [diag for diag in bag.diagnostics if diag.code == code]

    # -- defaults ------------------------------------------------------
    def test_default_config(self) -> None:
        config = default_config(self.root)
        self.assertEqual(config.root, self.root)
        self.assertIsNone(config.config_path)
        self.assertEqual(config.name, "demo")
        self.assertEqual(config.version, "0.2.4-PreRelease2")
        self.assertEqual(config.authors, [])
        self.assertEqual(config.description, "")
        self.assertEqual(config.lang, "en")
        self.assertEqual(config.entry, self.root / "src" / "main.lk")
        self.assertEqual(config.output, self.root / "build" / "demo")
        self.assertEqual(
            config.compiler,
            CompilerOptions(
                optimization=2, debug_info=True, warnings_as_errors=False, target="vm"
            ),
        )
        self.assertEqual(config.dependencies, {})
        self.assertEqual(config.packages, {})
        self.assertEqual(config.lmm, LmmOptions())
        self.assertEqual(
            config.incremental,
            IncrementalOptions(
                enabled=True, cache_dir=".larkin-cache", lock_timeout_ms=5000
            ),
        )
        self.assertEqual(
            config.format,
            FormatOptions(indent=4, max_width=100, trailing_comma=True),
        )
        self.assertEqual(config.test, TestOptions(dir="tests", pattern="*_test.lk"))
        self.assertEqual(config.raw, {})

    def test_minimal_project_uses_defaults(self) -> None:
        self._config("name: demo\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.name, "demo")
        self.assertEqual(config.version, "0.2.4-PreRelease2")
        self.assertEqual(config.entry, self.root / "src" / "main.lk")
        self.assertEqual(config.output, self.root / "build" / "demo")
        self.assertEqual(config.config_path, self.root / "project.yml")
        self.assertEqual(config.raw, {"name": "demo"})
        self.assertFalse(config.compiler.warnings_as_errors)

    def test_full_sample_from_spec(self) -> None:
        (self.root / "libs" / "lib").mkdir(parents=True)
        self._entry()
        self._config(
            "name: demo\n"
            "version: 1.2.3\n"
            "authors:\n"
            "  - Alice\n"
            "  - Bob\n"
            'description: "A demo project"\n'
            "lang: zh\n"
            "entry: src/main.lk\n"
            "output: out/demo\n"
            "compiler:\n"
            "  optimization: 3\n"
            "  debug_info: false\n"
            "  warnings_as_errors: true\n"
            "  target: native\n"
            "dependencies:\n"
            "  local:\n"
            "    path: libs/lib\n"
            "  remote:\n"
            '    git: "https://example.com/remote.git"\n'
            "    tag: v1.0.0\n"
            "incremental:\n"
            "  enabled: false\n"
            "  cache_dir: .cache\n"
            "  lock_timeout_ms: 2500\n"
            "format:\n"
            "  indent: 2\n"
            "  max_width: 80\n"
            "  trailing_comma: false\n"
            "test:\n"
            "  dir: spec\n"
            '  pattern: "*_spec.lk"\n'
        )
        config, bag = self._load()
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.version, "1.2.3")
        self.assertEqual(config.authors, ["Alice", "Bob"])
        self.assertEqual(config.description, "A demo project")
        self.assertEqual(config.lang, "zh")
        self.assertEqual(config.entry, self.root / "src" / "main.lk")
        self.assertEqual(config.output, self.root / "out" / "demo")
        self.assertEqual(config.compiler.optimization, 3)
        self.assertFalse(config.compiler.debug_info)
        self.assertTrue(config.compiler.warnings_as_errors)
        self.assertEqual(config.compiler.target, "native")
        self.assertEqual(len(config.dependencies), 2)
        self.assertEqual(
            config.dependencies["local"].path, self.root / "libs" / "lib"
        )
        self.assertIsNone(config.dependencies["local"].git)
        self.assertEqual(
            config.dependencies["remote"].git, "https://example.com/remote.git"
        )
        self.assertEqual(config.dependencies["remote"].tag, "v1.0.0")
        self.assertIsNone(config.dependencies["remote"].path)
        self.assertFalse(config.incremental.enabled)
        self.assertEqual(config.incremental.cache_dir, ".cache")
        self.assertEqual(config.incremental.lock_timeout_ms, 2500)
        self.assertEqual(config.format.indent, 2)
        self.assertEqual(config.format.max_width, 80)
        self.assertFalse(config.format.trailing_comma)
        self.assertEqual(config.test.dir, "spec")
        self.assertEqual(config.test.pattern, "*_spec.lk")

    # -- unknown fields ------------------------------------------------
    def test_unknown_fields_warn(self) -> None:
        self._config(
            "name: demo\n"
            "extra: 1\n"
            "compiler:\n"
            "  optimization: 2\n"
            "  turbo: true\n"
        )
        self._entry()
        _config, bag = self._load()
        self.assertEqual(bag.errors, [])
        warnings = self._by_code(bag, "W0601")
        self.assertEqual(len(warnings), 2)
        paths = {diag.args.get("path") for diag in warnings}
        self.assertEqual(paths, {"extra", "compiler.turbo"})

    # -- type errors ---------------------------------------------------
    def test_type_mismatch(self) -> None:
        self._config("name: 42\nauthors: Bob\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0602")
        self.assertEqual(len(errors), 2)
        by_path = {diag.args["path"]: diag.args for diag in errors}
        self.assertEqual(by_path["name"]["expected"], "string")
        self.assertEqual(by_path["name"]["actual"], "integer")
        self.assertEqual(by_path["authors"]["expected"], "sequence")
        self.assertEqual(by_path["authors"]["actual"], "string")

    def test_nested_section_type_mismatch(self) -> None:
        self._config("compiler: 7\nformat:\n  indent: maybe\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0602")
        paths = {diag.args["path"] for diag in errors}
        self.assertIn("compiler", paths)
        self.assertIn("format.indent", paths)

    # -- invalid values ------------------------------------------------
    def test_invalid_enum_values(self) -> None:
        self._config(
            "lang: fr\n"
            "compiler:\n"
            "  optimization: 9\n"
            "  target: wasm\n"
        )
        self._entry()
        config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        paths = {diag.args["path"] for diag in errors}
        self.assertEqual(
            paths, {"lang", "compiler.optimization", "compiler.target"}
        )
        self.assertEqual(config.lang, "en")
        self.assertEqual(config.compiler.optimization, 2)
        self.assertEqual(config.compiler.target, "vm")

    def test_invalid_incremental_format_test_values(self) -> None:
        self._config(
            "incremental:\n"
            "  lock_timeout_ms: 0\n"
            "format:\n"
            "  indent: 12\n"
            "  max_width: 0\n"
            "test:\n"
            '  pattern: "*_test.txt"\n'
        )
        self._entry()
        config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        paths = {diag.args["path"] for diag in errors}
        self.assertEqual(
            paths,
            {
                "incremental.lock_timeout_ms",
                "format.indent",
                "format.max_width",
                "test.pattern",
            },
        )
        self.assertEqual(config.incremental.lock_timeout_ms, 5000)
        self.assertEqual(config.format.indent, 4)
        self.assertEqual(config.format.max_width, 100)
        self.assertEqual(config.test.pattern, "*_test.lk")

    def test_yaml_syntax_error(self) -> None:
        # Flow collections are supported now; use a genuinely unterminated one.
        self._config("dependencies: {lib: 1\n")
        config, bag = self._load()
        errors = self._by_code(bag, "E0611")
        self.assertEqual(len(errors), 1)
        self.assertIn("flow", errors[0].args["message"])
        self.assertEqual(errors[0].args["line"], 1)
        self.assertIn("col", errors[0].args)
        self.assertIn("path", errors[0].args)
        self.assertEqual(config.name, "demo")

    # -- filesystem/path rules ----------------------------------------
    def test_missing_project_file(self) -> None:
        config, bag = self._load()
        errors = self._by_code(bag, "E0601")
        self.assertEqual(len(errors), 1)
        self.assertEqual(
            errors[0].args["path"], str(self.root / "project.yml")
        )
        self.assertEqual(config.name, "demo")

    def test_missing_entry_file(self) -> None:
        self._config("entry: src/nope.lk\n")
        config, bag = self._load()
        errors = self._by_code(bag, "E0604")
        self.assertEqual(len(errors), 1)
        self.assertTrue(errors[0].args["path"].endswith("src/nope.lk"))
        self.assertTrue(str(config.entry).endswith("src/nope.lk"))

    def test_output_path_escape(self) -> None:
        self._config("output: ../outside\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0605")
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].args["path"], "output")
        self.assertEqual(errors[0].args["value"], "../outside")

    def test_output_absolute_path_rejected(self) -> None:
        absolute = str(self.base / "elsewhere")
        self._config(f"output: {absolute}\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0605")
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].args["value"], absolute)

    def test_relative_output_resolved(self) -> None:
        self._config("output: dist/app\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.output, self.root / "dist" / "app")

    # -- dependencies --------------------------------------------------
    def test_dependency_path_ok(self) -> None:
        (self.root / "libs" / "local").mkdir(parents=True)
        self._config("dependencies:\n  local:\n    path: libs/local\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertIsNone(config.dependencies["local"].git)
        self.assertEqual(
            config.dependencies["local"].path, self.root / "libs" / "local"
        )

    def test_dependency_path_missing(self) -> None:
        self._config("dependencies:\n  local:\n    path: libs/missing\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        self.assertEqual(len(errors), 1)
        self.assertEqual(
            errors[0].args["path"], "dependencies.local.path"
        )

    def test_dependency_git_requires_tag(self) -> None:
        self._config(
            'dependencies:\n  remote:\n    git: "https://example.com/x.git"\n'
        )
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        self.assertEqual(len(errors), 1)
        self.assertIn("tag", errors[0].args["path"])

    def test_dependency_git_and_path_conflict(self) -> None:
        (self.root / "libs" / "local").mkdir(parents=True)
        self._config(
            "dependencies:\n"
            "  broken:\n"
            '    git: "https://example.com/x.git"\n'
            "    path: libs/local\n"
        )
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].args["path"], "dependencies.broken")

    def test_dependency_path_outside_root_allowed(self) -> None:
        # Path dependencies may be siblings of the project (or anywhere on
        # disk); only `output` is required to stay inside the project root.
        sibling = self.base / "libproj"
        sibling.mkdir()
        self._config("dependencies:\n  local:\n    path: ../libproj\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.dependencies["local"].path, sibling)
        self.assertIsNone(config.dependencies["local"].git)

    def test_dependency_path_missing_directory(self) -> None:
        self._config("dependencies:\n  local:\n    path: ../nope\n")
        self._entry()
        _config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].args["path"], "dependencies.local.path")
        self.assertEqual(errors[0].args["value"], "../nope")

    def test_dependency_git_ok(self) -> None:
        self._config(
            "dependencies:\n"
            "  remote:\n"
            '    git: "https://example.com/x.git"\n'
            "    tag: v2.0.0\n"
        )
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.dependencies["remote"].tag, "v2.0.0")

    # -- packages / lmm ------------------------------------------------
    def test_packages_string_and_mapping_forms(self) -> None:
        self._config(
            "packages:\n"
            '  mathx: "1.0.0"\n'
            "  textkit: {version: 2.1.0, registry: 'file:///tmp/registry'}\n"
            "  latest: {}\n"
            "lmm:\n"
            "  registry: /tmp/local-registry\n"
            "  venv: .venv-larkin\n"
            "  timeout: 12.5\n"
        )
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.packages["mathx"], PackageSpec("mathx", "1.0.0"))
        self.assertEqual(
            config.packages["textkit"],
            PackageSpec("textkit", "2.1.0", "file:///tmp/registry"),
        )
        self.assertEqual(config.packages["latest"].version, "*")
        self.assertIsNone(config.packages["latest"].registry)
        self.assertEqual(config.lmm.registry, "/tmp/local-registry")
        self.assertEqual(config.lmm.venv, ".venv-larkin")
        self.assertEqual(config.lmm.timeout, 12.5)

    def test_lmm_defaults(self) -> None:
        self._config("name: demo\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.errors, [])
        self.assertEqual(
            config.lmm.registry,
            "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main",
        )
        self.assertEqual(config.lmm.venv, ".larkin-venv")
        self.assertEqual(config.lmm.timeout, 20.0)

    def test_packages_validation_errors(self) -> None:
        self._config(
            "dependencies:\n"
            "  dup:\n"
            "    path: libs/x\n"
            "packages:\n"
            "  Bad-Name: '1.0.0'\n"
            "  dup: '1.0.0'\n"
            "  empty: ''\n"
            "  typed: {version: 2}\n"
            "  registry: {version: '1.0.0', registry: ''}\n"
            "  wrong: [1, 2]\n"
            "lmm:\n"
            "  registry: ''\n"
            "  venv: ''\n"
            "  timeout: 0\n"
        )
        (self.root / "libs" / "x").mkdir(parents=True)
        self._entry()
        config, bag = self._load()
        errors = self._by_code(bag, "E0603")
        paths = {error.args["path"] for error in errors}
        self.assertIn("packages.Bad-Name", paths)
        self.assertIn("packages.dup", paths)
        self.assertIn("packages.empty", paths)
        self.assertIn("packages.registry.registry", paths)
        self.assertIn("lmm.registry", paths)
        self.assertIn("lmm.venv", paths)
        self.assertIn("lmm.timeout", paths)
        type_errors = self._by_code(bag, "E0602")
        type_paths = {error.args["path"] for error in type_errors}
        self.assertIn("packages.typed.version", type_paths)
        self.assertIn("packages.wrong", type_paths)
        self.assertEqual(config.lmm.timeout, 20.0)
        self.assertEqual(config.packages["wrong"] if "wrong" in config.packages else None, None)

    def test_packages_unknown_keys_warn(self) -> None:
        self._config(
            "packages:\n"
            "  ok: {version: '1.0.0', extra: true}\n"
            "lmm:\n"
            "  unknown: 1\n"
        )
        self._entry()
        _config, bag = self._load()
        warnings = self._by_code(bag, "W0601")
        paths = {warning.args["path"] for warning in warnings}
        self.assertIn("packages.ok.extra", paths)
        self.assertIn("lmm.unknown", paths)

    def test_write_default_project_includes_lmm_and_gitignore(self) -> None:
        new_root = self.base / "newpkg"
        write_default_project(new_root)
        self.assertIn(".larkin-venv/", (new_root / ".gitignore").read_text())
        bag = DiagnosticBag()
        config = load_project(new_root, bag)
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.packages, {})
        self.assertEqual(config.lmm, LmmOptions())

    # -- discovery -----------------------------------------------------
    def test_find_project_walks_up(self) -> None:
        self._config("name: demo\n")
        nested = self.root / "a" / "b"
        nested.mkdir(parents=True)
        self.assertEqual(find_project(nested), self.root)
        self.assertEqual(find_project(self.root), self.root)
        self.assertEqual(find_project(self.root / "project.yml"), self.root)
        other = self.base / "other"
        other.mkdir()
        self.assertIsNone(find_project(other))

    def test_locate_config(self) -> None:
        self._config("name: demo\n")
        entry = self._entry()
        self.assertEqual(locate_config(self.root), self.root / "project.yml")
        self.assertEqual(locate_config(entry), self.root / "project.yml")
        empty = self.base / "empty"
        empty.mkdir()
        self.assertIsNone(locate_config(empty))

    def test_load_project_for_target_file_overrides_entry(self) -> None:
        self._config("name: demo\n")
        self._entry()
        other = _write(self.root / "src" / "other.lk", "fn main() -> Void {\n}\n")
        bag = DiagnosticBag()
        config = load_project_for_target(other, bag)
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.entry, other.absolute())
        bag_dir = DiagnosticBag()
        config_dir = load_project_for_target(self.root, bag_dir)
        self.assertEqual(bag_dir.errors, [])
        self.assertEqual(config_dir.entry, self.root / "src" / "main.lk")

    # -- scaffolding ---------------------------------------------------
    def test_write_default_project(self) -> None:
        new_root = self.base / "newproj"
        config_path = write_default_project(new_root)
        self.assertEqual(config_path, new_root / "project.yml")
        self.assertTrue(config_path.is_file())
        self.assertTrue((new_root / "src" / "main.lk").is_file())
        self.assertTrue((new_root / ".gitignore").is_file())
        bag = DiagnosticBag()
        config = load_project(new_root, bag)
        self.assertEqual(bag.errors, [])
        self.assertEqual(config.name, "newproj")
        self.assertEqual(config.output, new_root / "build" / "newproj")
        with self.assertRaises(FileExistsError):
            write_default_project(new_root)

    # -- YAML flow collections (yamlparse flow support) ----------------
    def test_yaml_flow_collections(self) -> None:
        self._config(
            "name: demo\n"
            "authors: [Alice, Bob]\n"
            "dependencies: {}\n"
            "compiler: {optimization: 3, debug_info: false}\n"
        )
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.authors, ["Alice", "Bob"])
        self.assertEqual(config.dependencies, {})
        self.assertEqual(config.compiler.optimization, 3)
        self.assertFalse(config.compiler.debug_info)
        self.assertFalse(config.compiler.warnings_as_errors)
        self.assertEqual(config.compiler.target, "vm")

    def test_yaml_flow_empty_collections(self) -> None:
        self._config("authors: []\ndependencies: {}\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.authors, [])
        self.assertEqual(config.dependencies, {})

    def test_yaml_flow_dependency_sibling(self) -> None:
        # Nested flow mapping with a sibling path dependency (outside root).
        sibling = self.base / "x"
        sibling.mkdir()
        self._config("dependencies:\n  x: {path: ../x}\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(config.dependencies["x"].path, sibling)
        self.assertEqual(self._by_code(bag, "E0605"), [])

    def test_yaml_flow_dependency_value(self) -> None:
        (self.root / "libs" / "x").mkdir(parents=True)
        self._config("dependencies:\n  x: {path: libs/x}\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(len(config.dependencies), 1)
        self.assertEqual(config.dependencies["x"].path, self.root / "libs" / "x")
        self.assertIsNone(config.dependencies["x"].git)

    def test_yaml_invalid_flow_collection(self) -> None:
        self._config("authors: [1, 2\n")
        config, bag = self._load()
        errors = self._by_code(bag, "E0611")
        self.assertEqual(len(errors), 1)
        self.assertIn("flow", errors[0].args["message"])
        self.assertEqual(config.name, "demo")

    # -- load_project_for_target edge cases ----------------------------
    def test_load_project_for_target_dir_without_project(self) -> None:
        empty = self.base / "noproj"
        empty.mkdir()
        bag = DiagnosticBag()
        config = load_project_for_target(empty, bag)
        errors = self._by_code(bag, "E0601")
        self.assertEqual(len(errors), 1)
        self.assertEqual((empty / "project.yml").exists(), False)
        self.assertEqual(config.name, "noproj")

    def test_load_project_for_target_file_skips_entry_error(self) -> None:
        # The configured entry is missing, but an explicit .lk target exists:
        # loading that target must not report E0604 for the configured entry.
        self._config("name: demo\nentry: src/missing.lk\n")
        other = _write(self.root / "src" / "other.lk", "fn main() -> Void {\n}\n")
        bag = DiagnosticBag()
        config = load_project_for_target(other, bag)
        self.assertEqual(self._by_code(bag, "E0604"), [])
        self.assertEqual(config.entry, other.absolute())
        direct_bag = DiagnosticBag()
        load_project(self.root, direct_bag)
        self.assertEqual(len(self._by_code(direct_bag, "E0604")), 1)


class TaskSectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "demo"
        self.root.mkdir()

    def _config(self, text: str) -> Path:
        return _write(self.root / "project.yml", text)

    def _entry(self) -> Path:
        return _write(self.root / "src/main.lk", "fn main() -> Void {\n}\n")

    def _load(self) -> tuple[object, DiagnosticBag]:
        bag = DiagnosticBag()
        return load_project(self.root, bag), bag

    @staticmethod
    def _by_code(bag: DiagnosticBag, code: str) -> list:
        return [diag for diag in bag.diagnostics if diag.code == code]

    """``task:`` parsing, validation and defaults."""

    def test_default_has_no_tasks(self) -> None:
        config = default_config(self.root)
        self.assertEqual(config.tasks, {})

    def test_string_and_mapping_forms(self) -> None:
        self._config(
            "name: demo\n"
            "task:\n"
            "  hello: echo hi\n"
            "  check-all:\n"
            "    command: echo check\n"
            "    description: type check\n"
        )
        self._entry()
        config, bag = self._load()
        self.assertEqual(bag.diagnostics, [])
        self.assertEqual(
            config.tasks,
            {
                "hello": Task(name="hello", command="echo hi"),
                "check-all": Task(name="check-all", command="echo check",
                                  description="type check"),
            },
        )

    def test_invalid_task_name_is_reported(self) -> None:
        self._config("name: demo\ntask:\n  'bad name': echo hi\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(config.tasks, {})
        self.assertTrue(self._by_code(bag, "E0603"))

    def test_non_string_command_is_reported(self) -> None:
        self._config("name: demo\ntask:\n  broken: 42\n")
        self._entry()
        config, bag = self._load()
        self.assertEqual(config.tasks, {})
        self.assertTrue(self._by_code(bag, "E0602"))

    def test_unknown_task_key_is_reported(self) -> None:
        self._config(
            "name: demo\ntask:\n  hello:\n    command: echo hi\n    oops: 1\n"
        )
        self._entry()
        config, bag = self._load()
        self.assertIn("hello", config.tasks)
        self.assertTrue(self._by_code(bag, "W0601"))


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()

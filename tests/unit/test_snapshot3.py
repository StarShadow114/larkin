"""Unit tests for 0.2.5-Snapshot4.

Covers the environment-selected toolchain/project locations, the `larkin doc`
link planner (idempotence, conflicts and --force), and the registration of the
`std::zip` standard library.
"""

from __future__ import annotations

import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from larkin import __version__, bytecode, checker, cli, doclinks, lmm, lsp, project
from larkin import vm as vm_module

_ROOT = Path(__file__).resolve().parents[2]


class EnvironmentLocationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        (self.base / "toolchain").mkdir()
        (self.base / "userproj").mkdir()
        self.env = {"LARKIN_ROOT": str(self.base / "toolchain"),
                    "LARKIN_PROJECT": str(self.base / "userproj")}

    def test_version_is_snapshot3(self) -> None:
        self.assertEqual(__version__, "0.2.5-PreRelease1")
        self.assertEqual(project.DEFAULT_VERSION, "0.2.5-PreRelease1")

    def test_toolchain_root_and_project_env_root(self) -> None:
        with mock.patch.dict(os.environ, self.env, clear=False):
            self.assertEqual(project.toolchain_root(), self.base / "toolchain")
            self.assertEqual(project.project_env_root(), self.base / "userproj")
            self.assertEqual(cli._project_default(), self.base / "userproj")

    def test_missing_or_invalid_environment_is_ignored(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(project.toolchain_root())
            self.assertIsNone(project.project_env_root())
            self.assertEqual(cli._project_default(), Path("."))
        with mock.patch.dict(os.environ,
                            {"LARKIN_ROOT": str(self.base / "nope"),
                             "LARKIN_PROJECT": str(self.base / "nope")},
                            clear=False):
            self.assertIsNone(project.toolchain_root())
            self.assertIsNone(project.project_env_root())

    def test_explicit_cli_path_wins(self) -> None:
        with mock.patch.dict(os.environ, self.env, clear=False):
            namespace = types.SimpleNamespace(path="some/explicit/path")
            self.assertEqual(cli._arg(namespace, "path", cli._project_default()),
                             "some/explicit/path")

    def test_launchers_read_larkin_root(self) -> None:
        for name in ("bin/larkin", "bin/lmm"):
            text = (_ROOT / name).read_text(encoding="utf-8")
            self.assertIn("LARKIN_ROOT", text)
            self.assertIn('export LARKIN_ROOT="${repo_root}"', text)
            self.assertIn('if [ -n "${LARKIN_ROOT:-}" ]', text)
            self.assertIn('repo_root="$(cd "$LARKIN_ROOT" && pwd)"', text)
            # the classic Termux path is only a last-resort fallback branch
            self.assertIn('  repo_root="$(cd ~/codes/larkin/ && pwd)"\nfi', text)


class DocLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = self.base / "proj"
        self.root.mkdir()
        (self.root / "project.yml").write_text(
            'name: proj\nversion: "0.1.0"\nentry: src/main.lk\n',
            encoding="utf-8",
        )
        self.config = types.SimpleNamespace(root=self.root, raw={})
        venv = self.root / ".larkin-venv"
        package = venv / "packages" / "vas"
        (package / "src").mkdir(parents=True)
        (package / "src" / "mod.lk").write_text("export fn x() -> Void {}\n",
                                                encoding="utf-8")
        (package / "docs").mkdir()
        (package / "README.md").write_text("# vas\n", encoding="utf-8")
        (package / "docs" / "PRIMER.md").write_text("# primer\n", encoding="utf-8")
        (venv / "packages.json").write_text(json.dumps({
            "format": "larkin-venv", "format_version": 1,
            "packages": {"vas": {"version": "1.0.1", "dependencies": {}}},
        }), encoding="utf-8")

    def test_larkin_docs_root(self) -> None:
        docs = doclinks.larkin_docs_root()
        self.assertIsNotNone(docs)
        self.assertTrue((docs / "en" / "faq.md").is_file())

    def test_plan_is_check_only_and_idempotent(self) -> None:
        plan = doclinks.link_documentation(self.config, check_only=True)
        self.assertEqual([item.status for item in plan], ["planned", "planned"])
        self.assertEqual(plan[0].link, "docs/larkin-docs")
        self.assertEqual(plan[1].link, "docs/larkin-mod-docs/vas")
        self.assertFalse((self.root / "docs").exists())

        first = doclinks.link_documentation(self.config)
        self.assertEqual([item.status for item in first], ["linked", "linked"])
        link = self.root / "docs" / "larkin-docs"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), doclinks.larkin_docs_root())
        mod_link = self.root / "docs" / "larkin-mod-docs" / "vas"
        self.assertTrue(mod_link.is_symlink())
        self.assertTrue((mod_link / "README.md").is_file())

        again = doclinks.link_documentation(self.config)
        self.assertEqual([item.status for item in again],
                         ["unchanged", "unchanged"])

    def test_conflict_is_reported_not_overwritten(self) -> None:
        (self.root / "docs").mkdir()
        (self.root / "docs" / "larkin-docs").write_text("user notes\n",
                                                        encoding="utf-8")
        plan = doclinks.link_documentation(self.config)
        self.assertEqual(plan[0].status, "conflict")
        self.assertEqual((self.root / "docs" / "larkin-docs").read_text(
            encoding="utf-8"), "user notes\n")

    def test_force_replaces_stale_link(self) -> None:
        doclinks.link_documentation(self.config)
        link = self.root / "docs" / "larkin-docs"
        link.unlink()
        link.symlink_to(self.base, target_is_directory=True)
        plan = doclinks.link_documentation(self.config, force=True)
        self.assertEqual(plan[0].status, "relinked")
        self.assertEqual(link.resolve(), doclinks.larkin_docs_root())

    def test_package_without_docs_is_skipped(self) -> None:
        (self.root / ".larkin-venv" / "packages" / "vas" / "README.md").unlink()
        (self.root / ".larkin-venv" / "packages" / "vas" / "docs" / "PRIMER.md").unlink()
        (self.root / ".larkin-venv" / "packages" / "vas" / "docs").rmdir()
        plan = doclinks.link_documentation(self.config, check_only=True)
        self.assertEqual([item.link for item in plan], ["docs/larkin-docs"])

    def test_doc_command_registered(self) -> None:
        self.assertIn("doc", cli._COMMANDS)
        parser = cli.build_parser()
        args = parser.parse_args(["doc", "--check"])
        self.assertEqual(args.command, "doc")
        self.assertTrue(args.check)


class ZipRegistrationTests(unittest.TestCase):
    ZIP_BUILTINS = (
        "_zip_entries", "_zip_has", "_zip_read", "_zip_read_b64",
        "_zip_write", "_zip_write_b64", "_zip_add_file", "_zip_extract",
    )

    def test_builtin_tables(self) -> None:
        for name in self.ZIP_BUILTINS:
            self.assertIn(name, bytecode.BUILTIN_SHORT_NAMES)
            self.assertIn(name, bytecode.BUILTIN_ARITIES)
            self.assertIn(name, checker._BUILTIN_NAMES)
            self.assertIn(name, checker._BUILTIN_ARITY)
            self.assertIn(name, checker._BUILTIN_RETS)
            self.assertTrue(hasattr(vm_module.VM, "_builtin_" + name))

    def test_arity_matches_wrapper_calls(self) -> None:
        source = (_ROOT / "stdlib" / "std" / "zip.lk").read_text(encoding="utf-8")
        for name in self.ZIP_BUILTINS:
            self.assertIn(name + "(", source)
        self.assertIn("export fn entries", source)
        self.assertIn("export fn extract", source)
        self.assertEqual(bytecode.BUILTIN_ARITIES["_zip_extract"], (2, 2))
        self.assertEqual(bytecode.BUILTIN_ARITIES["_zip_write"], (3, 3))

    def test_lsp_lists_std_zip(self) -> None:
        self.assertIn("std::zip", lsp._DEFAULT_STDLIB_MODULES)
        self.assertIn("std::zip", lsp._STDLIB_HELP)

    def test_docs_cover_zip(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "docs" / lang / "stdlib.md").read_text(encoding="utf-8")
            self.assertIn("## 22.", text)
            self.assertIn("zip-slip", text)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

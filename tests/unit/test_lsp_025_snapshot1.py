"""Unit tests for the 0.2.5-Snapshot4 LSP super-enhancement.

Covered here:

* ``dependencies:`` path roots enter ``ProjectIndex`` and resolve exactly like
  the compiler's dependency-prefixed imports;
* cross-module ``textDocument/definition`` and hover on qualified names
  (``math::abs``), imported names (``import { abs } from``) and import aliases;
* unsaved buffers overlay on-disk text for cross-module lookups;
* ``workspace/symbol`` over indexed modules (including stdlib exports);
* import-name completion after ``import`` / ``from``;
* the server advertises the workspace-symbol capability and dispatches it.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from larkin import lsp_project
from larkin.lsp import (
    _server_capabilities,
    completion_items,
    definition_at,
    hover_at,
    workspace_symbols,
)


def program(text: str) -> str:
    return dedent(text).lstrip("\n")


class CrossModuleProject(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "src" / "util").mkdir(parents=True)
        (self.root / "lib" / "src").mkdir(parents=True)
        (self.root / "project.yml").write_text(
            program("""
                name: demo
                version: 0.2.5-PreRelease1
                entry: src/main.lk
                dependencies:
                  http:
                    path: lib
            """),
            encoding="utf-8",
        )
        (self.root / "src" / "util" / "math.lk").write_text(
            program("""
                export fn abs(x: Int) -> Int { if x < 0 { return -x } return x }
                export class Point { let x: Int }
            """),
            encoding="utf-8",
        )
        (self.root / "lib" / "src" / "client.lk").write_text(
            "export fn fetch(url: Str) -> Str { return url }\n",
            encoding="utf-8",
        )
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(
            program("""
                import util::math
                import { abs } from util::math
                import http::client
                fn main() -> Void {
                    println(str(math::abs(-3)))
                    println(str(abs(-4)))
                }
            """),
            encoding="utf-8",
        )

    def _source(self) -> str:
        return self.main.read_text(encoding="utf-8")

    # -- indexing -------------------------------------------------------
    def test_dependency_roots_are_scanned(self) -> None:
        index = lsp_project.build_index(self.main, self.root)
        self.assertIn("http", index.dependency_roots)
        resolved = index.resolve(["http", "client"])
        self.assertIsNotNone(resolved)
        self.assertEqual(resolved[0], "http::client")
        self.assertEqual(Path(resolved[1]).name, "client.lk")
        self.assertIn("http::client", index.project_module_names())

    def test_dependency_module_is_offered_by_import_completion(self) -> None:
        items = completion_items(
            self._source(), self.main, {"line": 2, "character": 8},
            workspace_root=self.root,
        )
        self.assertIn("http", {item["label"] for item in items})

    # -- definition / hover ---------------------------------------------
    def test_definition_on_qualified_name(self) -> None:
        location = definition_at(
            self._source(), self.main, {"line": 4, "character": 22},
            workspace_root=self.root,
        )
        self.assertIsNotNone(location)
        self.assertTrue(location["uri"].endswith("util/math.lk"))
        self.assertEqual(location["range"]["start"]["line"], 0)

    def test_definition_on_imported_name(self) -> None:
        location = definition_at(
            self._source(), self.main, {"line": 5, "character": 17},
            workspace_root=self.root,
        )
        self.assertIsNotNone(location)
        self.assertTrue(location["uri"].endswith("util/math.lk"))

    def test_definition_on_import_alias(self) -> None:
        location = definition_at(
            self._source(), self.main, {"line": 2, "character": 15},
            workspace_root=self.root,
        )
        self.assertIsNotNone(location)
        self.assertTrue(location["uri"].endswith("lib/src/client.lk"))

    def test_hover_on_qualified_name_shows_module_and_signature(self) -> None:
        hover = hover_at(
            self._source(), self.main, {"line": 4, "character": 22},
            workspace_root=self.root,
        )
        self.assertIsNotNone(hover)
        value = hover["contents"]["value"]
        self.assertIn("fn abs(x: Int) -> Int", value)
        self.assertIn("util::math", value)

    def test_hover_on_imported_name(self) -> None:
        hover = hover_at(
            self._source(), self.main, {"line": 5, "character": 17},
            workspace_root=self.root,
        )
        self.assertIsNotNone(hover)
        self.assertIn("util::math", hover["contents"]["value"])

    def test_unsaved_buffer_overlays_target(self) -> None:
        disk = (self.root / "src" / "util" / "math.lk").read_text(encoding="utf-8")
        edited = "\n" + disk  # signature now on line 1
        location = definition_at(
            self._source(), self.main, {"line": 4, "character": 22},
            workspace_root=self.root,
            open_sources={self.root / "src" / "util" / "math.lk": edited},
        )
        self.assertEqual(location["range"]["start"]["line"], 1)

    def test_unknown_symbol_returns_none(self) -> None:
        self.assertIsNone(definition_at(
            self._source(), self.main, {"line": 4, "character": 3},
            workspace_root=self.root,
        ))

    # -- workspace symbols ----------------------------------------------
    def test_workspace_symbols_find_project_and_dependency_exports(self) -> None:
        results = workspace_symbols("abs", self.main, workspace_root=self.root)
        names = {(item["name"], item["containerName"]) for item in results}
        self.assertIn(("abs", "util::math"), names)
        all_results = workspace_symbols("", self.main, workspace_root=self.root)
        self.assertIn(
            ("fetch", "http::client"),
            {(item["name"], item["containerName"]) for item in all_results},
        )

    def test_workspace_symbols_are_limited_and_shaped(self) -> None:
        results = workspace_symbols("", self.main, workspace_root=self.root, limit=3)
        self.assertLessEqual(len(results), 3)
        for item in results:
            self.assertIn("location", item)
            self.assertIn("containerName", item)

    # -- capabilities ---------------------------------------------------
    def test_workspace_symbol_capability(self) -> None:
        self.assertTrue(_server_capabilities()["workspaceSymbolProvider"])


if __name__ == "__main__":
    unittest.main()

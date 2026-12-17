"""Tests for directory-scanning LSP analysis (v0.2.4-Snapshot1).

Covers the project/standard-library module index, cross-file diagnostics
(including diagnostics for closed dependency files), light-mode behaviour and
module-qualified completion.
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from larkin import lsp_project
from larkin.lsp import (
    Server,
    analyze_document,
    analyze_documents,
    completion_items,
    path_to_uri,
)

PROJECT_YML = """name: demo
version: 0.1.0
lang: en
entry: src/main.lk
"""

MATH = """export fn abs(n: Int) -> Int { if n < 0 { -n } else { n } }

export fn twice(n: Int) -> Int { n * 2 }
"""

MAIN = """import util::math
from util::math import twice
import std::io

fn main() -> Void {
    let text = io::read_file("missing.txt")
    println(text)
    println(str(math::abs(-3)))
    println(str(twice(5)))
}
"""

FULL_ENV = {"TERMUX_VERSION": "", "PREFIX": "/usr", "LARKIN_LSP_LIGHT": ""}
TERMUX_ENV = {
    "TERMUX_VERSION": "0.118",
    "PREFIX": "/data/data/com.termux/files/usr",
    "LARKIN_LSP_LIGHT": "",
}


def _vas_engine_available() -> bool:
    try:
        from larkin import vas
    except Exception:
        return False
    return callable(getattr(vas, "assemble", None))


VAS_ENGINE = _vas_engine_available()
requires_vas = unittest.skipUnless(VAS_ENGINE, "larkin.vas assembler is not available")

BOOT_VAS = """start:
    SET_SP 65536
    PRIV_ON
    CALL_LK kernel_main
    HALT
"""

# `FROB` is an unknown mnemonic on line 2 (1-based) -> VASM102.
BROKEN_VAS = """NOP
FROB r0
HALT
"""

KERNEL_LK = """export fn kernel_main() -> Void {
    println("hello from the kernel")
}
"""


def _published(sent):
    return [m for m in sent if m.get("method") == "textDocument/publishDiagnostics"]


def _diagnostics_for(sent, uri):
    matches = [m for m in _published(sent) if m["params"]["uri"] == uri]
    return matches[-1]["params"]["diagnostics"] if matches else None


def _codes(diagnostics):
    return [item["code"] for item in diagnostics]


class ProjectIndexTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "project.yml").write_text(PROJECT_YML, encoding="utf-8")
        (self.root / "src" / "util").mkdir(parents=True)
        self.math = self.root / "src" / "util" / "math.lk"
        self.math.write_text(MATH, encoding="utf-8")
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(MAIN, encoding="utf-8")

    def test_scan_finds_project_modules_and_stdlib(self) -> None:
        index = lsp_project.build_index(self.main, self.root)
        self.assertIn("main", index.project_modules)
        self.assertIn("util::math", index.project_modules)
        self.assertIn("std::io", index.stdlib_modules)
        self.assertEqual(index.source_root, (self.root / "src").resolve())
        hit = index.resolve(["util", "math"], index.source_root)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "util::math")
        self.assertEqual(hit[1], self.math.resolve())
        std_hit = index.resolve(["std", "io"], index.source_root)
        self.assertIsNotNone(std_hit)
        self.assertEqual(std_hit[0], "std::io")
        self.assertTrue(std_hit[1].is_file())

    def test_directory_module_uses_directory_name(self) -> None:
        directory_module = self.root / "src" / "util" / "dir" / "mod.lk"
        directory_module.parent.mkdir(parents=True)
        directory_module.write_text(
            "export fn dirname() -> Str { \"directory module\" }\n", encoding="utf-8"
        )
        index = lsp_project.build_index(self.main, self.root)
        self.assertIn("util::dir", index.project_modules)
        self.assertNotIn("util::dir::mod", index.project_modules)
        hit = index.resolve(["util", "dir"], index.source_root)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[0], "util::dir")
        self.assertEqual(hit[1], directory_module.resolve())

    def test_workspace_without_project_yml_uses_src(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src" / "util").mkdir(parents=True)
            main = root / "src" / "main.lk"
            helper = root / "src" / "util" / "helper.lk"
            helper.write_text("export fn answer() -> Int { 42 }\n", encoding="utf-8")
            main.write_text(
                "import util::helper\n\nfn main() -> Void { println(str(helper::answer())) }\n",
                encoding="utf-8",
            )
            index = lsp_project.build_index(main, root)
            self.assertEqual(index.project_root, root.resolve())
            self.assertEqual(index.source_root, (root / "src").resolve())
            hit = index.resolve(["util", "helper"], index.source_root)
            self.assertIsNotNone(hit)
            self.assertEqual(hit[0], "util::helper")
            self.assertEqual(hit[1], helper.resolve())

    def test_stdlib_scan_discovers_bundled_files(self) -> None:
        names = lsp_project.stdlib_module_names()
        self.assertIn("std::io", names)
        self.assertIn("std::thread", names)
        self.assertIn("std::ast", names)
        self.assertGreaterEqual(len(names), 15)


class StdlibAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_std_import_resolves_without_project_or_workspace(self) -> None:
        main = self.root / "main.lk"
        source = (
            "import std::io\n"
            "fn main() -> Void {\n"
            "    let text = io::read_file(\"x\")\n"
            "    println(text)\n"
            "}\n"
        )
        main.write_text(source, encoding="utf-8")
        diagnostics = analyze_document(source, main)
        self.assertEqual(diagnostics, [])

    def test_from_import_resolves_std_function(self) -> None:
        main = self.root / "main.lk"
        source = (
            "from std::io import read_file\n"
            "fn main() -> Void {\n"
            "    println(read_file(\"x\"))\n"
            "}\n"
        )
        self.assertEqual(analyze_document(source, main), [])

    def test_unknown_std_module_reports_e0502(self) -> None:
        main = self.root / "main.lk"
        source = "import std::does_not_exist\nfn main() -> Void {}\n"
        diagnostics = analyze_document(source, main)
        self.assertIn("E0502", _codes(diagnostics))

    def test_unknown_std_member_reports_e0503(self) -> None:
        main = self.root / "main.lk"
        source = "import { nope } from std::io\nfn main() -> Void {}\n"
        diagnostics = analyze_document(source, main)
        self.assertIn("E0503", _codes(diagnostics))

    def test_std_completion_comes_from_scanned_stdlib(self) -> None:
        labels = {
            item["label"]
            for item in completion_items("std::", None, {"line": 0, "character": 5})
        }
        self.assertTrue({"io", "thread", "ast", "network"} <= labels)
        io_labels = {
            item["label"]
            for item in completion_items("std::io::", None, {"line": 0, "character": 9})
        }
        self.assertIn("read_file", io_labels)
        self.assertIn("File", io_labels)


class CrossFileAnalysisTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "project.yml").write_text(PROJECT_YML, encoding="utf-8")
        (self.root / "src" / "util").mkdir(parents=True)
        self.math = self.root / "src" / "util" / "math.lk"
        self.math.write_text(MATH, encoding="utf-8")
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(MAIN, encoding="utf-8")

    def test_valid_project_and_std_imports_have_no_diagnostics(self) -> None:
        self.assertEqual(analyze_document(MAIN, self.main), [])
        self.assertEqual(analyze_document(MAIN, self.main, project_analysis=False), [])
        self.assertEqual(analyze_document(MAIN, self.main, workspace_root=self.root), [])

    def test_subdirectory_file_resolves_project_modules(self) -> None:
        geo = self.root / "src" / "util" / "geo.lk"
        source = (
            "import util::math\n\n"
            "export fn distance(a: Int, b: Int) -> Int { math::abs(a - b) }\n"
        )
        geo.write_text(source, encoding="utf-8")
        self.assertEqual(analyze_document(source, geo), [])

    def test_cross_file_missing_export_propagates_to_importer(self) -> None:
        edited_math = MATH.replace("export fn twice(n: Int) -> Int { n * 2 }\n", "")
        overlays = {self.main.resolve(): MAIN, self.math.resolve(): edited_math}
        results = analyze_documents(overlays, self.main, workspace_root=self.root)
        self.assertIn(self.main.resolve(), results)
        self.assertIn("E0503", _codes(results[self.main.resolve()]))

    def test_cross_file_dependency_error_is_reported_for_other_file(self) -> None:
        edited_math = (
            'export fn abs(n: Int) -> Int { return "oops" }\n\n'
            "export fn twice(n: Int) -> Int { n * 2 }\n"
        )
        overlays = {self.main.resolve(): MAIN, self.math.resolve(): edited_math}
        results = analyze_documents(overlays, self.main, workspace_root=self.root)
        self.assertIn(self.math.resolve(), results)
        self.assertTrue(any(item["severity"] == 1 for item in results[self.math.resolve()]))

    def test_lightweight_mode_still_checks_open_documents_together(self) -> None:
        edited_math = MATH.replace("export fn twice(n: Int) -> Int { n * 2 }\n", "")
        overlays = {self.main.resolve(): MAIN, self.math.resolve(): edited_math}
        results = analyze_documents(
            overlays, self.main, workspace_root=self.root, project_analysis=False
        )
        self.assertIn(self.main.resolve(), results)
        self.assertIn("E0503", _codes(results[self.main.resolve()]))

    def test_unsaved_overlay_module_participates_in_imports(self) -> None:
        extra = self.root / "src" / "util" / "extra.lk"
        main_text = (
            "import util::extra\n"
            "fn main() -> Void { println(str(extra::helper())) }\n"
        )
        extra_text = "export fn helper() -> Int { 7 }\n"
        self.main.write_text(main_text, encoding="utf-8")
        valid = analyze_documents(
            {self.main.resolve(): main_text, extra.resolve(): extra_text},
            self.main,
            workspace_root=self.root,
        )
        self.assertEqual(valid, {})
        edited = 'export fn helper() -> Int { return "bad" }\n'
        broken = analyze_documents(
            {self.main.resolve(): main_text, extra.resolve(): edited},
            self.main,
            workspace_root=self.root,
        )
        self.assertIn(extra.resolve(), broken)
        self.assertTrue(any(item["severity"] == 1 for item in broken[extra.resolve()]))

    def test_import_cycle_reports_e0501_for_other_files(self) -> None:
        (self.root / "src" / "a.lk").write_text(
            "import b\n\nexport fn fa() -> Int { b::fb() }\n", encoding="utf-8"
        )
        (self.root / "src" / "b.lk").write_text(
            "import a\n\nexport fn fb() -> Int { a::fa() }\n", encoding="utf-8"
        )
        results = analyze_documents(
            {self.main.resolve(): MAIN}, self.main, workspace_root=self.root
        )
        codes = [code for diagnostics in results.values() for code in _codes(diagnostics)]
        self.assertIn("E0501", codes)

    def test_project_analysis_false_ignores_unrelated_files(self) -> None:
        broken = self.root / "src" / "broken.lk"
        broken.write_text('fn broken() -> Int { return "no" }\n', encoding="utf-8")
        overlays = {self.main.resolve(): MAIN}
        cross = analyze_documents(overlays, self.main, workspace_root=self.root)
        self.assertIn(broken.resolve(), cross)
        local = analyze_documents(
            overlays, self.main, workspace_root=self.root, project_analysis=False
        )
        self.assertNotIn(broken.resolve(), local)
        self.assertNotIn(self.main.resolve(), local)

    def test_project_qualified_completion_uses_scanned_module(self) -> None:
        source = "import util::math\nfn main() -> Void {\n    math::\n}\n"
        items = completion_items(
            source, self.main, {"line": 2, "character": 10}, workspace_root=self.root
        )
        labels = {item["label"] for item in items}
        self.assertIn("abs", labels)
        self.assertIn("twice", labels)


class ServerCrossFileTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "project.yml").write_text(PROJECT_YML, encoding="utf-8")
        (self.root / "src" / "util").mkdir(parents=True)
        self.math = self.root / "src" / "util" / "math.lk"
        self.math.write_text(MATH, encoding="utf-8")
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(MAIN, encoding="utf-8")
        self.main_uri = path_to_uri(self.main.resolve())
        self.math_uri = path_to_uri(self.math.resolve())

    def _server(self, env, initialization_options=None):
        sent = []
        params = {"rootUri": path_to_uri(self.root.resolve())}
        if initialization_options is not None:
            params["initializationOptions"] = initialization_options
        with patch.dict(os.environ, env):
            server = Server(send=sent.append, stderr=io.StringIO())
            server.handle({
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": params,
            })
        return server, sent

    @staticmethod
    def _open(server, uri, text, version=1):
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": uri, "languageId": "larkin", "version": version, "text": text,
            }},
        })

    def test_server_resolves_project_and_std_imports_in_light_mode(self) -> None:
        server, sent = self._server(TERMUX_ENV)
        self.assertTrue(server.overrides["project_analysis"])
        self._open(server, self.main_uri, MAIN)
        diagnostics = _diagnostics_for(sent, self.main_uri)
        self.assertEqual(diagnostics, [])

    def test_server_open_publishes_closed_dependency_errors(self) -> None:
        self.math.write_text(
            'export fn abs(n: Int) -> Int { return "oops" }\n\n'
            "export fn twice(n: Int) -> Int { n * 2 }\n",
            encoding="utf-8",
        )
        server, sent = self._server(FULL_ENV)
        self._open(server, self.main_uri, MAIN)
        math_diagnostics = _diagnostics_for(sent, self.math_uri)
        self.assertIsNotNone(math_diagnostics)
        self.assertTrue(any(item["severity"] == 1 for item in math_diagnostics))

    def test_editing_dependency_updates_open_importer(self) -> None:
        server, sent = self._server(FULL_ENV)
        self._open(server, self.main_uri, MAIN)
        self.assertEqual(_diagnostics_for(sent, self.main_uri), [])
        sent.clear()
        edited_math = MATH.replace("export fn twice(n: Int) -> Int { n * 2 }\n", "")
        self._open(server, self.math_uri, edited_math)
        main_diagnostics = _diagnostics_for(sent, self.main_uri)
        self.assertIsNotNone(main_diagnostics)
        self.assertIn("E0503", _codes(main_diagnostics))

    def test_light_mode_old_settings_still_cross_check_open_files(self) -> None:
        # Older LazyVim plugin copies sent project_analysis = false in light
        # mode.  Open files must still be checked together and resolve stdlib.
        server, sent = self._server(
            TERMUX_ENV, {"larkin": {"light": True, "project_analysis": False}}
        )
        self.assertFalse(server.overrides["project_analysis"])
        self._open(server, self.main_uri, MAIN)
        self.assertEqual(_diagnostics_for(sent, self.main_uri), [])
        sent.clear()
        edited_math = MATH.replace("export fn twice(n: Int) -> Int { n * 2 }\n", "")
        self._open(server, self.math_uri, edited_math)
        main_diagnostics = _diagnostics_for(sent, self.main_uri)
        self.assertIsNotNone(main_diagnostics)
        self.assertIn("E0503", _codes(main_diagnostics))

    def test_light_mode_save_triggers_cross_file_diagnostics(self) -> None:
        server, sent = self._server(TERMUX_ENV)
        self._open(server, self.main_uri, MAIN)
        self.assertEqual(_diagnostics_for(sent, self.main_uri), [])
        self._open(server, self.math_uri, MATH)
        sent.clear()
        edited_math = MATH.replace("export fn twice(n: Int) -> Int { n * 2 }\n", "")
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": self.math_uri, "version": 2},
                "contentChanges": [{"text": edited_math}],
            },
        })
        # Light mode is save-only: no diagnostics on change.
        self.assertEqual(_published(sent), [])
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didSave",
            "params": {"textDocument": {"uri": self.math_uri}, "text": edited_math},
        })
        main_diagnostics = _diagnostics_for(sent, self.main_uri)
        self.assertIsNotNone(main_diagnostics)
        self.assertIn("E0503", _codes(main_diagnostics))
        # The saved dependency itself is still published.
        self.assertIsNotNone(_diagnostics_for(sent, self.math_uri))


# --------------------------------------------------------------------------
# VirtualASM (.vas) project scanning (v0.2.4-PreRelease1)
# --------------------------------------------------------------------------


class VasProjectTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "project.yml").write_text(PROJECT_YML, encoding="utf-8")
        (self.root / "src").mkdir(parents=True)
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(
            'fn main() -> Void {\n    println("ok")\n}\n', encoding="utf-8"
        )
        self.kernel = self.root / "src" / "kernel.lk"
        self.kernel.write_text(KERNEL_LK, encoding="utf-8")
        # `boot.vas` sits at the project root, `broken.vas` under `src/`.
        self.boot = self.root / "boot.vas"
        self.boot.write_text(BOOT_VAS, encoding="utf-8")
        self.broken = self.root / "src" / "broken.vas"
        self.broken.write_text(BROKEN_VAS, encoding="utf-8")

    def _keys(self) -> tuple[Path, Path, Path]:
        return (
            lsp_project.normalize_path(self.main),
            lsp_project.normalize_path(self.boot),
            lsp_project.normalize_path(self.broken),
        )

    def test_index_scans_project_vas_files(self) -> None:
        index = lsp_project.build_index(self.main, self.root)
        self.assertIn(self.boot.resolve(), index.vas_files)
        self.assertIn(self.broken.resolve(), index.vas_files)
        # `.vas` files are not Larkin modules.
        self.assertNotIn("boot", index.project_modules)
        self.assertNotIn("broken", index.project_modules)
        self.assertIn("kernel", index.project_modules)

    @requires_vas
    def test_analyze_vas_files_reports_assembly_errors(self) -> None:
        index = lsp_project.build_index(self.main, self.root)
        result = lsp_project.analyze_vas_files(index)
        boot_key = lsp_project.normalize_path(self.boot)
        broken_key = lsp_project.normalize_path(self.broken)
        self.assertIn(boot_key, result)
        self.assertEqual(result[boot_key], [])
        self.assertIn(broken_key, result)
        issues = result[broken_key]
        self.assertTrue(issues)
        self.assertEqual(issues[0].code, "VASM102")
        self.assertEqual(issues[0].line, 2)
        self.assertTrue(issues[0].message.startswith("line 2: "))
        self.assertEqual(issues[0].severity, 1)

    @requires_vas
    def test_analyze_vas_files_can_skip_project_files(self) -> None:
        index = lsp_project.build_index(self.main, self.root)
        boot_key = lsp_project.normalize_path(self.boot)
        result = lsp_project.analyze_vas_files(
            index, {boot_key: "FROB\n"}, include_project=False
        )
        self.assertIn(boot_key, result)
        self.assertEqual(result[boot_key][0].code, "VASM102")
        self.assertNotIn(lsp_project.normalize_path(self.broken), result)

    @requires_vas
    def test_analyze_documents_includes_project_vas(self) -> None:
        main_key, boot_key, broken_key = self._keys()
        main_text = self.main.read_text(encoding="utf-8")
        diagnostics = analyze_documents({main_key: main_text}, self.main)
        self.assertEqual(diagnostics.get(main_key, []), [])
        self.assertNotIn(boot_key, diagnostics)
        self.assertIn(broken_key, diagnostics)
        first = diagnostics[broken_key][0]
        self.assertEqual(first["source"], "larkin-vas")
        self.assertEqual(first["severity"], 1)
        self.assertEqual(first["code"], "VASM102")
        self.assertTrue(first["message"].startswith("line 2: "))
        self.assertEqual(first["range"]["start"]["line"], 1)
        self.assertEqual(first["range"]["end"]["line"], 1)

    @requires_vas
    def test_project_analysis_false_keeps_open_vas_only(self) -> None:
        main_key, boot_key, broken_key = self._keys()
        main_text = self.main.read_text(encoding="utf-8")
        diagnostics = analyze_documents(
            {main_key: main_text, boot_key: "FROB\n"},
            self.main,
            project_analysis=False,
        )
        self.assertNotIn(broken_key, diagnostics)
        self.assertIn(boot_key, diagnostics)
        self.assertEqual(diagnostics[boot_key][0]["code"], "VASM102")
        self.assertEqual(diagnostics[boot_key][0]["range"]["start"]["line"], 0)

    @requires_vas
    def test_open_vas_is_analyzed_without_project_analysis(self) -> None:
        _main_key, boot_key, broken_key = self._keys()
        diagnostics = analyze_documents(
            {boot_key: "FROB\n"}, self.boot, project_analysis=False
        )
        self.assertIn(boot_key, diagnostics)
        self.assertEqual(diagnostics[boot_key][0]["source"], "larkin-vas")
        self.assertNotIn(broken_key, diagnostics)

    def test_vas_diagnostics_tolerate_missing_engine(self) -> None:
        with patch.object(lsp_project, "_vas_module", return_value=None):
            index = lsp_project.build_index(self.main, self.root)
            self.assertEqual(lsp_project.analyze_vas_files(index), {})
            self.assertEqual(lsp_project.analyze_vas_source("FROB\n"), [])


class VasProjectServerTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "project.yml").write_text(PROJECT_YML, encoding="utf-8")
        (self.root / "src").mkdir(parents=True)
        self.main = self.root / "src" / "main.lk"
        self.main.write_text(
            'fn main() -> Void {\n    println("ok")\n}\n', encoding="utf-8"
        )
        self.kernel = self.root / "src" / "kernel.lk"
        self.kernel.write_text(KERNEL_LK, encoding="utf-8")
        self.boot = self.root / "boot.vas"
        self.boot.write_text(BOOT_VAS, encoding="utf-8")
        self.broken = self.root / "src" / "broken.vas"
        self.broken.write_text(BROKEN_VAS, encoding="utf-8")
        self.main_uri = path_to_uri(self.main.resolve())
        self.boot_uri = path_to_uri(self.boot.resolve())
        self.broken_uri = path_to_uri(self.broken.resolve())

    def _server(self, env, initialization_options=None):
        sent = []
        params = {"rootUri": path_to_uri(self.root.resolve())}
        if initialization_options is not None:
            params["initializationOptions"] = initialization_options
        with patch.dict(os.environ, env):
            server = Server(send=sent.append, stderr=io.StringIO())
            server.handle({
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": params,
            })
        return server, sent

    @staticmethod
    def _open(server, uri, text, language_id="larkin", version=1):
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": uri, "languageId": language_id, "version": version, "text": text,
            }},
        })

    @requires_vas
    def test_opening_lk_publishes_closed_project_vas_errors(self) -> None:
        server, sent = self._server(FULL_ENV)
        self._open(server, self.main_uri, self.main.read_text(encoding="utf-8"))
        broken_diagnostics = _diagnostics_for(sent, self.broken_uri)
        self.assertIsNotNone(broken_diagnostics)
        self.assertIn("VASM102", _codes(broken_diagnostics))
        self.assertEqual(broken_diagnostics[0]["source"], "larkin-vas")
        self.assertEqual(broken_diagnostics[0]["range"]["start"]["line"], 1)
        # The valid `boot.vas` is not published for a closed file.
        self.assertIsNone(_diagnostics_for(sent, self.boot_uri))

    @requires_vas
    def test_open_vas_overlay_errors_and_fix(self) -> None:
        server, sent = self._server(FULL_ENV)
        self._open(server, self.boot_uri, "FROB\n", language_id="vas")
        diagnostics = _diagnostics_for(sent, self.boot_uri)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["source"], "larkin-vas")
        self.assertEqual(diagnostics[0]["code"], "VASM102")
        self.assertEqual(diagnostics[0]["range"]["start"]["line"], 0)
        sent.clear()
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": self.boot_uri, "version": 2},
                "contentChanges": [{"text": BOOT_VAS}],
            },
        })
        self.assertEqual(_diagnostics_for(sent, self.boot_uri), [])

    @requires_vas
    def test_light_mode_default_still_scans_project_vas(self) -> None:
        server, sent = self._server(TERMUX_ENV)
        self._open(server, self.main_uri, self.main.read_text(encoding="utf-8"))
        broken_diagnostics = _diagnostics_for(sent, self.broken_uri)
        self.assertIsNotNone(broken_diagnostics)
        self.assertIn("VASM102", _codes(broken_diagnostics))

    @requires_vas
    def test_project_analysis_false_still_checks_open_vas(self) -> None:
        server, sent = self._server(
            TERMUX_ENV, {"larkin": {"light": True, "project_analysis": False}}
        )
        self.assertFalse(server.overrides["project_analysis"])
        self._open(server, self.main_uri, self.main.read_text(encoding="utf-8"))
        self.assertIsNone(_diagnostics_for(sent, self.broken_uri))
        # Open `.vas` buffers are assembled even without project analysis.
        self._open(server, self.boot_uri, "FROB\n", language_id="vas")
        diagnostics = _diagnostics_for(sent, self.boot_uri)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["source"], "larkin-vas")
        self.assertEqual(diagnostics[0]["code"], "VASM102")

    def test_vas_completion_offers_project_exports_via_server(self) -> None:
        server, _sent = self._server(FULL_ENV)
        self._open(server, self.boot_uri, BOOT_VAS, language_id="vas")
        response = server.handle({
            "jsonrpc": "2.0", "id": 3, "method": "textDocument/completion",
            "params": {
                "textDocument": {"uri": self.boot_uri},
                "position": {"line": 3, "character": 12},
            },
        })
        items = response["result"]
        labels = {item["label"] for item in items}
        self.assertIn("MOVI", labels)
        self.assertIn("r0", labels)
        self.assertIn("start", labels)
        self.assertIn("kernel_main", labels)
        export = next(item for item in items if item["label"] == "kernel_main")
        self.assertEqual(export["kind"], 3)
        self.assertIn("CALL_LK", export["detail"])
        self.assertIn("CALL_LK kernel_main", export["documentation"]["value"])
        # Larkin keywords are not offered in `.vas` completion.
        self.assertNotIn("fn", labels)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

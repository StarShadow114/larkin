"""Unit tests for the 0.2.5-Snapshot4 Larkin config DSL and editor wrap-up.

Covered here:

* `.lkc` / `.lkconfig` / `.config.lks` parsing into a project.yml-shaped dict;
* `find_project` / `locate_config` / `load_project` accepting a DSL config;
* `larkin config` CLI output (unit level via ``cli.main``);
* LSP config diagnostics/completion/hover/document symbols;
* snippet completion for the three 0.2.4 formal-release batches and hover help
  for `&mut` / `::<T>`;
* editor assets (filetype detection, Vim syntax, ftplugin, omnifunc, LazyVim
  plugin spec and Tree-sitter queries).
"""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from larkin import cli, config_dsl, lsp, project
from larkin.diag import DiagnosticBag

_ROOT = Path(__file__).resolve().parents[2]
_EDITOR = _ROOT / "editors" / "lazyvim"

CONFIG = '''
// Larkin config DSL
# comment
config {
    name = "dsl-demo"
    version = "0.2.5-PreRelease2"
    entry = "src/main.lk"
    lang = "en"
    authors = ["me", "you"]

    compiler {
        optimization = 3
        debug_info = true
    }

    task hello = "./bin/larkin run ."
    task check {
        command = "./bin/larkin check ."
        description = "Check everything"
    }
}
'''


class DslParserTests(unittest.TestCase):
    def test_parse_full_config(self) -> None:
        data, issues = config_dsl.parse_lkc(CONFIG)
        self.assertEqual(issues, [])
        self.assertEqual(data["name"], "dsl-demo")
        self.assertEqual(data["authors"], ["me", "you"])
        self.assertEqual(data["compiler"], {"optimization": 3, "debug_info": True})
        self.assertEqual(data["task"]["hello"], {"command": "./bin/larkin run ."})
        self.assertEqual(data["task"]["check"]["description"], "Check everything")

    def test_parse_supports_colon_and_block_tasks(self) -> None:
        data, issues = config_dsl.parse_lkc(
            'name: "x"\ntask { hello: "run"; bye = "exit" }\n'
        )
        self.assertEqual(issues, [])
        self.assertEqual(data["name"], "x")
        self.assertEqual(set(data["task"]), {"hello", "bye"})

    def test_literals_and_comments(self) -> None:
        data, issues = config_dsl.parse_lkc(
            '/* block */ name = "a\\nb"\ncompiler { debug_info = false }\n'
            'lang = nil\nincremental { lock_timeout_ms = 0x10 }\n'
        )
        self.assertEqual(issues, [])
        self.assertEqual(data["name"], "a\nb")
        self.assertIs(data["compiler"]["debug_info"], False)
        self.assertIsNone(data["lang"])
        self.assertEqual(data["incremental"]["lock_timeout_ms"], 16)

    def test_syntax_errors_have_position(self) -> None:
        _data, issues = config_dsl.parse_lkc('name = "x"\ncompiler { optimization = }')
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].line, 2)
        self.assertIn("literal", issues[0].message)
        _data, issues = config_dsl.parse_lkc('name "x"')
        self.assertIn("expected", issues[0].message)

    def test_lkc_to_yaml_roundtrips(self) -> None:
        from larkin.yamlparse import parse_yaml

        data, _issues = config_dsl.parse_lkc(CONFIG)
        self.assertEqual(parse_yaml(config_dsl.lkc_to_yaml(data)), data)

    def test_path_recognition(self) -> None:
        for name in ("a.lkc", "a.lkconfig", ".config.lks", "dir/a.lkc"):
            self.assertTrue(config_dsl.is_lkc_path(name), name)
        self.assertFalse(config_dsl.is_lkc_path("project.yml"))
        self.assertFalse(config_dsl.is_lkc_path("src/main.lk"))


class ProjectIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "main.lk").write_text(
            "fn main() -> Void { println(1) }\n", encoding="utf-8"
        )
        self.config = self.root / "demo.lkc"

    def _write(self, name: str, text: str = CONFIG) -> Path:
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_find_project_accepts_lkc(self) -> None:
        self._write("demo.lkc")
        self.assertEqual(project.find_project(self.root), self.root.resolve())
        self.assertEqual(project.locate_config(self.root), (self.root / "demo.lkc"))

    def test_yaml_wins_over_dsl(self) -> None:
        (self.root / "project.yml").write_text(
            'name: yaml-demo\nentry: src/main.lk\n', encoding="utf-8"
        )
        self._write("demo.lkc")
        config = project.load_project(self.root, DiagnosticBag())
        self.assertEqual(config.name, "yaml-demo")
        self.assertEqual(config.config_path, self.root / "project.yml")

    def test_config_script_name(self) -> None:
        self._write(".config.lks")
        config = project.load_project(self.root, DiagnosticBag())
        self.assertEqual(config.name, "dsl-demo")
        self.assertEqual(config.config_path, self.root / ".config.lks")
        self.assertEqual(config.compiler.optimization, 3)
        self.assertEqual(config.tasks["hello"].command, "./bin/larkin run .")

    def test_dsl_syntax_error_reports_e0603(self) -> None:
        self._write("demo.lkc", 'name = "x"\ncompiler { optimization = }\n')
        bag = DiagnosticBag()
        config = project.load_project(self.root, bag)
        self.assertEqual([item.code for item in bag.diagnostics], ["E0603"])
        self.assertEqual(config.config_path, self.root / "demo.lkc")
        self.assertEqual(config.raw, {})

    def test_cli_config_check_and_emit(self) -> None:
        self._write("demo.lkc")
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["config", "--check", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn("config ok: dsl-demo (demo.lkc)", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            code = cli.main(["config", "--json", str(self.root)])
        self.assertEqual(code, 0)
        self.assertIn('"name": "dsl-demo"', out.getvalue())
        emit = self.root / "out.yml"
        with redirect_stdout(io.StringIO()):
            code = cli.main(["config", str(self.root), "--emit", str(emit)])
        self.assertEqual(code, 0)
        self.assertIn("name: dsl-demo", emit.read_text(encoding="utf-8"))


class LspConfigTests(unittest.TestCase):
    def test_diagnostics_on_broken_config(self) -> None:
        issues = lsp.config_diagnostics('name = "x"\ncompiler { optimization = }')
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["source"], "larkin-config")
        self.assertEqual(issues[0]["code"], "LKC1")
        self.assertEqual(issues[0]["range"]["start"]["line"], 1)
        self.assertEqual(lsp.config_diagnostics(CONFIG), [])

    def test_completion_offers_top_level_and_section_keys(self) -> None:
        top = lsp.config_completion_items("comp", {"line": 0, "character": 4})
        self.assertIn("compiler", {item["label"] for item in top})
        text = "compiler {\n    opt\n}\n"
        inner = lsp.config_completion_items(text, {"line": 1, "character": 7})
        self.assertIn("optimization", {item["label"] for item in inner})

    def test_completion_offers_task_template_with_snippet_support(self) -> None:
        items = lsp.config_completion_items("", {"line": 0, "character": 0}, snippets=True)
        template = [item for item in items if item.get("insertTextFormat") == 2]
        self.assertEqual(len(template), 1)
        self.assertIn("task", template[0]["filterText"])

    def test_hover_help(self) -> None:
        hover = lsp.config_hover_at("lang = ", {"line": 0, "character": 2})
        self.assertIsNotNone(hover)
        self.assertIn("config", hover["contents"]["value"])

    def test_document_symbols(self) -> None:
        symbols = lsp.config_document_symbols(CONFIG)
        names = {item["name"] for item in symbols}
        self.assertIn("compiler", names)
        self.assertIn("task", names)
        tasks = next(item for item in symbols if item["name"] == "task")
        self.assertIn("hello", {child["name"] for child in tasks["children"]})

    def test_config_document_detection(self) -> None:
        self.assertTrue(lsp._is_config_path(Path("a.lkc")))
        self.assertTrue(lsp._is_config_uri("file:///tmp/.config.lks"))
        self.assertFalse(lsp._is_config_path(Path("src/main.lk")))


class EditorWrapUpTests(unittest.TestCase):
    def test_v024_snippets_cover_three_batches(self) -> None:
        items = lsp.completion_items("", None, {"line": 0, "character": 0}, snippets=True)
        templates = {item["label"] for item in items if item.get("insertTextFormat") == 2}
        self.assertIn("fn(...) { ... }", templates)
        self.assertIn("fn(Int) -> Int", templates)
        self.assertIn("&mut x", templates)
        self.assertIn("move x", templates)
        self.assertEqual(
            {i for i in lsp.completion_items("", None, {"line": 0, "character": 0})
             if i.get("insertTextFormat") == 2}, set(),
        )

    def test_v024_multi_token_hover(self) -> None:
        source = "fn main() -> Void {\n    mut x = 1\n    let p = &mut x\n    let f = id::<Int>\n}\n"
        borrow = lsp.hover_at(source, None, {"line": 2, "character": 14})
        self.assertIn("mutable borrow", borrow["contents"]["value"])
        turbofish = lsp.hover_at(source, None, {"line": 3, "character": 16})
        self.assertIn("turbofish", turbofish["contents"]["value"])
        type_hover = lsp.hover_at(source, None, {"line": 3, "character": 18})
        self.assertIn("**type**", type_hover["contents"]["value"])

    def test_editor_assets(self) -> None:
        ftdetect = (_EDITOR / "ftdetect" / "larkinconfig.vim").read_text(encoding="utf-8")
        self.assertIn("*.lkc,*.lkconfig", ftdetect)
        self.assertIn(".config.lks", ftdetect)
        syntax = (_EDITOR / "syntax" / "larkinconfig.vim").read_text(encoding="utf-8")
        for group in ("lkcKeyword", "lkcSection", "lkcTask", "lkcString", "lkcNumber"):
            self.assertRegex(syntax, rf"hi def link {group}\s+\S+")
        plugin = (_EDITOR / "lua" / "plugins" / "larkin.lua").read_text(encoding="utf-8")
        self.assertIn('lkc = "larkinconfig"', plugin)
        self.assertIn('"larkinconfig"', plugin)
        omni = (_EDITOR / "autoload" / "larkin" / "config_omni.vim").read_text(encoding="utf-8")
        self.assertIn("larkinconfig#omni#complete", omni)
        queries = (_EDITOR / "queries" / "larkin" / "highlights.scm").read_text(encoding="utf-8")
        self.assertIn("(function_type", queries)
        self.assertIn("(capture_list", queries)


if __name__ == "__main__":
    unittest.main()

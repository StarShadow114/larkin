"""End-to-end tests for the 0.2.5-PreRelease1 Larkin config DSL.

A real ``larkin`` CLI drives a project configured with ``.lkc`` and
``.config.lks`` (check/run/task/config), and a real ``larkin lsp`` subprocess
handles a config DSL file over stdio (diagnostics, completion, hover, outline).
"""

from __future__ import annotations

import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from larkin.lsp import encode_message, path_to_uri, read_message
from tests.integration import util

MAIN = "fn main() -> Void { println(\"dsl ok\") }\n"

LKC = '''
// Larkin config DSL
config {
    name = "dsl-demo"
    version = "0.2.5-PreRelease1"
    entry = "src/main.lk"
    lang = "en"
    compiler {
        optimization = 3
    }
    task greet = "echo hello"
}
'''


class ConfigDslCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "main.lk").write_text(MAIN, encoding="utf-8")

    def test_lkc_project_check_run_task_and_config(self) -> None:
        (self.root / "demo.lkc").write_text(LKC, encoding="utf-8")
        check = util.run_cli("check", ".", cwd=self.root)
        self.assertEqual(check.returncode, 0, check.stderr)
        run = util.run_cli("run", ".", cwd=self.root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "dsl ok\n")
        tasks = util.run_cli("task", "--list", cwd=self.root)
        self.assertIn("greet", tasks.stdout)
        config = util.run_cli("config", "--json", ".", cwd=self.root)
        self.assertEqual(config.returncode, 0, config.stderr)
        data = json.loads(config.stdout)
        self.assertEqual(data["name"], "dsl-demo")
        self.assertEqual(data["compiler"]["optimization"], 3)

    def test_config_lks_script_name(self) -> None:
        (self.root / ".config.lks").write_text(LKC, encoding="utf-8")
        run = util.run_cli("run", ".", cwd=self.root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "dsl ok\n")
        emit = self.root / "converted.yml"
        result = util.run_cli("config", ".", "--emit", str(emit), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("name: dsl-demo", emit.read_text(encoding="utf-8"))

    def test_broken_dsl_reports_e0603(self) -> None:
        (self.root / "demo.lkc").write_text(
            'name = "x"\ncompiler { optimization = }\n', encoding="utf-8"
        )
        result = util.run_cli("config", "--check", ".", cwd=self.root)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E0603", result.stdout + result.stderr)


class LspConfigIntegrationTests(unittest.TestCase):
    def test_lsp_process_handles_config_dsl(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src" / "main.lk").write_text(MAIN, encoding="utf-8")
            config_path = root / "demo.lkc"
            config_path.write_text(LKC, encoding="utf-8")
            uri = path_to_uri(config_path)
            text_document = {"uri": uri}
            messages = [
                {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {
                        "rootUri": path_to_uri(root),
                        "capabilities": {"textDocument": {"completion": {
                            "completionItem": {"snippetSupport": True}}}},
                    },
                },
                {"jsonrpc": "2.0", "method": "initialized", "params": {}},
                {
                    "jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {
                        "uri": uri, "languageId": "larkinconfig",
                        "version": 1, "text": LKC,
                    }},
                },
                {
                    "jsonrpc": "2.0", "id": 2, "method": "textDocument/completion",
                    "params": {"textDocument": text_document,
                               "position": {"line": 0, "character": 0}},
                },
                {
                    "jsonrpc": "2.0", "id": 3, "method": "textDocument/hover",
                    "params": {"textDocument": text_document,
                               "position": {"line": 4, "character": 6}},
                },
                {
                    "jsonrpc": "2.0", "id": 4, "method": "textDocument/documentSymbol",
                    "params": {"textDocument": text_document},
                },
                {"jsonrpc": "2.0", "id": 5, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit", "params": {}},
            ]
            payload = b"".join(encode_message(message) for message in messages)
            result = subprocess.run(
                [str(util.LARKIN), "lsp"], cwd=str(root), input=payload,
                capture_output=True, timeout=90, env=util.cli_environment(),
            )
            self.assertEqual(result.returncode, 0,
                             result.stderr.decode(errors="replace"))
            self.assertNotIn(b"Traceback", result.stderr)
            responses: dict[int, object] = {}
            diagnostics: list[dict] = []
            stream = io.BytesIO(result.stdout)
            while True:
                message = read_message(stream)
                if message is None:
                    break
                if "id" in message and "result" in message:
                    responses[message["id"]] = message["result"]
                if message.get("method") == "textDocument/publishDiagnostics":
                    params = message["params"]
                    if params["uri"] == uri:
                        diagnostics.extend(params["diagnostics"])
            # The DSL text is never fed to the Larkin parser.
            self.assertEqual(diagnostics, [])
            labels = [item["label"] for item in responses[2]]
            self.assertIn("compiler", labels)
            self.assertTrue(any(item.get("insertTextFormat") == 2 for item in responses[2]))
            self.assertIn("config", responses[3]["contents"]["value"])
            self.assertIn("compiler", {item["name"] for item in responses[4]})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

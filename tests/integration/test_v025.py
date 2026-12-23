"""End-to-end tests for v0.2.5-PreRelease1: cross-module LSP navigation.

A real ``larkin lsp`` subprocess is driven over stdio against a temporary
project; the test checks ``definition``, ``hover``, ``workspace/symbol`` and
import completion responses on the wire.
"""

from __future__ import annotations

import io
import subprocess
import tempfile
import unittest
from pathlib import Path

from larkin.lsp import encode_message, path_to_uri, read_message
from tests.integration import util

MATH = """export fn abs(n: Int) -> Int { if n < 0 { -n } else { n } }
"""

MAIN = """import util::math
import { abs } from util::math
fn main() -> Void {
    println(str(math::abs(-3)))
    println(str(abs(-4)))
}
"""


class LspNavigationIntegrationTests(unittest.TestCase):
    def test_lsp_process_navigates_across_modules(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            util.write_project(
                root, MAIN, name="lsp_nav",
                files={"src/util/math.lk": MATH},
            )
            main_path = root / "src" / "main.lk"
            main_uri = path_to_uri(main_path)
            text_document = {"uri": main_uri}
            messages = [
                {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"rootUri": path_to_uri(root), "capabilities": {}},
                },
                {"jsonrpc": "2.0", "method": "initialized", "params": {}},
                {
                    "jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {
                        "uri": main_uri, "languageId": "larkin",
                        "version": 1, "text": MAIN,
                    }},
                },
                {
                    "jsonrpc": "2.0", "id": 2, "method": "textDocument/definition",
                    "params": {"textDocument": text_document,
                               "position": {"line": 3, "character": 22}},
                },
                {
                    "jsonrpc": "2.0", "id": 3, "method": "textDocument/hover",
                    "params": {"textDocument": text_document,
                               "position": {"line": 3, "character": 22}},
                },
                {
                    "jsonrpc": "2.0", "id": 4, "method": "textDocument/definition",
                    "params": {"textDocument": text_document,
                               "position": {"line": 4, "character": 17}},
                },
                {
                    "jsonrpc": "2.0", "id": 5, "method": "workspace/symbol",
                    "params": {"query": "abs"},
                },
                {
                    "jsonrpc": "2.0", "id": 6, "method": "textDocument/completion",
                    "params": {"textDocument": text_document,
                               "position": {"line": 0, "character": 8}},
                },
                {"jsonrpc": "2.0", "id": 7, "method": "shutdown", "params": {}},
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
            stream = io.BytesIO(result.stdout)
            while True:
                message = read_message(stream)
                if message is None:
                    break
                if "id" in message and "result" in message:
                    responses[message["id"]] = message["result"]

            math_uri = path_to_uri(root / "src" / "util" / "math.lk")
            self.assertEqual(responses[2]["uri"], math_uri)
            self.assertIn("util::math", responses[3]["contents"]["value"])
            self.assertEqual(responses[4]["uri"], math_uri)
            symbols = responses[5]
            self.assertIn("abs", [item["name"] for item in symbols])
            labels = [item["label"] for item in responses[6]]
            self.assertIn("util", labels)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

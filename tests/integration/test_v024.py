"""End-to-end tests for v0.2.4-Snapshot1: LSP project scanning and cross-file diagnostics.

The language server is driven as a real subprocess over stdio, in Termux light
mode, against a throw-away project with an internal module and a stdlib import.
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

EDITED_MATH = """export fn abs(n: Int) -> Int { if n < 0 { -n } else { n } }
"""


class LspProjectIntegrationTests(unittest.TestCase):
    def test_lsp_process_resolves_stdlib_and_publishes_cross_file(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            util.write_project(
                root,
                MAIN,
                name="lsp_project",
                files={"src/util/math.lk": MATH},
            )
            main_path = root / "src" / "main.lk"
            math_path = root / "src" / "util" / "math.lk"
            main_uri = path_to_uri(main_path)
            math_uri = path_to_uri(math_path)
            messages = [
                {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {
                        "rootUri": path_to_uri(root),
                        "capabilities": {},
                        "initializationOptions": {"larkin": {"light": True}},
                    },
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
                    "jsonrpc": "2.0", "method": "textDocument/didOpen",
                    "params": {"textDocument": {
                        "uri": math_uri, "languageId": "larkin",
                        "version": 1, "text": EDITED_MATH,
                    }},
                },
                {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": {}},
                {"jsonrpc": "2.0", "method": "exit", "params": {}},
            ]
            payload = b"".join(encode_message(message) for message in messages)
            env = util.cli_environment({
                "TERMUX_VERSION": "0.118",
                "PREFIX": "/data/data/com.termux/files/usr",
            })
            result = subprocess.run(
                [str(util.LARKIN), "lsp"],
                cwd=str(root),
                input=payload,
                capture_output=True,
                timeout=90,
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertNotIn(b"Traceback", result.stderr)
            stream = io.BytesIO(result.stdout)
            published: dict[str, list[list[dict]]] = {}
            while True:
                message = read_message(stream)
                if message is None:
                    break
                if message.get("method") == "textDocument/publishDiagnostics":
                    params = message["params"]
                    published.setdefault(params["uri"], []).append(params["diagnostics"])
            self.assertIn(main_uri, published)
            main_versions = published[main_uri]
            # Opening the valid importer first: no unresolved imports (project
            # modules and std::io are both discovered by directory scanning).
            first_codes = [item["code"] for item in main_versions[0]]
            self.assertNotIn("E0502", first_codes)
            self.assertNotIn("E0503", first_codes)
            # Opening the dependency with the export removed updates the
            # importer's diagnostics across files.
            last_codes = [item["code"] for item in main_versions[-1]]
            self.assertIn("E0503", last_codes)
            self.assertIn(math_uri, published)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

"""End-to-end tests for the 0.2.5-Snapshot4 VSCode extension.

Checks the shipped JavaScript with `node --check` and starts the real
`larkin lsp` through the bundled client (scripts/smoke.js), once with
`python3 -m larkin.lsp` and once through the repository launcher.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import unittest
from pathlib import Path

from tests.integration import util

_VSCODE = util.REPO_ROOT / "editors" / "vscode"


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class VscodeExtensionTests(unittest.TestCase):
    def test_javascript_syntax(self) -> None:
        for relative in ("src/extension.js", "src/lsp-client.js", "scripts/smoke.js"):
            result = subprocess.run(["node", "--check", str(_VSCODE / relative)],
                                    capture_output=True, text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)

    def _smoke(self, extra_env: dict[str, str]) -> str:
        env = dict(os.environ)
        env["PYTHONPATH"] = str(util.REPO_ROOT) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env.update(extra_env)
        result = subprocess.run(["node", str(_VSCODE / "scripts" / "smoke.js")],
                                cwd=str(_VSCODE), capture_output=True, text=True,
                                env=env, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("vscode lsp smoke passed", result.stdout)
        return result.stdout

    def test_smoke_with_python_module_server(self) -> None:
        output = self._smoke({})
        self.assertIn("completions", output)

    def test_smoke_with_repository_launcher(self) -> None:
        output = self._smoke({
            "LARKIN_LSP_COMMAND": str(util.REPO_ROOT / "bin" / "larkin"),
            "LARKIN_LSP_ARGS": "lsp",
        })
        self.assertIn("symbols", output)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

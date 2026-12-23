"""Unit tests for 0.2.5-Snapshot4.

Static checks for the VSCode extension: manifest, TextMate grammars, the
zero-dependency LSP client, provider registration and bilingual docs. The
client's frame codec is exercised through plain `node` (no npm packages).
"""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from larkin import __version__, project

_ROOT = Path(__file__).resolve().parents[2]
_VSCODE = _ROOT / "editors" / "vscode"


def _json(path: str) -> dict:
    return json.loads((_VSCODE / path).read_text(encoding="utf-8"))


def _text(path: str) -> str:
    return (_VSCODE / path).read_text(encoding="utf-8")


class VersionTests(unittest.TestCase):
    def test_snapshot4(self) -> None:
        self.assertEqual(__version__, "0.2.5-PreRelease1")
        self.assertEqual(project.DEFAULT_VERSION, "0.2.5-PreRelease1")
        self.assertIn('version = "0.2.5rc1"',
                      (_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        for lang in ("en", "zh"):
            spec = (_ROOT / "docs" / lang / "specification.md").read_text(encoding="utf-8")
            self.assertIn("LK-SPEC-0.2.5-PR1", spec)


class ManifestTests(unittest.TestCase):
    def test_identity_and_dependencies(self) -> None:
        manifest = _json("package.json")
        self.assertEqual(manifest["name"], "larkin")
        self.assertEqual(manifest["publisher"], "starshadow114")
        self.assertEqual(manifest["main"], "./src/extension.js")
        self.assertEqual(manifest["dependencies"], {})
        self.assertEqual(manifest["devDependencies"], {})

    def test_languages_and_grammars(self) -> None:
        manifest = _json("package.json")
        languages = {entry["id"]: entry for entry in manifest["contributes"]["languages"]}
        self.assertEqual(set(languages), {"larkin", "vas", "larkinconfig"})
        self.assertIn(".lk", languages["larkin"]["extensions"])
        self.assertIn(".lks", languages["larkin"]["extensions"])
        self.assertIn(".config.lks", languages["larkinconfig"]["filenames"])
        grammars = {entry["language"]: entry["path"] for entry in manifest["contributes"]["grammars"]}
        self.assertEqual(set(grammars), {"larkin", "vas", "larkinconfig"})
        for relative in grammars.values():
            self.assertTrue((_VSCODE / relative).is_file(), relative)

    def test_activation_and_commands(self) -> None:
        manifest = _json("package.json")
        events = manifest["activationEvents"]
        for event in ("onLanguage:larkin", "onLanguage:vas",
                      "onLanguage:larkinconfig", "workspaceContains:project.yml"):
            self.assertIn(event, events)
        commands = {c["command"] for c in manifest["contributes"]["commands"]}
        self.assertEqual(commands, {"larkin.restartServer", "larkin.serverStatus"})

    def test_settings(self) -> None:
        properties = _json("package.json")["contributes"]["configuration"]["properties"]
        expected = {
            "larkin.lsp.enabled", "larkin.lsp.command", "larkin.lsp.args",
            "larkin.toolchainRoot", "larkin.projectRoot", "larkin.lang",
            "larkin.light", "larkin.diagnosticsOnChange", "larkin.projectAnalysis",
        }
        self.assertEqual(set(properties), expected)
        self.assertEqual(properties["larkin.lsp.command"]["default"], "larkin")
        self.assertEqual(properties["larkin.lsp.args"]["default"], ["lsp"])


class GrammarTests(unittest.TestCase):
    def test_larkin_grammar(self) -> None:
        grammar = _json("syntaxes/larkin.tmLanguage.json")
        self.assertEqual(grammar["scopeName"], "source.larkin")
        repository = json.dumps(grammar["repository"])
        for token in ("async", "await", "move", "turbofish", "borrow",
                      "doc-comment", "constant.character.escape", "guard", "defer"):
            self.assertIn(token, repository)
        # Documentation comments must be included before plain // comments.
        self.assertEqual(grammar["patterns"][0], {"include": "#doc-comment"})
        self.assertIn(r"//(?!/)", repository)

    def test_vas_and_config_grammars(self) -> None:
        vas = json.dumps(_json("syntaxes/vas.tmLanguage.json"))
        self.assertIn("CALL_LK", vas)
        self.assertIn("r1[0-5]", vas)
        config = json.dumps(_json("syntaxes/larkinconfig.tmLanguage.json"))
        self.assertIn("task", config)

    def test_language_configurations(self) -> None:
        for name in ("language-configuration.json", "language-configuration-vas.json",
                     "language-configuration-config.json"):
            data = _json(name)
            self.assertIn("comments", data)
            self.assertIn("brackets", data)


class ClientTests(unittest.TestCase):
    def test_extension_bridges_the_server(self) -> None:
        source = _text("src/extension.js")
        for fragment in ("require('./lsp-client')", "request('initialize'",
                         "notify('initialized'", "workspace/didChangeConfiguration",
                         "textDocument/publishDiagnostics", "registerCompletionItemProvider",
                         "registerHoverProvider", "registerDefinitionProvider",
                         "registerDocumentSymbolProvider", "registerWorkspaceSymbolProvider",
                         "registerSignatureHelpProvider", "registerFoldingRangeProvider",
                         "snippetSupport", "LARKIN_ROOT", "LARKIN_PROJECT",
                         "textDocument/didOpen", "textDocument/didChange",
                         "textDocument/didSave", "textDocument/didClose",
                         "larkin.restartServer"):
            self.assertIn(fragment, source)

    def test_client_has_no_npm_dependencies(self) -> None:
        source = _text("src/lsp-client.js")
        self.assertIn("require('node:child_process')", source)
        code = "\n".join(line for line in source.splitlines()
                         if not line.lstrip().startswith("//"))
        self.assertNotIn("require('vscode')", code)
        self.assertNotIn('require("vscode")', code)
        self.assertIn("Content-Length", source)
        self.assertIn("module.exports", source)

    def test_frame_codec_round_trip(self) -> None:
        script = (
            "const {encodeMessage, decodeMessages} = require(" +
            json.dumps(str(_VSCODE / "src" / "lsp-client.js")) + ");\n"
            "const a = encodeMessage({jsonrpc:'2.0',id:1,method:'x'});\n"
            "const b = encodeMessage({jsonrpc:'2.0',id:2,result:null});\n"
            "const both = Buffer.concat([a,b]);\n"
            "const full = decodeMessages(both);\n"
            "if (full.messages.length !== 2 || full.rest.length !== 0) throw new Error('full');\n"
            "const split = decodeMessages(both.subarray(0, a.length - 3));\n"
            "if (split.messages.length !== 0 || split.rest.length !== a.length - 3) throw new Error('split');\n"
            "const tail = decodeMessages(Buffer.concat([split.rest, both.subarray(a.length - 3)]));\n"
            "if (tail.messages.length !== 2 || tail.rest.length !== 0) throw new Error('tail');\n"
            "console.log('codec ok');\n"
        )
        result = subprocess.run(["node", "-e", script], capture_output=True,
                                text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("codec ok", result.stdout)


class DocTests(unittest.TestCase):
    def test_bilingual_docs(self) -> None:
        for lang in ("en", "zh"):
            cli = (_ROOT / "docs" / lang / "cli.md").read_text(encoding="utf-8")
            self.assertIn("## 19.", cli)
            self.assertIn("editors/vscode/README.md", cli)
            version = (_ROOT / "docs" / lang / "version" / "v0.2.5.md").read_text(
                encoding="utf-8")
            self.assertIn("## 12.", version)
            self.assertIn("smoke.js", version)
        readme = _text("README.md")
        self.assertIn("LARKIN_ROOT", readme)
        self.assertIn("TextMate", readme)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

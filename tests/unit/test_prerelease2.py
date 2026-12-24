"""Unit tests for the 0.2.5-PreRelease2 instant-programming batch.

Keyword reservation, parser desugarings, bytecode contract opcode, bilingual
diagnostics, editor assets and the REPL session state.  End-to-end compilation
lives in ``tests/integration/test_prerelease2.py``.
"""

from __future__ import annotations

import io
import json
import unittest
from pathlib import Path

from larkin import __version__, ast, bytecode, lsp, tokens
from larkin.diag import DiagnosticBag
from larkin.parser import parse_source
from larkin.repl import ReplSession

_ROOT = Path(__file__).resolve().parents[2]


def _parse(source: str) -> tuple[ast.Module, DiagnosticBag]:
    bag = DiagnosticBag()
    module = parse_source(source, "<test>", "main", bag)
    return module, bag


def _codes(bag: DiagnosticBag) -> list[str]:
    return [item.code for item in bag.diagnostics]


class KeywordTests(unittest.TestCase):
    def test_contract_keywords_reserved(self) -> None:
        self.assertIn("contract_assert", tokens.KEYWORDS)
        # `pre`/`post` are context keywords, not reserved words: the standard
        # library declares `export fn post(...)` and must keep compiling.
        self.assertNotIn("pre", tokens.KEYWORDS)
        self.assertNotIn("post", tokens.KEYWORDS)
        for word in ("pre", "post", "contract_assert"):
            self.assertIn(word, lsp._KEYWORDS)
            self.assertIn(word, lsp._KEYWORD_HELP)

    def test_stdlib_post_still_an_identifier(self) -> None:
        module, bag = _parse(
            "export fn post(url: Str, body: Str) -> Int { 1 }\n"
        )
        self.assertEqual(_codes(bag), [])
        self.assertEqual(module.decls[0].name, "post")

    def test_inc_dec_punctuation(self) -> None:
        self.assertIn("++", tokens.PUNCTUATION)
        self.assertIn("--", tokens.PUNCTUATION)

    def test_assert_opcode_registered(self) -> None:
        self.assertEqual(bytecode.OPCODE_NAMES[bytecode.OP_ASSERT], "ASSERT")
        self.assertEqual(bytecode.OPCODE_OPERANDS[bytecode.OP_ASSERT], ("name",))

    def test_edition(self) -> None:
        self.assertEqual(__version__, "0.2.5-PreRelease2")


class ParserTests(unittest.TestCase):
    def test_prefix_inc_desugars_to_assign(self) -> None:
        module, bag = _parse("fn main() -> Void { mut i = 0; ++i }\n")
        self.assertEqual(_codes(bag), [])
        items = module.decls[0].body.items
        node = items[-1]
        self.assertIsInstance(node, ast.Assign)
        self.assertEqual(node.op, "=")
        self.assertIsInstance(node.value, ast.Binary)
        self.assertEqual(node.value.op, "+")

    def test_prefix_dec_desugars_to_assign(self) -> None:
        module, bag = _parse("fn main() -> Void { mut i = 0; --i }\n")
        self.assertEqual(_codes(bag), [])
        node = module.decls[0].body.items[-1]
        self.assertEqual(node.value.op, "-")

    def test_bad_inc_target_reports_e3033(self) -> None:
        module, bag = _parse("fn main() -> Void { ++1 }\n")
        self.assertIn("E3033", _codes(bag))

    def test_conditional_expansion_desugars_to_if(self) -> None:
        module, bag = _parse("fn main() -> Void { [x > 0] println(7788) }\n")
        self.assertEqual(_codes(bag), [])
        node = module.decls[0].body.items[-1]
        self.assertIsInstance(node, ast.IfExpr)
        self.assertIsNone(node.else_)
        self.assertEqual(len(node.then.items), 1)

    def test_conditional_expansion_block(self) -> None:
        module, bag = _parse(
            'fn main() -> Void { [x > 0] { println("a"); println("b") } }\n'
        )
        self.assertEqual(_codes(bag), [])
        node = module.decls[0].body.items[-1]
        self.assertIsInstance(node, ast.IfExpr)
        self.assertEqual(len(node.then.items), 2)

    def test_array_literal_still_parses(self) -> None:
        module, bag = _parse("fn main() -> Void { let xs = [1, 2, 3] }\n")
        self.assertEqual(_codes(bag), [])
        self.assertIsInstance(module.decls[0].body.items[-1].init, ast.ArrayLit)

    def test_index_still_parses(self) -> None:
        module, bag = _parse("fn main() -> Void { println(str(xs[0])) }\n")
        self.assertEqual(_codes(bag), [])

    def test_contract_assert_node(self) -> None:
        module, bag = _parse("fn main() -> Void { contract_assert 1 > 0 }\n")
        self.assertEqual(_codes(bag), [])
        node = module.decls[0].body.items[-1]
        self.assertIsInstance(node, ast.ContractAssert)
        self.assertEqual(node.label, "contract_assert")

    def test_pre_post_clauses(self) -> None:
        module, bag = _parse(
            "fn f(x: Int) -> Int pre { x > 0 } post { result > 0 } { x }\n"
        )
        self.assertEqual(_codes(bag), [])
        decl = module.decls[0]
        self.assertEqual(len(decl.pre), 1)
        self.assertEqual(len(decl.post), 1)

    def test_contract_clause_rejects_statements(self) -> None:
        module, bag = _parse(
            "fn f(x: Int) -> Int pre { let y = 1 } { x }\n"
        )
        self.assertIn("E3034", _codes(bag))


class DiagnosticsTests(unittest.TestCase):
    def test_new_codes_bilingual(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "messages" / f"{lang}.yml").read_text()
            for code in ("E3033", "E3034", "R0018"):
                self.assertIn(f"{code}:", text)

    def test_contract_levels_declared(self) -> None:
        from larkin.contracts import LEVELS

        self.assertEqual(LEVELS, frozenset({"ignore", "observe", "enforce"}))


class EditorTests(unittest.TestCase):
    def test_three_editor_assets_cover_contracts(self) -> None:
        assets = (
            "editors/lazyvim/syntax/larkin.vim",
            "editors/lazyvim/queries/larkin/highlights.scm",
            "editors/vscode/syntaxes/larkin.tmLanguage.json",
        )
        for asset in assets:
            text = (_ROOT / asset).read_text()
            self.assertIn("contract_assert", text, asset)

    def test_textmate_json_valid(self) -> None:
        text = (_ROOT / "editors/vscode/syntaxes/larkin.tmLanguage.json").read_text()
        json.loads(text)


class ReplSessionTests(unittest.TestCase):
    def test_session_keeps_bindings(self) -> None:
        session = ReplSession()
        first = session.submit("let x = 5")
        self.assertTrue(first.ok, first.error)
        second = session.submit("x + 1")
        self.assertTrue(second.ok, second.error)
        self.assertEqual(second.output.strip(), "6")

    def test_session_keeps_mutable_state(self) -> None:
        session = ReplSession()
        for line in ("mut i = 0", "++i", "i"):
            result = session.submit(line)
            self.assertTrue(result.ok, result.error)
        self.assertEqual(session.submit("i").output.strip(), "1")

    def test_session_reports_errors_without_crashing(self) -> None:
        session = ReplSession()
        bad = session.submit("undefined_name")
        self.assertFalse(bad.ok)
        self.assertTrue(bad.error)
        good = session.submit("1 + 1")
        self.assertTrue(good.ok, good.error)
        self.assertEqual(good.output.strip(), "2")

    def test_incomplete_input_continues(self) -> None:
        session = ReplSession()
        more, result = session.accept_line("fn f(x: Int) -> Int {")
        self.assertTrue(more)
        self.assertIsNone(result)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

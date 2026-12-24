"""Unit tests for the 0.2.5-PreRelease1 language extensions.

Parser/AST shape, keyword reservation, diagnostic catalogue, bilingual
specification clause and editor asset coverage. End-to-end compilation lives
in ``tests/integration/test_prerelease1.py``.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from larkin import ast, lsp, tokens
from larkin.diag import DiagnosticBag
from larkin.parser import parse_source

_ROOT = Path(__file__).resolve().parents[2]


def _parse(source: str) -> tuple[ast.Module, DiagnosticBag]:
    bag = DiagnosticBag()
    module = parse_source(source, "<test>", "main", bag)
    return module, bag


def _codes(bag: DiagnosticBag) -> list[str]:
    return [item.code for item in bag.diagnostics]


class KeywordTests(unittest.TestCase):
    def test_new_reserved_words(self) -> None:
        for word in ("const", "static", "switch", "case", "default", "where"):
            self.assertIn(word, tokens.KEYWORDS)
            self.assertIn(word, lsp._KEYWORDS)

    def test_no_new_punctuation(self) -> None:
        self.assertIn("$", tokens.PUNCTUATION)


class ParserTests(unittest.TestCase):
    def test_bounds_in_type_params_and_where(self) -> None:
        module, bag = _parse(
            "fn display[T: Show + Eq](x: T) -> Str where T: Show { str(x) }\n"
        )
        self.assertEqual(_codes(bag), [])
        decl = module.decls[0]
        self.assertIsInstance(decl, ast.FnDecl)
        self.assertEqual(decl.type_params, ["T"])
        self.assertEqual([bound.param for bound in decl.bounds], ["T", "T"])
        self.assertEqual([len(bound.traits) for bound in decl.bounds], [2, 1])

    def test_where_associated_type_bound_is_parsed(self) -> None:
        module, bag = _parse(
            "fn f[U](x: U) -> Void where U::Output: Debug { }\n"
        )
        self.assertEqual(_codes(bag), [])
        decl = module.decls[0]
        self.assertEqual(decl.bounds[0].param, "U::Output")

    def test_bounds_are_function_only(self) -> None:
        _module, bag = _parse("struct S[T: Foo] {\n}\n")
        self.assertIn("E1012", _codes(bag))

    def test_default_argument(self) -> None:
        module, bag = _parse("fn add(a: Int, b: Int = 10) -> Int { a + b }\n")
        self.assertEqual(_codes(bag), [])
        decl = module.decls[0]
        self.assertIsNone(decl.params[0].default)
        self.assertIsInstance(decl.params[1].default, ast.IntLit)
        self.assertEqual(decl.params[1].default.value, 10)

    def test_storage_declarations(self) -> None:
        module, bag = _parse(
            "const MAX: Int = 1024\nstatic SEED: Int = 42\nstatic mut COUNTER: Int = 0\n"
        )
        self.assertEqual(_codes(bag), [])
        kinds = [getattr(decl, "storage", None) for decl in module.decls]
        self.assertEqual(kinds, ["const", "static", "static"])
        self.assertFalse(module.decls[0].mutable)
        self.assertTrue(module.decls[2].mutable)

    def test_switch_desugars_to_match(self) -> None:
        module, bag = _parse(
            "fn main() -> Void {\n"
            "    switch 2 {\n"
            "        case 1: print(\"one\")\n"
            "        case 2, 3: print(\"two or three\")\n"
            "        default: print(\"other\")\n"
            "    }\n"
            "}\n"
        )
        self.assertEqual(_codes(bag), [])
        body = module.decls[0].body
        node = body.items[0]
        self.assertIsInstance(node, ast.MatchExpr)
        self.assertEqual(len(node.arms), 4)
        self.assertIsInstance(node.arms[-1].pattern, ast.WildcardPat)

    def test_interpolation_desugars_to_str_calls(self) -> None:
        module, bag = _parse(
            "fn main() -> Void { print($\"hello {1 + 2}!\") }\n"
        )
        self.assertEqual(_codes(bag), [])
        call = module.decls[0].body.items[0]
        self.assertIsInstance(call, ast.Call)
        self.assertIsInstance(call.args[0], ast.Binary)
        self.assertEqual(call.args[0].op, "+")
        self.assertIsInstance(call.args[0].left, ast.Binary)
        self.assertIsInstance(call.args[0].left.right, ast.Call)
        self.assertEqual(call.args[0].left.right.callee.name, "str")

    def test_typed_empty_array(self) -> None:
        module, bag = _parse("fn main() -> Void { let xs = [Int]() }\n")
        self.assertEqual(_codes(bag), [])
        stmt = module.decls[0].body.items[0]
        self.assertIsInstance(stmt.init, ast.ArrayLit)
        self.assertEqual(stmt.init.items, [])
        self.assertTrue(getattr(stmt.init, "typed_empty", False))
        self.assertEqual(stmt.init.element_type.name, "Int")

    def test_ordinary_array_literal_still_parses(self) -> None:
        module, bag = _parse("fn main() -> Void { let xs = [1, 2, 3] }\n")
        self.assertEqual(_codes(bag), [])
        self.assertEqual(len(module.decls[0].body.items[0].init.items), 3)


class FnSigDefaultsTests(unittest.TestCase):
    def test_defaults_survive_interface_json(self) -> None:
        from larkin import typesys

        signature = typesys.FnSig(
            name="scaled", params=(typesys.INT, typesys.INT),
            ret=typesys.INT, defaults=(None, 10),
        )
        restored = typesys.FnSig.from_json(signature.to_json())
        self.assertEqual(restored.defaults, (None, 10))

    def test_fn_sig_helper_accepts_defaults(self) -> None:
        from larkin import typesys

        signature = typesys.fn_sig("f", [typesys.INT], typesys.VOID,
                                   defaults=[42])
        self.assertEqual(signature.defaults, (42,))

    def test_interface_hash_changes_with_defaults(self) -> None:
        from larkin import typesys

        a = typesys.Interface("m", functions={"f": typesys.fn_sig(
            "f", [typesys.INT], typesys.INT)})
        b = typesys.Interface("m", functions={"f": typesys.fn_sig(
            "f", [typesys.INT], typesys.INT, defaults=[7])})
        self.assertNotEqual(typesys.interface_hash(a), typesys.interface_hash(b))


class CatalogTests(unittest.TestCase):
    def test_new_codes_symmetric(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "messages" / f"{lang}.yml").read_text(encoding="utf-8")
            for code in ("E3030", "E3031", "E3032"):
                self.assertIn(f"{code}:", text)
        for lang in ("en", "zh"):
            text = (_ROOT / "docs" / lang / "error-codes.md").read_text(encoding="utf-8")
            for code in ("E3030", "E3031", "E3032"):
                self.assertIn(code, text)

    def test_e3027_no_longer_claims_bounds_unsupported(self) -> None:
        en = (_ROOT / "messages" / "en.yml").read_text(encoding="utf-8")
        self.assertIn("implemented in 0.2.5-PreRelease1", en)

    def test_check_messages_catalog_extended(self) -> None:
        text = (_ROOT / "ci" / "check-messages.py").read_text(encoding="utf-8")
        self.assertIn("(3001, 3034)", text)   # PR1 E3030-E3032, PR2 E3033-E3034
        self.assertIn("(1, 18)", text)        # PR2 R0018


class SpecificationTests(unittest.TestCase):
    def test_clause_19_bilingual(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "docs" / lang / "specification.md").read_text(encoding="utf-8")
            self.assertIn("LK-SPEC-0.2.5-PR2", text)
            self.assertIn("155", text)
        en = (_ROOT / "docs" / "en" / "specification.md").read_text(encoding="utf-8")
        self.assertIn("19 Pre-release language extensions", en)

    def test_version_notes_section_13_bilingual(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "docs" / lang / "version" / "v0.2.5.md").read_text(encoding="utf-8")
            self.assertIn("0.2.5-PreRelease1", text)
            self.assertIn("E3030", text)

    def test_language_reference_section_27_bilingual(self) -> None:
        for lang in ("en", "zh"):
            text = (_ROOT / "docs" / lang / "language-reference.md").read_text(encoding="utf-8")
            self.assertIn("[Int]()", text)
            self.assertIn("`where`", text)


class EditorAssetTests(unittest.TestCase):
    def test_vim_syntax(self) -> None:
        text = (_ROOT / "editors" / "lazyvim" / "syntax" / "larkin.vim").read_text(encoding="utf-8")
        for group in ("larkinStorage", "larkinSwitch", "larkinWhere",
                      "larkinInterpolation"):
            self.assertIn(group, text)

    def test_tree_sitter_query(self) -> None:
        text = (_ROOT / "editors" / "lazyvim" / "queries" / "larkin" /
                "highlights.scm").read_text(encoding="utf-8")
        self.assertIn('"switch"', text)
        self.assertIn("(interpolated_string)", text)

    def test_textmate_grammar(self) -> None:
        grammar = json.loads(
            (_ROOT / "editors" / "vscode" / "syntaxes" /
             "larkin.tmLanguage.json").read_text(encoding="utf-8")
        )
        keywords = " ".join(item.get("match", "")
                            for item in grammar["repository"]["keywords"]["patterns"])
        for word in ("const", "static", "switch", "case", "default", "where"):
            self.assertIn(word, keywords)
        strings = grammar["repository"]["strings"]["patterns"]
        self.assertTrue(any(item.get("name") == "string.interpolated.larkin"
                            for item in strings))

    def test_lsp_help_and_snippets(self) -> None:
        for word in ("const", "static", "switch", "case", "default", "where"):
            self.assertIn(word, lsp._KEYWORD_HELP)
        triggers = [item[1] for item in lsp._SYNTAX_SNIPPETS]
        for trigger in ("switch", "const", "static", "where", "$", "[Int]", "fn"):
            self.assertIn(trigger, triggers)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

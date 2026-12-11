"""Unit tests for the token-based formatter (ARCHITECTURE section 12)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from larkin.diag import DiagnosticBag
from larkin.fmt import format_file, format_source
from larkin.lexer import tokenize
from larkin.project import FormatOptions

#: Corpus of lexically valid snippets covering the language surface used by
#: the formatter tests.  Snippets are deliberately not pretty-printed.
CORPUS: list[tuple[str, str]] = [
    (
        "function",
        "fn add(a: Int, b: Int) -> Int {\n    return a + b\n}\n",
    ),
    (
        "let",
        "fn main() -> Void {\n    let x: Int = 1\n    let mut y = 2\n}\n",
    ),
    (
        "if-else",
        'fn main() -> Void {\n    if x > 0 {\n        print("pos")\n'
        '    } else {\n        print("neg")\n    }\n}\n',
    ),
    (
        "while",
        "fn main() -> Void {\n    while i < n {\n        i += 1\n    }\n}\n",
    ),
    (
        "for",
        "fn main() -> Void {\n    for item in items {\n        print(item)\n    }\n}\n",
    ),
    (
        "match",
        "fn main() -> Void {\n    let name = match value {\n"
        '        1 => "one",\n        _ => "other"\n    }\n}\n',
    ),
    (
        "struct",
        "struct Point {\n    x: Float,\n    y: Float\n}\n",
    ),
    (
        "enum",
        "enum Color {\n    Red,\n    Green,\n    Blue\n}\n",
    ),
    (
        "generics",
        "fn identity[T](value: T) -> T {\n    return value\n}\n",
    ),
    (
        "arrays",
        "fn main() -> Void {\n    let xs: [Int] = [1, 2, 3]\n}\n",
    ),
    (
        "literals",
        "fn main() -> Void {\n    let s: Str = \"hello\"\n"
        "    let c: Char = 'a'\n}\n",
    ),
    (
        "slices",
        "fn main() -> Void {\n    let part = xs[1..3]\n}\n",
    ),
    (
        "comments",
        "// leading comment\n"
        "fn main() -> Void {\n"
        "    let x = 1 // inline comment\n"
        "    /* block */ let y = 2\n"
        "}\n",
    ),
    (
        "doc-comment",
        "/// documented function\nfn documented() -> Void {\n}\n",
    ),
    (
        "blank-lines",
        "fn a() -> Void {\n}\n\n\n\nfn b() -> Void {\n}\n",
    ),
    (
        "multiline-call",
        "fn main() -> Void {\n    let total = add(\n        1,\n        2\n    )\n}\n",
    ),
    (
        "trait-impl",
        "trait Show {\n    fn show(self) -> Str\n}\n\n"
        'impl Show for Point {\n    fn show(self) -> Str {\n        return "p"\n'
        "    }\n}\n",
    ),
    (
        "unary-bitwise",
        "fn main() -> Void {\n    let y = -x + !flag\n"
        "    let z = (a & b) | (c << 2)\n}\n",
    ),
    (
        "optional",
        "fn main() -> Void {\n    let maybe: Int? = nil\n}\n",
    ),
    (
        "import-export",
        "import util::math\nexport fn helper() -> Void {\n}\n",
    ),
    (
        "method-call",
        "fn main() -> Void {\n    let n = xs.len()\n    let v = point.x\n}\n",
    ),
]


def _signature(source: str) -> list[tuple[str, str]]:
    """Non-trivia token signature used for semantic-preservation checks."""
    bag = DiagnosticBag()
    tokens = tokenize(source, "<signature>", bag)
    return [
        (token.kind, token.text)
        for token in tokens
        if token.kind not in ("NEWLINE", "EOF")
    ]


class FormatSourceTests(unittest.TestCase):
    def test_idempotent_with_default_options(self) -> None:
        options = FormatOptions()
        for name, source in CORPUS:
            with self.subTest(snippet=name):
                first = format_source(source, "<test>.lk", options)
                second = format_source(first.text, "<test>.lk", options)
                self.assertEqual(second.text, first.text)
                self.assertFalse(second.changed)

    def test_idempotent_with_indent_two(self) -> None:
        options = FormatOptions(indent=2)
        for name, source in CORPUS:
            with self.subTest(snippet=name):
                first = format_source(source, "<test>.lk", options)
                second = format_source(first.text, "<test>.lk", options)
                self.assertEqual(second.text, first.text)
                self.assertFalse(second.changed)

    def test_token_sequence_is_preserved(self) -> None:
        options = FormatOptions(trailing_comma=False)
        for name, source in CORPUS:
            with self.subTest(snippet=name):
                result = format_source(source, "<test>.lk", options)
                self.assertEqual(_signature(result.text), _signature(source))

    def test_indent_option_applied(self) -> None:
        source = "fn main() -> Void {\nlet x = 1\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions(indent=2))
        self.assertIn("\n  let x = 1\n", result.text)

    def test_comments_are_preserved(self) -> None:
        source = (
            "// top comment\n"
            "fn main() -> Void {\n"
            "    let x = 1 // trailing\n"
            "    /* block comment */ let y = 2\n"
            "    /// doc style\n"
            "}\n"
        )
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("// top comment", result.text)
        self.assertIn("let x = 1 // trailing", result.text)
        self.assertIn("/* block comment */ let y = 2", result.text)
        self.assertIn("/// doc style", result.text)

    def test_blank_lines_collapse(self) -> None:
        source = "fn a() -> Void {\n}\n\n\n\nfn b() -> Void {\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertEqual(result.text.count("\n\n"), 1)
        self.assertNotIn("\n\n\n", result.text)

    def test_top_level_blank_line_is_inserted(self) -> None:
        source = "fn a() -> Void {\n}\nfn b() -> Void {\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("}\n\nfn b() -> Void {", result.text)

    def test_spacing_is_normalised(self) -> None:
        source = "fn main() -> Void {\n    let y = f( 1 , 2 )\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("let y = f(1, 2)", result.text)

    def test_unary_operators_stay_tight(self) -> None:
        source = "fn main() -> Void {\n    let x = -1 + !flag\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("let x = -1 + !flag", result.text)

    def test_trailing_comma_added_to_multiline_array(self) -> None:
        source = "let xs = [\n    1,\n    2\n]\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("2,\n]", result.text)
        again = format_source(result.text, "<test>.lk", FormatOptions())
        self.assertEqual(again.text, result.text)
        self.assertFalse(again.changed)
        expected = _signature(source)
        expected = expected[:-1] + [(",", ",")] + expected[-1:]
        self.assertEqual(_signature(result.text), expected)

    def test_trailing_comma_disabled(self) -> None:
        source = "let xs = [\n    1,\n    2\n]\n"
        options = FormatOptions(trailing_comma=False)
        result = format_source(source, "<test>.lk", options)
        self.assertEqual(_signature(result.text), _signature(source))

    def test_lexical_error_returns_original(self) -> None:
        source = 'let x = "unterminated\n'
        bag = DiagnosticBag()
        result = format_source(source, "<test>.lk", FormatOptions(), bag)
        self.assertEqual(result.text, source)
        self.assertFalse(result.changed)
        self.assertTrue(bag.has_errors)
        self.assertEqual(bag.errors[0].code, "E0002")

    def test_empty_source(self) -> None:
        result = format_source("", "<test>.lk", FormatOptions())
        self.assertEqual(result.text, "")
        self.assertFalse(result.changed)

    def test_format_file_write(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "main.lk"
            source = "fn main() -> Void {\nlet x = 1\n}\n"
            path.write_text(source, encoding="utf-8")
            dry = format_file(path, FormatOptions())
            self.assertTrue(dry.changed)
            self.assertEqual(path.read_text(encoding="utf-8"), source)
            written = format_file(path, FormatOptions(), write=True)
            self.assertEqual(path.read_text(encoding="utf-8"), written.text)
            self.assertIn("\n    let x = 1\n", written.text)

    def test_postfix_unwrap_does_not_merge_with_equality(self) -> None:
        # Regression: `x! == y` must never be printed as `x !== y` (a different
        # token sequence that would change the program's meaning).
        source = "fn main() -> Void {\n    let x: Int? = 1\n    assert(x! == 1)\n}\n"
        result = format_source(source, "t.lk", FormatOptions())
        self.assertNotIn("!==", result.text)
        self.assertIn("x! == 1", result.text)
        again = format_source(result.text, "t.lk", FormatOptions())
        self.assertEqual(again.text, result.text)
        original = [
            (token.kind, token.value)
            for token in tokenize(source, "t.lk", DiagnosticBag())
            if token.kind != "NEWLINE"
        ]
        formatted = [
            (token.kind, token.value)
            for token in tokenize(result.text, "t.lk", DiagnosticBag())
            if token.kind != "NEWLINE"
        ]
        self.assertEqual(original, formatted)

    def test_format_file_reports_lexical_errors(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.lk"
            source = 'let x = "unterminated\n'
            path.write_text(source, encoding="utf-8")
            bag = DiagnosticBag()
            result = format_file(path, FormatOptions(), bag=bag)
            self.assertEqual(result.text, source)
            self.assertFalse(result.changed)
            self.assertTrue(bag.has_errors)
            self.assertEqual(bag.errors[0].code, "E0002")
            self.assertEqual(path.read_text(encoding="utf-8"), source)


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()

"""Unit tests for the header-definition preprocessor."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from larkin.diag import DiagnosticBag
from larkin.header import (
    CompileContext,
    preprocess_file,
    preprocess_source,
    read_context,
)


def codes(bag: DiagnosticBag) -> list[str]:
    return [diag.code for diag in bag.diagnostics]


class HeaderParsingTests(unittest.TestCase):
    def test_reserved_and_custom_values(self) -> None:
        bag = DiagnosticBag()
        cleaned, context = preprocess_source(
            "#let ~:head_define::test = <True>\n"
            "#let head_define::entry = <\"start\">\n"
            "#let config::mode = <\"debug\">\n"
            "#let config::limit = <3>\n"
            "#let config::ratio = <1.5>\n"
            "fn main() -> Void { }\n",
            "test.lk",
            bag,
        )
        self.assertEqual(codes(bag), [])
        self.assertTrue(context.is_test)
        self.assertEqual(context.entry_name, "start")
        self.assertEqual(context.get_value("config::mode"), "debug")
        self.assertEqual(context.get_value("config::limit"), 3)
        self.assertEqual(context.get_value("config::ratio"), 1.5)
        # Header lines are removed before parsing.
        self.assertNotIn("#let", cleaned)
        self.assertIn("fn main()", cleaned)
        self.assertTrue(cleaned.startswith("\n\n\n\n\n"))

    def test_duplicate_definition_warns_and_last_wins(self) -> None:
        bag = DiagnosticBag()
        _cleaned, context = preprocess_source(
            "#let ~:head_define::test = <False>\n"
            "#let ~:head_define::test = <True>\n"
            "fn main() -> Void { }\n",
            "dup.lk",
            bag,
        )
        self.assertEqual(codes(bag), ["W0701"])
        self.assertTrue(context.is_test)

    def test_unknown_reserved_key_warns(self) -> None:
        bag = DiagnosticBag()
        _cleaned, _context = preprocess_source(
            "#let ~:head_define::typo = <True>\nfn main() -> Void { }\n",
            "unknown.lk",
            bag,
        )
        self.assertEqual(codes(bag), ["W0702"])

    def test_malformed_header_is_e0701(self) -> None:
        bag = DiagnosticBag()
        preprocess_source("#let broken\nfn main() -> Void { }\n", "bad.lk", bag)
        self.assertEqual(codes(bag), ["E0701"])

    def test_unterminated_value_is_e0701(self) -> None:
        bag = DiagnosticBag()
        preprocess_source(
            "#let ~:head_define::test = <True\nfn main() -> Void { }\n",
            "bad.lk",
            bag,
        )
        self.assertEqual(codes(bag), ["E0701"])

    def test_wrong_type_is_e0702(self) -> None:
        bag = DiagnosticBag()
        preprocess_source(
            "#let ~:head_define::test = <1>\nfn main() -> Void { }\n",
            "bad.lk",
            bag,
        )
        self.assertEqual(codes(bag), ["E0702"])

    def test_lang_must_be_en_or_zh(self) -> None:
        bag = DiagnosticBag()
        preprocess_source(
            "#let ~:head_define::lang = <\"fr\">\nfn main() -> Void { }\n",
            "bad.lk",
            bag,
        )
        self.assertEqual(codes(bag), ["E0702"])

    def test_header_after_first_declaration_is_not_collected(self) -> None:
        bag = DiagnosticBag()
        cleaned, context = preprocess_source(
            "fn main() -> Void { }\n#let ~:head_define::test = <True>\n",
            "late.lk",
            bag,
        )
        self.assertEqual(codes(bag), [])
        self.assertIn("#let", cleaned)
        self.assertFalse(context.is_test)

    def test_dot_separator_is_equivalent(self) -> None:
        _cleaned, context = preprocess_source(
            "#let config.mode = <\"debug\">\nfn main() -> Void { }\n",
            "dot.lk",
            bag := DiagnosticBag(),
        )
        self.assertEqual(codes(bag), [])
        self.assertEqual(context.get_value("config::mode"), "debug")


class HeaderFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_lki_is_merged_before_lk(self) -> None:
        (self.root / "mod.lki").write_text(
            "#let config::mode = <\"debug\">\n"
            "#let ~:head_define::test = <True>\n",
            encoding="utf-8",
        )
        (self.root / "mod.lk").write_text(
            "#let config::mode = <\"release\">\n"
            "fn main() -> Void { }\n",
            encoding="utf-8",
        )
        bag = DiagnosticBag()
        cleaned, context = preprocess_file(self.root / "mod.lk", bag)
        self.assertEqual(codes(bag), ["W0701"])
        self.assertEqual(context.get_value("config::mode"), "release")
        self.assertTrue(context.is_test)
        self.assertNotIn("#let", cleaned)

    def test_read_context_ignores_diagnostics(self) -> None:
        (self.root / "x.lk").write_text(
            "#let ~:head_define::lang = <\"zh\">\n"
            "#let bad\n"
            "fn main() -> Void { }\n",
            encoding="utf-8",
        )
        context = read_context(self.root / "x.lk")
        self.assertEqual(context.lang, "zh")

    def test_empty_context(self) -> None:
        (self.root / "plain.lk").write_text(
            "fn main() -> Void { }\n", encoding="utf-8"
        )
        context = read_context(self.root / "plain.lk")
        self.assertIsInstance(context, CompileContext)
        self.assertTrue(context.is_empty())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

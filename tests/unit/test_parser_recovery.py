"""Regression tests for parser error recovery (must never loop forever)."""

from __future__ import annotations

import unittest

from larkin.diag import DiagnosticBag
from larkin.parser import parse_source


def _parse(source: str):
    bag = DiagnosticBag()
    module = parse_source(source, "test.lk", "main", bag)
    return module, bag


class ParserRecoveryTests(unittest.TestCase):
    def test_semicolon_between_class_members_is_accepted(self) -> None:
        module, bag = _parse(
            "class A { let x: Int; fn f(self) -> Int { return self.x } }\n"
            "fn main() -> Void { let a = A { x: 1 }; println(str(a.f())) }\n"
        )
        self.assertFalse(bag.has_errors, [d.code for d in bag.diagnostics])
        self.assertEqual(len(module.decls), 2)

    def test_invalid_class_member_reports_error_without_hanging(self) -> None:
        for source in (
            "class A { @attr let x: Int }\n",
            "class A { struct S { } }\n",
            "class A { @ }\n",
        ):
            with self.subTest(source=source):
                module, bag = _parse(source)
                self.assertTrue(bag.has_errors)
                self.assertIsNotNone(module)

    def test_class_method_attributes_are_accepted(self) -> None:
        module, bag = _parse(
            "class A {\n"
            "    @inline fn f(self) -> Int { return 1 }\n"
            "}\n"
            "fn main() -> Void { println(str(A().f())) }\n"
        )
        self.assertFalse(bag.has_errors, [d.code for d in bag.diagnostics])
        self.assertEqual(len(module.decls), 2)

    def test_invalid_class_member_followed_by_valid_code(self) -> None:
        module, bag = _parse(
            "class A { struct S { } }\n"
            "fn main() -> Void { println(\"ok\") }\n"
        )
        self.assertTrue(bag.has_errors)
        # Recovery must still reach the following function declaration.
        self.assertTrue(any(getattr(d, "name", "") == "main" for d in module.decls))

    def test_braced_list_recovery_progress(self) -> None:
        for source in (
            "struct S { @ }\n",
            "enum E { ? }\n",
            "impl A { @ }\n",
            "trait T { }}</n",
        ):
            with self.subTest(source=source):
                _module, bag = _parse(source)
                self.assertTrue(bag.has_errors)


if __name__ == "__main__":
    unittest.main()

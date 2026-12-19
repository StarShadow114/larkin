"""Unit tests for the 0.2.4 borrow checker, lifetimes and ownership rules.

Covered here:

* the ``move`` keyword, ``MoveExpr`` AST node and ``&mut`` unary operator;
* each of the six E4xxx codes fires on exactly its own violation;
* borrows are released at the end of the checker scope where they were created,
  so scoped shared/mutable borrows can be followed by a move;
* ownership transfer is static only: values keep the VM's value semantics, and a
  fresh ``let`` rebinds the name;
* lambda captures obey the enclosing function's borrow/move rules;
* the formatter keeps ``&mut`` as one operator.

Parser/checker tests call :func:`larkin.parser.parse_source` and
:func:`larkin.checker.check_module` directly; execution tests use
:func:`larkin.python_api.run_source` (no subprocesses).
"""

from __future__ import annotations

import unittest
from textwrap import dedent

from larkin import ast
from larkin.checker import check_module
from larkin.diag import DiagnosticBag
from larkin.fmt import format_source
from larkin.lexer import tokenize
from larkin.parser import parse_source
from larkin.project import FormatOptions
from larkin.python_api import LarkinEmbedError, run_source

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def program(text: str) -> str:
    """Dedent a triple-quoted Larkin program and drop the leading newline."""
    return dedent(text).lstrip("\n")


def _parse(source: str):
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", "main", bag)
    return module, [d.code for d in bag.diagnostics]


def codes(source: str) -> list[str]:
    """Diagnostic codes produced by parsing + checking (no code generation)."""
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", "main", bag)
    if bag.diagnostics:
        return [d.code for d in bag.diagnostics]
    check_module(module, {}, bag)
    return [d.code for d in bag.diagnostics]


def _run(testcase: unittest.TestCase, source: str) -> str:
    try:
        result = run_source(source)
    except LarkinEmbedError as error:  # pragma: no cover - failure path
        testcase.fail(f"compilation failed: {error}")
    testcase.assertEqual(result.exit_code, 0, f"runtime error:\n{result.stderr}")
    return result.stdout


# ---------------------------------------------------------------------------
# Syntax
# ---------------------------------------------------------------------------


class OwnershipSyntaxTests(unittest.TestCase):
    def test_move_is_a_keyword_and_expression(self) -> None:
        bag = DiagnosticBag()
        kinds = [t.kind for t in tokenize("move x", "<test>.lk", bag)
                 if t.kind not in ("NEWLINE", "EOF")]
        self.assertEqual([d.code for d in bag.diagnostics], [])
        self.assertEqual(kinds, ["move", "IDENT"])
        module, parse_codes = _parse(program("""
            fn main() -> Void {
                let x = 1
                let y = move x
                println(str(y))
            }
        """))
        self.assertEqual(parse_codes, [])
        init = module.decls[0].body.items[1].init
        self.assertIsInstance(init, ast.MoveExpr)
        self.assertIsInstance(init.operand, ast.Var)

    def test_mut_borrow_unary_operator(self) -> None:
        module, parse_codes = _parse(program("""
            fn main() -> Void {
                mut x = 1
                let p = &mut x
                *p = 2
            }
        """))
        self.assertEqual(parse_codes, [])
        init = module.decls[0].body.items[1].init
        self.assertIsInstance(init, ast.Unary)
        self.assertEqual(init.op, "&mut")
        self.assertIsInstance(init.operand, ast.Var)

    def test_formatter_keeps_mut_borrow_compact(self) -> None:
        source = program("""
            fn main() -> Void {
                mut x = 1
                let p = &mut x
                *p = 2
            }
        """)
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertFalse(result.changed)
        self.assertIn("&mut x", result.text)
        self.assertEqual(result.text, format_source(result.text, "<test>.lk",
                                                   FormatOptions()).text)


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


class BorrowDiagnosticTests(unittest.TestCase):
    def test_e4001_mutable_borrow_conflicts_with_active_borrow(self) -> None:
        self.assertIn("E4001", codes(program("""
            fn main() -> Void {
                mut x = 1
                let a = &x
                let b = &mut x
            }
        """)))

    def test_e4002_shared_borrow_of_mutably_borrowed_value(self) -> None:
        found = codes(program("""
            fn main() -> Void {
                mut x = 1
                let a = &mut x
                let b = &x
            }
        """))
        self.assertIn("E4002", found)
        self.assertNotIn("E4003", found)  # no duplicate use-check diagnostic

    def test_e4003_use_of_borrowed_binding(self) -> None:
        self.assertIn("E4003", codes(program("""
            fn main() -> Void {
                mut x = 1
                let p = &mut x
                println(str(x))
            }
        """)))

    def test_e4004_borrow_escapes_owner_lifetime(self) -> None:
        self.assertIn("E4004", codes(program("""
            fn borrow() -> &Int {
                mut x = 1
                return &x
            }
            fn main() -> Void {}
        """)))

    def test_e4005_mutable_borrow_of_immutable_binding(self) -> None:
        self.assertIn("E4005", codes(program("""
            fn main() -> Void {
                let x = 1
                let p = &mut x
            }
        """)))

    def test_e4006_use_after_move(self) -> None:
        self.assertIn("E4006", codes(program("""
            fn main() -> Void {
                let x = 1
                let y = move x
                println(str(x))
            }
        """)))

    def test_e4006_borrow_after_move(self) -> None:
        self.assertIn("E4006", codes(program("""
            fn main() -> Void {
                mut x = 1
                let y = move x
                let p = &x
            }
        """)))

    def test_lambda_capture_obeys_borrow_rules(self) -> None:
        self.assertIn("E4003", codes(program("""
            fn main() -> Void {
                mut x = 1
                let p = &mut x
                let f = fn() -> Int { x }
                println(str(f()))
            }
        """)))


# ---------------------------------------------------------------------------
# Execution: scope-inferred lifetimes and static ownership
# ---------------------------------------------------------------------------


class OwnershipExecutionTests(unittest.TestCase):
    def test_scoped_borrows_then_move(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn main() -> Void {
                    mut x = 1
                    {
                        let p = &mut x
                        *p = 2
                        println(str(*p))
                    }
                    {
                        let q = &x
                        println(str(*q))
                    }
                    let y = move x
                    println(str(y))
                }
            """)),
            "2\n2\n2\n",
        )

    def test_move_is_static_only(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn main() -> Void {
                    let x = 7
                    let y = move x
                    println(str(y))
                    let x = 9
                    println(str(x))
                }
            """)),
            "7\n9\n",
        )

    def test_shared_borrows_coexist(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn main() -> Void {
                    let x = 3
                    let a = &x
                    let b = &x
                    println(str(*a + *b))
                }
            """)),
            "6\n",
        )


if __name__ == "__main__":
    unittest.main()

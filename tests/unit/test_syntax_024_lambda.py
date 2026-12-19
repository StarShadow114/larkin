"""Unit tests for the 0.2.4 anonymous-function and generic-function-value work.

Covered here:

* ``fn(params) -> Ret { ... }`` in expression position (lambda AST);
* checker annotations: synthetic lifted name, ordered captures and fn type;
* by-value capture, nested lambdas, closures returned from functions and
  lambdas passed where a ``fn(...)`` type is expected (parameter inference);
* ``id::<Int>`` turbofish: explicitly instantiated generic functions as
  first-class values, plus ``id::<Int>(x)`` call syntax;
* ``E3027`` still applies to an uninstantiated generic function value;
* the formatter keeps ``::<T>`` compact.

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
    return module, bag


def _check(source: str):
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", "main", bag)
    if bag.diagnostics:
        return module, [d.code for d in bag.diagnostics]
    check_module(module, {}, bag)
    return module, [d.code for d in bag.diagnostics]


def _lambda(source: str) -> ast.LambdaExpr:
    """Return the lambda in ``fn main() -> Void { let f = <lambda> }``."""
    module, codes = _check(program(source))
    if codes:
        raise AssertionError(f"unexpected diagnostics: {codes}")
    for decl in module.decls:
        if not isinstance(decl, ast.FnDecl) or decl.body is None:
            continue
        for item in decl.body.items:
            if isinstance(item, ast.LetStmt) and isinstance(item.init, ast.LambdaExpr):
                return item.init
    raise AssertionError("no lambda let-binding found")


def _run(testcase: unittest.TestCase, source: str) -> str:
    try:
        result = run_source(source)
    except LarkinEmbedError as error:  # pragma: no cover - failure path
        testcase.fail(f"compilation failed: {error}")
    testcase.assertEqual(result.exit_code, 0, f"runtime error:\n{result.stderr}")
    testcase.assertEqual(result.stderr, "")
    return result.stdout


# ---------------------------------------------------------------------------
# Parser / checker annotations
# ---------------------------------------------------------------------------


class LambdaSyntaxTests(unittest.TestCase):
    def test_lambda_expression_ast(self) -> None:
        module, bag = _parse(program("""
            fn main() -> Void {
                let f = fn(x: Int) -> Int { x + 1 }
            }
        """))
        self.assertEqual([d.code for d in bag.diagnostics], [])
        init = module.decls[0].body.items[0].init
        self.assertIsInstance(init, ast.LambdaExpr)
        self.assertEqual([p.name for p in init.params], ["x"])
        self.assertIsNotNone(init.ret)
        self.assertIsInstance(init.body, ast.Block)

    def test_checker_records_name_type_and_captures(self) -> None:
        node = _lambda("""
            fn main() -> Void {
                let base = 10
                let f = fn(x: Int) -> Int { x + base }
                println(str(f(1)))
            }
        """)
        self.assertTrue(str(node.name).endswith("::__lambda1"), node.name)
        self.assertEqual(node.captured, ["base"])
        self.assertEqual(len(node.param_types), 1)
        self.assertEqual(node.fn_type.ret.name, "Int")

    def test_expected_fn_type_infers_untyped_parameters(self) -> None:
        node = _lambda("""
            fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

            fn main() -> Void {
                let g: fn(Int) -> Int = fn(x) { x * 2 }
                println(str(apply(g, 3)))
            }
        """)
        self.assertEqual(node.param_types[0].name, "Int")
        self.assertEqual(node.captured, [])

    def test_uninstantiated_generic_value_still_reports_e3027(self) -> None:
        _module, codes = _check(program("""
            fn id[T](x: T) -> T { x }

            fn main() -> Void {
                let f = id
            }
        """))
        self.assertIn("E3027", codes)

    def test_lambda_return_type_mismatch(self) -> None:
        _module, codes = _check(program("""
            fn main() -> Void {
                let f = fn(x: Int) -> Int { str(x) }
            }
        """))
        self.assertIn("E3015", codes)

    def test_formatter_keeps_turbofish_compact(self) -> None:
        source = program("""
            fn id[T](x: T) -> T { x }

            fn main() -> Void {
                let f = id::<Int>
                println(str(f(1)))
            }
        """)
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("id::<Int>", result.text)
        self.assertEqual(result.text, format_source(result.text, "<test>.lk",
                                                   FormatOptions()).text)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------


class LambdaExecutionTests(unittest.TestCase):
    def test_capture_by_value_and_call(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn apply(f: fn(Int) -> Int, v: Int) -> Int { f(v) }

                fn main() -> Void {
                    let base = 10
                    let add = fn(x: Int) -> Int { x + base }
                    println(str(add(5)))
                    println(str(apply(add, 7)))
                }
            """)),
            "15\n17\n",
        )

    def test_nested_lambda_and_returned_closure(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn twice(f: fn(Int) -> Int, v: Int) -> Int { f(f(v)) }

                fn make_adder(n: Int) -> fn(Int) -> Int {
                    let inner = fn(x: Int) -> Int { x + n }
                    inner
                }

                fn main() -> Void {
                    let a = make_adder(3)
                    println(str(a(4)))
                    println(str(twice(a, 1)))
                    let scale = 2
                    let nested = fn(y: Int) -> Int {
                        let g = fn(z: Int) -> Int { z * scale }
                        g(y) + 1
                    }
                    println(str(nested(5)))
                }
            """)),
            "7\n7\n11\n",
        )

    def test_generic_function_value(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn id[T](x: T) -> T { x }

                fn main() -> Void {
                    let f = id::<Int>
                    println(str(f(42)))
                    let g = id::<Str>
                    println(g("ok"))
                    let h: fn(Int) -> Int = id::<Int>
                    println(str(h(7)))
                    println(str(id::<Int>(9)))
                }
            """)),
            "42\nok\n7\n9\n",
        )

    def test_capture_is_a_snapshot(self) -> None:
        self.assertEqual(
            _run(self, program("""
                fn main() -> Void {
                    mut n = 1
                    let f = fn() -> Int { n }
                    n = 9
                    println(str(f()))
                }
            """)),
            "1\n",
        )


if __name__ == "__main__":
    unittest.main()

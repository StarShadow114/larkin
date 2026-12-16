"""Unit tests for the Larkin v0.2.3 syntax additions.

Covered here:

* word operators ``and`` / ``or`` / ``not`` (lexing, AST equivalence with
  ``&&`` / ``||`` / ``!``, precedence and short-circuit evaluation);
* ``do { ... } while`` / ``until`` post-tested loops;
* ``guard cond else { ... }`` (including ``E2019``);
* block-scoped ``defer`` lowering and LIFO execution (including ``E2020``);
* runtime type tests ``is`` / ``is not`` / ``not is`` and safe casts ``as?``
  (including ``E3028``);
* destructuring ``let`` / ``mut`` / ``for`` bindings, struct patterns, tuple
  field access ``.0`` / ``.1`` (including ``E3024`` / ``E2009`` / ``E2011`` /
  ``E2005`` / ``E3029``);
* ``finally`` running on ``return`` / ``break`` / ``continue`` (v0.2.3 fix).

Parser and checker tests call :func:`larkin.parser.parse_source` and
:func:`larkin.checker.check_module` directly; VM tests compile and execute
through :func:`larkin.python_api.run_source` (no subprocesses).
"""

from __future__ import annotations

import unittest
from dataclasses import fields, is_dataclass
from textwrap import dedent

from larkin import ast
from larkin.checker import check_module
from larkin.diag import DiagnosticBag
from larkin.lexer import tokenize
from larkin.parser import parse_source
from larkin.python_api import LarkinEmbedError, run_source

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_NEW_KEYWORDS = ("and", "or", "not", "do", "until", "guard", "defer", "is")

_OP_ALIASES = {"and": "&&", "or": "||", "not": "!"}


def program(text: str) -> str:
    """Dedent a triple-quoted Larkin program and drop the leading newline."""
    return dedent(text).lstrip("\n")


def _parse(source: str, module_path: str = "main"):
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", module_path, bag)
    return module, bag


def parse_codes(source: str) -> list[str]:
    """Diagnostic codes produced by lexing + parsing only."""
    return [diagnostic.code for diagnostic in _parse(source)[1].diagnostics]


def compile_codes(source: str, module_path: str = "main") -> list[str]:
    """Diagnostic codes produced by parsing + checking (no code generation)."""
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", module_path, bag)
    if bag.diagnostics:
        return [diagnostic.code for diagnostic in bag.diagnostics]
    check_module(module, {}, bag)
    return [diagnostic.code for diagnostic in bag.diagnostics]


def body_items(source: str) -> list[ast.Node]:
    """Parse ``source`` as the body of ``fn main() -> Void`` and return items."""
    module, bag = _parse(
        "fn main() -> Void {\n" + source + "\n}\n"
    )
    if bag.diagnostics:
        codes = [diagnostic.code for diagnostic in bag.diagnostics]
        raise AssertionError(f"unexpected parser diagnostics for body: {codes}")
    return module.decls[0].body.items


def expr(source: str) -> ast.Expr:
    """Parse one expression statement inside a function body."""
    items = body_items(source)
    assert len(items) == 1, f"expected one item, got {len(items)}"
    return items[0]


def token_kinds(source: str) -> list[str]:
    bag = DiagnosticBag()
    tokens = tokenize(source, "<test>.lk", bag)
    return [token.kind for token in tokens if token.kind not in ("NEWLINE", "EOF")]


def run_program(testcase: unittest.TestCase, source: str) -> str:
    """Compile and execute ``source`` in-process; assert success; return stdout."""
    try:
        result = run_source(source)
    except LarkinEmbedError as error:  # pragma: no cover - failure path
        testcase.fail(f"compilation failed: {error}")
    testcase.assertEqual(result.exit_code, 0, f"runtime error:\n{result.stderr}")
    return result.stdout


def _canonical(value, field_name=None):
    """Span-free, alias-normalised structural view of an AST node."""
    if is_dataclass(value) and not isinstance(value, type):
        return (
            type(value).__name__,
            {
                field.name: _canonical(getattr(value, field.name), field.name)
                for field in fields(value)
                if field.name != "span"
            },
        )
    if isinstance(value, list):
        return [_canonical(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_canonical(item) for item in value)
    if isinstance(value, dict):
        return {key: _canonical(item) for key, item in value.items()}
    if field_name == "op" and isinstance(value, str) and value in _OP_ALIASES:
        return _OP_ALIASES[value]
    return value


def is_wildcard(node: ast.Node) -> bool:
    """True when a destructuring pattern ignores its position.

    The parser represents ``_`` in a binding target either as a dedicated
    ``WildcardPat`` or as a ``BindingPat`` named ``_``; both bind nothing and
    are treated identically by the checker and code generator.
    """
    return isinstance(node, ast.WildcardPat) or (
        isinstance(node, ast.BindingPat) and node.name == "_"
    )


def same_ast(first: ast.Node, second: ast.Node) -> bool:
    """Compare two parsed nodes ignoring spans and and/or/not aliases."""
    return _canonical(first) == _canonical(second)


# ---------------------------------------------------------------------------
# Lexer and word operators
# ---------------------------------------------------------------------------


class WordOperatorTests(unittest.TestCase):
    def test_new_keywords_are_tokenized_as_keywords(self) -> None:
        source = "and or not do until guard defer is"
        self.assertEqual(token_kinds(source), list(_NEW_KEYWORDS))

    def test_repeat_is_still_an_identifier(self) -> None:
        self.assertEqual(token_kinds("repeat"), ["IDENT"])
        output = run_program(
            self,
            program(
                """
                fn repeat(value: Int) -> Int {
                    value + 1
                }

                fn main() -> Void {
                    let repeat = repeat(41)
                    println(str(repeat))
                }
                """
            ),
        )
        self.assertEqual(output, "42\n")

    def test_new_keywords_are_reserved(self) -> None:
        for keyword in _NEW_KEYWORDS:
            with self.subTest(keyword=keyword, position="function"):
                self.assertIn(
                    "E1015", parse_codes("fn %s() -> Void {\n}\n" % keyword)
                )
            with self.subTest(keyword=keyword, position="struct"):
                self.assertIn(
                    "E1015",
                    parse_codes("struct %s {\n    value: Int,\n}\n" % keyword),
                )
            with self.subTest(keyword=keyword, position="parameter"):
                self.assertIn(
                    "E1015",
                    parse_codes("fn main(%s: Int) -> Void {\n}\n" % keyword),
                )
            with self.subTest(keyword=keyword, position="let"):
                # A keyword cannot name a `let` binding either; the parser
                # rejects it (E1015 when reported through _expect_ident, or
                # E1001 from the destructuring-aware binding-target parser).
                codes = parse_codes(
                    "fn main() -> Void {\n    let %s = 1\n}\n" % keyword
                )
                self.assertTrue(
                    {"E1015", "E1001"} & set(codes),
                    f"keyword {keyword} accepted as a let binding: {codes}",
                )

    def test_word_operators_parse_like_symbolic_operators(self) -> None:
        equivalents = [
            ("a and b", "a && b"),
            ("a or b", "a || b"),
            ("not a", "!a"),
            ("a and b or c", "a && b || c"),
            ("a or b and c", "a || b && c"),
            ("a and b and c", "a && b && c"),
            ("a or b or c", "a || b || c"),
            ("not a and b", "!a && b"),
            ("not (a and b)", "!(a && b)"),
            ("not not a", "!!a"),
        ]
        for word_form, symbol_form in equivalents:
            with self.subTest(word_form=word_form):
                word_node = expr(word_form)
                symbol_node = expr(symbol_form)
                self.assertTrue(
                    same_ast(word_node, symbol_node),
                    f"{word_form!r} parsed as {_canonical(word_node)!r}, "
                    f"{symbol_form!r} parsed as {_canonical(symbol_node)!r}",
                )

    def test_and_or_are_binary_and_not_is_unary(self) -> None:
        and_node = expr("a and b")
        self.assertIsInstance(and_node, ast.Binary)
        self.assertEqual(and_node.op, "and")
        or_node = expr("a or b")
        self.assertIsInstance(or_node, ast.Binary)
        self.assertEqual(or_node.op, "or")
        not_node = expr("not a")
        self.assertIsInstance(not_node, ast.Unary)
        self.assertEqual(not_node.op, "not")
        self.assertIsInstance(not_node.operand, ast.Var)

    def test_and_or_precedence_matches_symbolic_forms(self) -> None:
        # `and` binds tighter than `or`, so `a or b and c` is `a or (b and c)`.
        node = expr("a or b and c")
        self.assertIsInstance(node, ast.Binary)
        self.assertEqual(node.op, "or")
        self.assertIsInstance(node.right, ast.Binary)
        self.assertEqual(node.right.op, "and")

    def test_word_operator_runtime_truth_tables_and_short_circuit(self) -> None:
        source = program(
            """
            fn side(tag: Str, value: Bool) -> Bool {
                println(tag)
                value
            }

            fn main() -> Void {
                println(str(true and true))
                println(str(true and false))
                println(str(false and true))
                println(str(false or false))
                println(str(false or true))
                println(str(not true))
                println(str(not false))
                println(str(not (1 > 2)))
                println(str(false and side("and-rhs", true)))
                println(str(true or side("or-rhs", false)))
                println(str(true and side("and-eval", true)))
                println(str(false or side("or-eval", true)))
                println(str(true or false and false))
                println(str(false and true or true))
                println(str(not false and false))
                println(str(not (false and false)))
                println(str((1 is Int) and (2 is Int)))
            }
            """
        )
        expected = "\n".join(
            [
                "true",   # true and true
                "false",  # true and false
                "false",  # false and true
                "false",  # false or false
                "true",   # false or true
                "false",  # not true
                "true",   # not false
                "true",   # not (1 > 2)
                "false",  # false and side(...) -- side not called
                "true",   # true or side(...) -- side not called
                "and-eval",
                "true",
                "or-eval",
                "true",
                "true",   # true or false and false
                "true",   # false and true or true
                "false",  # (not false) and false
                "true",   # not (false and false)
                "true",   # (1 is Int) and (2 is Int)
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)


# ---------------------------------------------------------------------------
# do ... while / until
# ---------------------------------------------------------------------------


class DoWhileTests(unittest.TestCase):
    def test_do_while_ast(self) -> None:
        items = body_items("do {\n    step()\n} while keep_going")
        self.assertEqual(len(items), 1)
        node = items[0]
        self.assertIsInstance(node, ast.DoWhileExpr)
        self.assertFalse(node.until)
        self.assertIsInstance(node.body, ast.Block)
        self.assertEqual(len(node.body.items), 1)
        self.assertIsInstance(node.cond, ast.Var)
        self.assertEqual(node.cond.name, "keep_going")

    def test_do_until_ast(self) -> None:
        node = expr("do {\n    step()\n} until done()")
        self.assertIsInstance(node, ast.DoWhileExpr)
        self.assertTrue(node.until)
        self.assertIsInstance(node.cond, ast.Call)

    def test_do_while_condition_may_start_on_the_next_line(self) -> None:
        items = body_items(
            "do {\n    step()\n}\nwhile keep_going"
        )
        self.assertIsInstance(items[0], ast.DoWhileExpr)
        self.assertFalse(items[0].until)
        items = body_items(
            "do {\n    step()\n}\nuntil done()"
        )
        self.assertIsInstance(items[0], ast.DoWhileExpr)
        self.assertTrue(items[0].until)

    def test_do_while_runtime(self) -> None:
        source = program(
            """
            fn main() -> Void {
                let mut count = 0
                do {
                    count = count + 1
                } while false
                println("once " + str(count))

                let mut i = 0
                let mut total = 0
                do {
                    i = i + 1
                    total = total + i
                } while i < 5
                println("sum " + str(total))

                let mut k = 0
                do {
                    k = k + 1
                } until k >= 3
                println("until " + str(k))

                let mut seen = 0
                let mut j = 0
                do {
                    j = j + 1
                    if j % 2 == 0 {
                        continue
                    }
                    seen = seen + j
                } while j < 5
                println("odd " + str(seen))

                let mut printed = ""
                let mut m = 0
                do {
                    m = m + 1
                    if m == 2 {
                        continue
                    }
                    printed = printed + str(m)
                } until m >= 4
                println("printed " + printed)

                let mut b = 0
                do {
                    b = b + 1
                    if b == 3 {
                        break
                    }
                } while true
                println("break " + str(b))

                let mut n = 0
                do {
                    n = n + 1
                }
                while n < 3
                println("nextline " + str(n))
            }
            """
        )
        expected = "\n".join(
            [
                "once 1",     # body runs although the condition is false
                "sum 15",     # 1+2+3+4+5
                "until 3",    # stops when the condition becomes true
                "odd 9",      # continue re-tests the while condition
                "printed 134", # continue re-tests the until condition
                "break 3",    # break leaves immediately
                "nextline 3", # condition on the line after the closing brace
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_do_while_condition_must_be_bool(self) -> None:
        self.assertEqual(
            compile_codes("fn main() -> Void { do { } while 1 }"), ["E3004"]
        )
        self.assertEqual(
            compile_codes("fn main() -> Void { do { } until 1 }"), ["E3004"]
        )


# ---------------------------------------------------------------------------
# guard
# ---------------------------------------------------------------------------


class GuardTests(unittest.TestCase):
    def test_guard_ast(self) -> None:
        items = body_items("guard n > 0 else {\n    return\n}")
        self.assertEqual(len(items), 1)
        node = items[0]
        self.assertIsInstance(node, ast.GuardStmt)
        self.assertIsInstance(node.cond, ast.Binary)
        self.assertIsInstance(node.else_, ast.Block)
        self.assertIsInstance(node.else_.items[0], ast.ReturnExpr)

    def test_guard_else_must_exit(self) -> None:
        # A statement that can fall through is rejected.
        self.assertEqual(
            compile_codes(
                'fn main() -> Void {\n    guard true else {\n        println("no exit")\n    }\n}'
            ),
            ["E2019"],
        )
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    guard true else {\n        let _x = 1\n    }\n}"
            ),
            ["E2019"],
        )
        # An `if` without an `else` can fall through.
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    guard true else {\n        if true {\n            return\n        }\n    }\n}"
            ),
            ["E2019"],
        )
        # An empty else block can fall through.
        self.assertEqual(
            compile_codes("fn main() -> Void {\n    guard true else {\n    }\n}"),
            ["E2019"],
        )

    def test_guard_else_that_always_exits_is_accepted(self) -> None:
        accepted = [
            "fn main() -> Void {\n    guard true else {\n        return\n    }\n}",
            "fn main() -> Void {\n    guard true else {\n        raise CustomError(E, 1, \"x\")\n    }\n}",
            "fn main() -> Void {\n    while true {\n        guard true else {\n            break\n        }\n    }\n}",
            "fn main() -> Void {\n    while true {\n        guard true else {\n            continue\n        }\n    }\n}",
            # every branch of an if exits
            "fn main() -> Void {\n    guard true else {\n        if true {\n            return\n        } else {\n            return\n        }\n    }\n}",
            # every arm of a match exits
            "fn main() -> Void {\n    let n = 1\n    guard true else {\n        match n {\n            0 => return\n            _ => return\n        }\n    }\n}",
        ]
        for source in accepted:
            with self.subTest(source=source):
                self.assertNotIn("E2019", compile_codes(source))

    def test_guard_condition_must_be_bool(self) -> None:
        self.assertEqual(
            compile_codes("fn main() -> Void {\n    guard 1 else {\n        return\n    }\n}"),
            ["E3004"],
        )

    def test_guard_runtime(self) -> None:
        source = program(
            """
            fn check(n: Int) -> Str {
                guard n > 0 else {
                    return "non-positive"
                }
                "positive"
            }

            fn need_positive(n: Int) -> Int {
                guard n > 0 else {
                    raise CustomError(E, 42, "not positive")
                }
                n * 10
            }

            fn classify(n: Int) -> Int {
                guard n >= 0 else {
                    if n == -1 {
                        return 0
                    } else {
                        return 1
                    }
                }
                n
            }

            fn main() -> Void {
                println(check(5))
                println(check(0))

                let mut i = 0
                let mut last = -1
                loop {
                    i = i + 1
                    guard i < 4 else {
                        break
                    }
                    last = i
                }
                println("break " + str(i) + " " + str(last))

                let mut total = 0
                let mut n = 0
                while n < 5 {
                    n = n + 1
                    guard n % 2 == 1 else {
                        continue
                    }
                    total = total + n
                }
                println("odd " + str(total))

                println("classify " + str(classify(-1)) + " " + str(classify(-2)) + " " + str(classify(7)))

                println(str(need_positive(2)))
                try {
                    println(str(need_positive(-1)))
                } except CustomError(E, 42) as err {
                    println("caught " + err.message)
                }
            }
            """
        )
        expected = "\n".join(
            [
                "positive",
                "non-positive",
                "break 4 3",
                "odd 9",
                "classify 0 1 7",
                "20",
                "caught not positive",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)


# ---------------------------------------------------------------------------
# defer
# ---------------------------------------------------------------------------


class DeferTests(unittest.TestCase):
    def test_defer_block_ast(self) -> None:
        items = body_items('defer {\n    println("a")\n    println("b")\n}')
        self.assertEqual(len(items), 1)
        node = items[0]
        self.assertIsInstance(node, ast.DeferStmt)
        self.assertIsInstance(node.body, ast.Block)
        self.assertEqual(len(node.body.items), 2)

    def test_defer_single_expression_ast(self) -> None:
        node = expr('defer println("x")')
        self.assertIsInstance(node, ast.DeferStmt)
        self.assertIsInstance(node.body, ast.Block)
        self.assertEqual(len(node.body.items), 1)
        self.assertIsInstance(node.body.items[0], ast.Call)

    def test_defer_runs_in_lifo_order(self) -> None:
        source = program(
            """
            fn main() -> Void {
                defer {
                    println("first registered")
                }
                defer {
                    println("second registered")
                }
                defer println("third registered")
                println("body")
            }
            """
        )
        expected = "body\nthird registered\nsecond registered\nfirst registered\n"
        self.assertEqual(run_program(self, source), expected)

    def test_defer_runs_on_return(self) -> None:
        source = program(
            """
            fn work() -> Int {
                defer println("work first")
                defer println("work second")
                println("work body")
                return 42
            }

            fn early(flag: Bool) -> Str {
                defer println("early cleanup")
                if flag {
                    return "yes"
                }
                "no"
            }

            fn main() -> Void {
                println(str(work()))
                println(early(true))
                println(early(false))
            }
            """
        )
        expected = "\n".join(
            [
                "work body",
                "work second",
                "work first",
                "42",
                "early cleanup",
                "yes",
                "early cleanup",
                "no",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_defer_runs_on_break_and_continue_in_loops(self) -> None:
        source = program(
            """
            fn main() -> Void {
                for i in 0..4 {
                    defer println("iter " + str(i))
                    if i == 1 {
                        continue
                    }
                    if i == 3 {
                        break
                    }
                    println("body " + str(i))
                }
                println("after")
            }
            """
        )
        expected = "\n".join(
            [
                "body 0",
                "iter 0",
                "iter 1",
                "body 2",
                "iter 2",
                "iter 3",
                "after",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_defer_is_scoped_to_its_block(self) -> None:
        source = program(
            """
            fn main() -> Void {
                defer println("outer")
                if true {
                    defer println("inner")
                    println("inner body")
                }
                println("outer body")
            }
            """
        )
        expected = "inner body\ninner\nouter body\nouter\n"
        self.assertEqual(run_program(self, source), expected)

    def test_defer_runs_on_raise_and_with_try_except_finally(self) -> None:
        source = program(
            """
            fn risky() -> Int {
                defer println("risky cleanup")
                raise CustomError(E, 7, "boom")
            }

            fn main() -> Void {
                defer println("main cleanup")
                try {
                    println(str(risky()))
                } except CustomError(E, 7) as err {
                    println("caught " + err.message)
                } finally {
                    defer println("finally cleanup")
                    println("finally body")
                }

                try {
                    defer println("try cleanup")
                    println("try body")
                    raise CustomError(E, 1, "from try")
                } except CustomError(E, 1) as err {
                    println("caught " + err.message)
                }

                println("after")
            }
            """
        )
        expected = "\n".join(
            [
                "risky cleanup",
                "caught boom",
                "finally body",
                "finally cleanup",
                "try body",
                "try cleanup",
                "caught from try",
                "after",
                "main cleanup",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_raise_inside_defer_propagates_and_cleanup_runs_once(self) -> None:
        source = program(
            """
            fn failing_cleanup() -> Void {
                defer println("first registered")
                defer {
                    raise CustomError(E, 3, "cleanup failed")
                }
                println("failing body")
            }

            fn main() -> Void {
                try {
                    failing_cleanup()
                } except CustomError(E, 3) as err {
                    println("caught " + err.message)
                }
                println("after")
            }
            """
        )
        expected = "\n".join(
            [
                "failing body",
                "first registered",
                "caught cleanup failed",
                "after",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_return_in_defer_body_is_e2020(self) -> None:
        self.assertEqual(
            compile_codes("fn main() -> Void {\n    defer {\n        return\n    }\n}"),
            ["E2020"],
        )
        # `return` nested inside an if is still inside the defer body.
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    defer {\n        if true {\n            return\n        }\n    }\n}"
            ),
            ["E2020"],
        )

    def test_break_in_defer_body_is_e2020(self) -> None:
        # E2020 is reported, and E2006 is not stacked on top of it.
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    loop {\n        defer {\n            break\n        }\n    }\n}"
            ),
            ["E2020"],
        )

    def test_continue_in_defer_body_is_e2020(self) -> None:
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    while true {\n        defer {\n            continue\n        }\n    }\n}"
            ),
            ["E2020"],
        )

    def test_raise_is_allowed_inside_defer_body(self) -> None:
        codes = compile_codes(
            "fn main() -> Void {\n    defer {\n        raise CustomError(E, 1, \"x\")\n    }\n}"
        )
        self.assertNotIn("E2020", codes)


# ---------------------------------------------------------------------------
# finally on early exits (v0.2.3 fix)
# ---------------------------------------------------------------------------


class FinallyOnJumpTests(unittest.TestCase):
    def test_finally_runtime(self) -> None:
        source = program(
            """
            fn with_return(value: Int) -> Int {
                try {
                    return value
                } finally {
                    println("finally return")
                }
            }

            fn value_before_finally() -> Int {
                let mut value = 1
                try {
                    return value
                } finally {
                    value = 2
                    println("finally value " + str(value))
                }
            }

            fn with_raise() -> Int {
                try {
                    raise CustomError(E, 5, "boom")
                } finally {
                    println("finally raise")
                }
            }

            fn main() -> Void {
                println(str(with_return(7)))

                let mut i = 0
                while true {
                    i = i + 1
                    try {
                        if i == 2 {
                            break
                        }
                    } finally {
                        println("finally break " + str(i))
                    }
                }
                println("after break " + str(i))

                let mut total = 0
                for n in 0..4 {
                    try {
                        if n == 2 {
                            continue
                        }
                        if n == 3 {
                            break
                        }
                        total = total + n
                    } finally {
                        println("finally loop " + str(n))
                    }
                }
                println("total " + str(total))

                println(str(value_before_finally()))

                try {
                    println(str(with_raise()))
                } except CustomError(E, 5) as err {
                    println("caught " + err.message)
                }
            }
            """
        )
        expected = "\n".join(
            [
                "finally return",
                "7",
                "finally break 1",
                "finally break 2",
                "after break 2",
                "finally loop 0",
                "finally loop 1",
                "finally loop 2",
                "finally loop 3",
                "total 1",
                "finally value 2",
                "1",
                "finally raise",
                "caught boom",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)


# ---------------------------------------------------------------------------
# is / is not / not is / as? : syntax
# ---------------------------------------------------------------------------


class TypeTestAndCastSyntaxTests(unittest.TestCase):
    def test_is_ast(self) -> None:
        node = expr("value is Int")
        self.assertIsInstance(node, ast.TypeTest)
        self.assertIsInstance(node.value, ast.Var)
        self.assertIsInstance(node.target, ast.TypeName)
        self.assertEqual(node.target.name, "Int")
        self.assertFalse(node.negated)

    def test_is_not_and_not_is_ast(self) -> None:
        for source in ("value is not Int", "value not is Int"):
            with self.subTest(source=source):
                node = expr(source)
                self.assertIsInstance(node, ast.TypeTest)
                self.assertIsInstance(node.value, ast.Var)
                self.assertEqual(node.target.name, "Int")
                self.assertTrue(node.negated)

    def test_is_binds_tighter_than_logical_and_comparison(self) -> None:
        # `a and b is Int` groups as `a and (b is Int)`; `is` binds tighter
        # than logical operators and comparisons, looser than arithmetic.
        self.assertTrue(same_ast(expr("a and b is Int"), expr("a && (b is Int)")))
        node = expr("a and b is Int")
        self.assertIsInstance(node, ast.Binary)
        self.assertEqual(node.op, "and")
        self.assertIsInstance(node.right, ast.TypeTest)
        self.assertTrue(
            same_ast(expr("1 + 2 is Int"), expr("(1 + 2) is Int"))
        )
        self.assertTrue(
            same_ast(expr("a is Int == true"), expr("(a is Int) == true"))
        )

    def test_parenthesised_not_of_is_test(self) -> None:
        node = expr("not (value is Int)")
        self.assertIsInstance(node, ast.Unary)
        self.assertEqual(node.op, "not")
        self.assertIsInstance(node.operand, ast.TypeTest)
        self.assertFalse(node.operand.negated)

    def test_is_optional_target_ast(self) -> None:
        node = expr("value is Int?")
        self.assertIsInstance(node, ast.TypeTest)
        self.assertIsInstance(node.target, ast.TypeOptional)
        self.assertIsInstance(node.target.inner, ast.TypeName)
        self.assertEqual(node.target.inner.name, "Int")

    def test_is_array_and_tuple_targets_ast(self) -> None:
        array_node = expr("value is [Int]")
        self.assertIsInstance(array_node.target, ast.TypeArray)
        tuple_node = expr('value is (Int, Str)')
        self.assertIsInstance(tuple_node.target, ast.TypeTuple)
        self.assertEqual(len(tuple_node.target.items), 2)

    def test_as_safe_cast_ast(self) -> None:
        safe_node = expr("value as? Int")
        self.assertIsInstance(safe_node, ast.Cast)
        self.assertTrue(safe_node.safe)
        self.assertEqual(safe_node.target.name, "Int")
        normal_node = expr("value as Int")
        self.assertIsInstance(normal_node, ast.Cast)
        self.assertFalse(normal_node.safe)

    def test_as_safe_cast_binds_tighter_than_equality(self) -> None:
        node = expr("value as? Int == nil")
        self.assertIsInstance(node, ast.Binary)
        self.assertEqual(node.op, "==")
        self.assertIsInstance(node.left, ast.Cast)
        self.assertTrue(node.left.safe)


# ---------------------------------------------------------------------------
# is / as? : runtime semantics
# ---------------------------------------------------------------------------


class IsRuntimeTests(unittest.TestCase):
    def test_runtime_type_checks(self) -> None:
        declarations = program(
            """
            class Animal {
                let name: Str
                fn init(name: Str) -> Void {
                    self.name = name
                }
            }

            class Dog(Animal) {
                fn init(name: Str) -> Void {
                    super.init(name)
                }
            }

            struct Point {
                x: Int,
                y: Int,
            }

            enum Shape {
                Circle(Int),
                Empty,
            }
            """
        )
        prefix = program(
            """
            fn main() -> Void {
                let number = 1
                let ratio = 1.5
                let flag = true
                let text = "hi"
                let anything: Any = 7
                let animal = Animal("cat")
                let dog = Dog("rex")
                let point = Point { x: 1, y: 2 }
                let shape = Shape::Circle(3)
                let numbers = [1, 2, 3]
                let words = ["a", "b"]
                let empty: [Int] = []
                let one: Any = 1
                let two: Any = "two"
                let mixed_values: [Any] = [one, two]
                let mixed: Any = mixed_values
                let pair: Any = (1, "one")
                let wrong_pair: Any = (1, 2)
                let some: Int? = 5
                let none: Int? = nil
                let err = CustomError(E, 5, "boom")
                let code: Any = 'A'
                let big: Any = 7L
            """
        )
        checks = [
            ("int", "number is Int", True),
            ("int-as-str", "number is Str", False),
            ("int-as-bool", "number is Bool", False),
            ("float", "ratio is Float", True),
            ("float-as-int", "ratio is Int", False),
            ("bool", "flag is Bool", True),
            ("bool-as-int", "flag is Int", False),
            ("str", "text is Str", True),
            ("str-as-int", "text is Int", False),
            ("any-int", "anything is Int", True),
            ("any-any", "anything is Any", True),
            ("dog-dog", "dog is Dog", True),
            ("dog-animal", "dog is Animal", True),
            ("animal-dog", "animal is Dog", False),
            ("animal-animal", "animal is Animal", True),
            ("struct", "point is Point", True),
            ("struct-as-int", "point is Int", False),
            ("enum", "shape is Shape", True),
            ("enum-as-struct", "shape is Point", False),
            ("array", "numbers is [Int]", True),
            ("array-as-str", "numbers is [Str]", False),
            ("str-array-as-int", "words is [Int]", False),
            ("empty-array", "empty is [Int]", True),
            ("empty-as-str", "empty is [Str]", True),
            ("mixed-array", "mixed is [Int]", False),
            ("tuple", "pair is (Int, Str)", True),
            ("tuple-swapped", "pair is (Str, Int)", False),
            ("tuple-wrong", "wrong_pair is (Int, Str)", False),
            ("some-opt", "some is Int?", True),
            ("some-int", "some is Int", True),
            ("none-opt", "none is Int?", True),
            ("none-int", "none is Int", False),
            ("none-stropt", "none is Str?", True),
            ("none-any", "none is Any", True),
            ("error", "err is Error", True),
            ("int-as-error", "number is Error", False),
            ("char-int", "code is Int", True),
            ("long-int", "big is Int", True),
            ("neg-is", "numbers is not [Int]", False),
            ("neg-not-is", "text not is Int", True),
            ("neg-paren", "not (text is Int)", True),
        ]
        body = "".join(
            '    println("%s " + str(%s))\n' % (label, expression)
            for label, expression, _expected in checks
        )
        source = declarations + "\n" + prefix + body + "}\n"
        expected = "".join(
            "%s %s\n" % (label, "true" if value else "false")
            for label, _expression, value in checks
        )
        self.assertEqual(run_program(self, source), expected)

    def test_as_safe_cast_runtime(self) -> None:
        source = program(
            """
            fn main() -> Void {
                let boxed: Any = 42
                let as_int: Int? = boxed as? Int
                println("int " + str(as_int!))
                println("int-nil " + str(as_int == nil))

                let as_str: Str? = boxed as? Str
                println("str-nil " + str(as_str == nil))

                let text: Any = "hello"
                let text_opt: Str? = text as? Str
                println("text " + text_opt!)

                // no numeric conversion: Int does not become Float and vice versa
                let float_box: Any = 1.0
                let int_from_float: Int? = float_box as? Int
                println("float-nil " + str(int_from_float == nil))
                let int_to_float: Float? = boxed as? Float
                println("num-nil " + str(int_to_float == nil))

                match boxed as? Str {
                    nil => println("match-str nil")
                    value => println("match-str " + value!)
                }
                match boxed as? Int {
                    nil => println("match-int nil")
                    value => println("match-int " + str(value!))
                }
            }
            """
        )
        expected = "\n".join(
            [
                "int 42",
                "int-nil false",
                "str-nil true",
                "text hello",
                "float-nil true",
                "num-nil true",
                "match-str nil",
                "match-int 42",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)

    def test_generic_erasure_for_is_and_as_safe_cast(self) -> None:
        source = program(
            """
            struct Box[T] {
                value: T,
            }

            fn kind[T](value: T) -> Str {
                if value is Int {
                    "int"
                } else if value is Str {
                    "str"
                } else {
                    "other"
                }
            }

            fn main() -> Void {
                let boxed_int: Any = Box[Int] { value: 1 }
                let boxed_str: Any = Box[Str] { value: "s" }
                // generic arguments are erased: only the base struct name is compared
                println(str(boxed_int is Box[Int]))
                println(str(boxed_int is Box[Str]))
                println(str(boxed_str is Box[Str]))
                // type-parameter erasure: the runtime value decides, not T
                println(kind[Int](1))
                println(kind[Str]("s"))
                println(kind[Any](boxed_int))
                println(kind[Float](1.5))
                let any_value: Any = 5
                let casted: Int? = any_value as? Int
                println(str(casted!))
            }
            """
        )
        expected = "\n".join(
            ["true", "true", "true", "int", "str", "other", "other", "5"]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)


class TypeTestDiagnosticTests(unittest.TestCase):
    def _is_codes(self, type_spelling: str) -> list[str]:
        return compile_codes(
            "fn main() -> Void {\n"
            "    let value = 1\n"
            "    println(str(value is %s))\n"
            "}\n" % type_spelling
        )

    def test_unsupported_is_targets_report_e3028(self) -> None:
        for target in ("Char", "Long", "Void", "Int::Signed", "fn(Int) -> Int"):
            with self.subTest(target=target):
                self.assertEqual(self._is_codes(target), ["E3028"])

    def test_type_parameter_target_reports_e3028(self) -> None:
        codes = compile_codes(
            "export fn check[T](value: T) -> Bool {\n"
            "    value is T\n"
            "}\n"
        )
        self.assertEqual(codes, ["E3028"])

    def test_optional_target_is_allowed_for_is_but_not_for_as_safe_cast(self) -> None:
        is_codes = compile_codes(
            "fn main() -> Void {\n"
            "    let value: Int? = nil\n"
            "    println(str(value is Int?))\n"
            "}\n"
        )
        self.assertNotIn("E3028", is_codes)

        as_codes = compile_codes(
            "fn main() -> Void {\n"
            "    let value: Any = 1\n"
            "    let casted = value as? Int?\n"
            "    println(str(casted == nil))\n"
            "}\n"
        )
        self.assertIn("E3028", as_codes)

    def test_supported_targets_do_not_report_e3028(self) -> None:
        source = program(
            """
            class Animal {
                let name: Str
                fn init(name: Str) -> Void {
                    self.name = name
                }
            }

            struct Point {
                x: Int,
                y: Int,
            }

            enum Shape {
                Circle(Int),
                Empty,
            }

            fn main() -> Void {
                let value = 1
                println(str(value is Int))
                println(str(value is Any))
                println(str(1.5 is Float))
                println(str(true is Bool))
                println(str("s" is Str))
                let err = CustomError(E, 1, "m")
                println(str(err is Error))
                let animal = Animal("a")
                println(str(animal is Animal))
                let point = Point { x: 1, y: 2 }
                println(str(point is Point))
                let shape = Shape::Empty
                println(str(shape is Shape))
                let array = [1, 2]
                println(str(array is [Int]))
                let pair: Any = (1, "one")
                println(str(pair is (Int, Str)))
                let optional: Int? = nil
                println(str(optional is Int?))
                let casted: Int? = value as? Int
                println(str(casted!))
            }
            """
        )
        self.assertEqual(compile_codes(source), [])


# ---------------------------------------------------------------------------
# Destructuring and tuple field access
# ---------------------------------------------------------------------------


class DestructureSyntaxTests(unittest.TestCase):
    def test_tuple_let_ast(self) -> None:
        stmt = body_items("let (a, b) = pair")[0]
        self.assertIsInstance(stmt, ast.DestructureStmt)
        self.assertIsInstance(stmt.pattern, ast.TuplePat)
        self.assertEqual(
            [item.name for item in stmt.pattern.items], ["a", "b"]
        )
        self.assertTrue(all(isinstance(item, ast.BindingPat) for item in stmt.pattern.items))
        self.assertIsInstance(stmt.init, ast.Var)
        self.assertEqual(stmt.init.name, "pair")
        self.assertIsNone(stmt.type)
        self.assertFalse(stmt.mutable)

    def test_nested_tuple_pattern_ast(self) -> None:
        stmt = body_items("let (a, (b, c)) = nested")[0]
        self.assertIsInstance(stmt.pattern, ast.TuplePat)
        first, second = stmt.pattern.items
        self.assertIsInstance(first, ast.BindingPat)
        self.assertEqual(first.name, "a")
        self.assertIsInstance(second, ast.TuplePat)
        self.assertEqual([item.name for item in second.items], ["b", "c"])

    def test_wildcard_in_tuple_pattern_ast(self) -> None:
        stmt = body_items("let (first, _) = pair")[0]
        first, second = stmt.pattern.items
        self.assertIsInstance(first, ast.BindingPat)
        self.assertTrue(is_wildcard(second))

    def test_struct_pattern_ast(self) -> None:
        stmt = body_items("let Point { x, y } = p")[0]
        self.assertIsInstance(stmt.pattern, ast.StructPat)
        self.assertEqual(stmt.pattern.type_name, "Point")
        self.assertEqual([field.name for field in stmt.pattern.fields], ["x", "y"])
        for field in stmt.pattern.fields:
            self.assertIsInstance(field.pattern, ast.BindingPat)
            self.assertEqual(field.pattern.name, field.name)

    def test_struct_pattern_rename_and_wildcard_ast(self) -> None:
        stmt = body_items("let Point { x: a, y: _ } = p")[0]
        self.assertIsInstance(stmt.pattern, ast.StructPat)
        renamed, ignored = stmt.pattern.fields
        self.assertEqual(renamed.name, "x")
        self.assertIsInstance(renamed.pattern, ast.BindingPat)
        self.assertEqual(renamed.pattern.name, "a")
        self.assertEqual(ignored.name, "y")
        self.assertTrue(is_wildcard(ignored.pattern))

    def test_qualified_struct_pattern_ast(self) -> None:
        stmt = body_items("let util::Point { x, y } = p")[0]
        self.assertIsInstance(stmt.pattern, ast.StructPat)
        self.assertEqual(stmt.pattern.type_name, "util::Point")
        self.assertEqual([field.name for field in stmt.pattern.fields], ["x", "y"])

    def test_mut_destructure_ast(self) -> None:
        stmt = body_items("let mut (a, b) = pair")[0]
        self.assertIsInstance(stmt, ast.DestructureStmt)
        self.assertTrue(stmt.mutable)
        self.assertIsInstance(stmt.pattern, ast.TuplePat)

    def test_annotated_destructure_ast(self) -> None:
        stmt = body_items("let (a, b): (Int, Str) = pair")[0]
        self.assertIsInstance(stmt, ast.DestructureStmt)
        self.assertIsInstance(stmt.type, ast.TypeTuple)
        self.assertEqual(
            [item.name for item in stmt.type.items], ["Int", "Str"]
        )

    def test_for_tuple_pattern_ast(self) -> None:
        items = body_items(
            "for (a, b) in pairs {\n        println(str(a))\n    }"
        )
        self.assertEqual(len(items), 1)
        loop = items[0]
        self.assertIsInstance(loop, ast.ForExpr)
        self.assertIsInstance(loop.pattern, ast.TuplePat)
        self.assertEqual([item.name for item in loop.pattern.items], ["a", "b"])

    def test_for_struct_pattern_ast(self) -> None:
        items = body_items(
            "for Point { x, y } in points {\n        println(str(x + y))\n    }"
        )
        loop = items[0]
        self.assertIsInstance(loop, ast.ForExpr)
        self.assertIsInstance(loop.pattern, ast.StructPat)
        self.assertEqual(loop.pattern.type_name, "Point")
        self.assertEqual([field.name for field in loop.pattern.fields], ["x", "y"])

    def test_tuple_field_ast(self) -> None:
        node = expr("pair.0")
        self.assertIsInstance(node, ast.FieldAccess)
        self.assertEqual(node.name, "0")
        self.assertIsInstance(node.obj, ast.Var)
        node = expr("pair.1")
        self.assertIsInstance(node, ast.FieldAccess)
        self.assertEqual(node.name, "1")
        # A tuple literal can be indexed directly as well.
        node = expr("(7, 8).1")
        self.assertIsInstance(node, ast.FieldAccess)
        self.assertEqual(node.name, "1")
        self.assertIsInstance(node.obj, ast.TupleLit)


class DestructureRuntimeTests(unittest.TestCase):
    def test_destructuring_and_tuple_field_access(self) -> None:
        source = program(
            """
            struct Point {
                x: Int,
                y: Int,
            }

            fn main() -> Void {
                let (a, b) = (3, "three")
                println(str(a) + " " + b)

                let (number, (word, flag)) = (1, ("one", true))
                println(str(number) + " " + word + " " + str(flag))

                let (first, _) = (7, 8)
                println(str(first))

                let (labelled, label): (Int, Str) = (9, "nine")
                println(str(labelled) + " " + label)

                let point = Point { x: 5, y: 6 }
                let Point { x, y } = point
                println(str(x + y))

                let Point { x: px, y: py } = point
                println(str(px) + "," + str(py))

                let Point { x: kept, y: _ } = point
                println(str(kept))

                let mut (left, right) = (1, 2)
                left = 10
                right = 20
                println(str(left + right))

                let pairs = [(1, "one"), (2, "two")]
                for (n, name) in pairs {
                    println(name + ":" + str(n))
                }

                let points = [Point { x: 3, y: 4 }, Point { x: 7, y: 8 }]
                for Point { x: sx, y: sy } in points {
                    println(str(sx + sy))
                }

                let pair = (42, "answer")
                println(str(pair.0))
                println(pair.1)
                println(str((7, 8).1))
                let nested = ((1, 2), 3)
                println(str(nested.0.1))
            }
            """
        )
        expected = "\n".join(
            [
                "3 three",
                "1 one true",
                "7",
                "9 nine",
                "11",
                "5,6",
                "5",
                "30",
                "one:1",
                "two:2",
                "7",
                "15",
                "42",
                "answer",
                "8",
                "2",
            ]
        ) + "\n"
        self.assertEqual(run_program(self, source), expected)


class DestructureDiagnosticTests(unittest.TestCase):
    def test_tuple_destructure_type_mismatch_is_e3024(self) -> None:
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    let (a, b) = 5\n    println(str(a + b))\n}"
            ),
            ["E3024"],
        )
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    let (a, b) = (1, 2, 3)\n    println(str(a + b))\n}"
            ),
            ["E3024"],
        )

    def test_for_element_that_is_not_a_tuple_is_e3024(self) -> None:
        codes = compile_codes(
            "fn main() -> Void {\n    for (a, b) in [1, 2, 3] {\n        println(str(a))\n    }\n}"
        )
        self.assertIn("E3024", codes)

    def test_struct_pattern_for_another_struct_is_e3024(self) -> None:
        codes = compile_codes(
            "struct Point {\n    x: Int,\n    y: Int,\n}\n"
            "struct Other {\n    x: Int,\n}\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Other { x } = p\n"
            "    println(str(x))\n"
            "}\n"
        )
        self.assertEqual(codes, ["E3024"])

    def test_unknown_field_in_struct_destructuring_is_e2009(self) -> None:
        codes = compile_codes(
            "struct Point {\n    x: Int,\n    y: Int,\n}\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Point { x, z } = p\n"
            "    println(str(x))\n"
            "}\n"
        )
        self.assertIn("E2009", codes)

    def test_duplicate_field_in_struct_destructuring_is_e2011(self) -> None:
        codes = compile_codes(
            "struct Point {\n    x: Int,\n    y: Int,\n}\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Point { x, x: y } = p\n"
            "    println(str(x) + str(y))\n"
            "}\n"
        )
        self.assertIn("E2011", codes)

    def test_assigning_to_destructured_immutable_binding_is_e2005(self) -> None:
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n"
                "    let (a, b) = (1, 2)\n"
                "    a = 5\n"
                "    println(str(a + b))\n"
                "}\n"
            ),
            ["E2005"],
        )
        self.assertEqual(
            compile_codes(
                "struct Point {\n    x: Int,\n    y: Int,\n}\n"
                "fn main() -> Void {\n"
                "    let p = Point { x: 1, y: 2 }\n"
                "    let Point { x, y } = p\n"
                "    x = 3\n"
                "    println(str(x) + str(y))\n"
                "}\n"
            ),
            ["E2005"],
        )

    def test_mutable_destructure_bindings_are_assignable(self) -> None:
        codes = compile_codes(
            "fn main() -> Void {\n"
            "    let mut (a, b) = (1, 2)\n"
            "    a = 3\n"
            "    println(str(a + b))\n"
            "}\n"
        )
        self.assertEqual(codes, [])

    def test_tuple_index_out_of_range_is_e3029(self) -> None:
        self.assertEqual(
            compile_codes(
                'fn main() -> Void {\n    let pair = (1, "two")\n    println(str(pair.2))\n}'
            ),
            ["E3029"],
        )
        self.assertEqual(
            compile_codes(
                'fn main() -> Void {\n    let nested = ((1, 2), 3)\n    println(str(nested.2))\n}'
            ),
            ["E3029"],
        )

    def test_non_numeric_field_on_tuple_is_e2009(self) -> None:
        self.assertEqual(
            compile_codes(
                "fn main() -> Void {\n    let pair = (1, 2)\n    println(str(pair.first))\n}"
            ),
            ["E2009"],
        )

    def test_numeric_field_on_struct_is_e2009(self) -> None:
        self.assertEqual(
            compile_codes(
                "struct Point {\n    x: Int,\n    y: Int,\n}\n"
                "fn main() -> Void {\n"
                "    let p = Point { x: 1, y: 2 }\n"
                "    println(str(p.0))\n"
                "}\n"
            ),
            ["E2009"],
        )


if __name__ == "__main__":
    unittest.main()

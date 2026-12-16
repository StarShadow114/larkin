"""End-to-end tests for the Larkin v0.2.3 syntax additions.

Every program is compiled and executed through the real CLI in a throw-away
temporary project.  Successful programs are checked against their exact stdout;
error programs are checked for the documented diagnostic code and title.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.integration import util


class V023Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self._counter = 0

    def project(
        self, main: str, *, files: dict[str, str] | None = None, name: str | None = None
    ) -> Path:
        self._counter += 1
        project_name = name or "p%d" % self._counter
        root = self.base / project_name
        util.write_project(root, main, name=project_name, files=files)
        return root

    def assert_program(
        self, main: str, expected: str, *, files: dict[str, str] | None = None
    ) -> None:
        root = self.project(main, files=files)
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, expected)

    def assert_error(
        self,
        main: str,
        code: str,
        *title_parts: str,
        lang: str = "en",
        files: dict[str, str] | None = None,
    ):
        root = self.project(main, files=files)
        result = util.run_cli("check", str(root), "--lang", lang)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(code, result.stderr)
        for part in title_parts:
            self.assertIn(part, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result


# ---------------------------------------------------------------------------
# and / or / not
# ---------------------------------------------------------------------------


class WordOperatorIntegrationTests(V023Base):
    def test_word_operators_end_to_end(self) -> None:
        main = (
            "fn side(tag: Str, value: Bool) -> Bool {\n"
            "    println(tag)\n"
            "    value\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(true and true))\n"
            "    println(str(true and false))\n"
            "    println(str(false or true))\n"
            "    println(str(false or false))\n"
            "    println(str(not true))\n"
            "    println(str(not false))\n"
            "    println(str(not (1 > 2)))\n"
            '    println(str(false and side("and-short", true)))\n'
            '    println(str(true or side("or-short", false)))\n'
            '    println(str(true and side("and-eval", true)))\n'
            '    println(str(false or side("or-eval", false)))\n'
            "    println(str(true or false and false))\n"
            "    println(str(false and false or true))\n"
            "}\n"
        )
        expected = "\n".join(
            [
                "true",
                "false",
                "true",
                "false",
                "false",
                "true",
                "true",
                "false",  # false and side(...): side is not evaluated
                "true",   # true or side(...): side is not evaluated
                "and-eval",
                "true",
                "or-eval",
                "false",
                "true",   # true or false and false
                "true",   # false and false or true
            ]
        ) + "\n"
        self.assert_program(main, expected)


# ---------------------------------------------------------------------------
# do ... while / until
# ---------------------------------------------------------------------------


class DoWhileIntegrationTests(V023Base):
    def test_do_while_and_until_end_to_end(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    let mut count = 0\n"
            "    do {\n"
            "        count = count + 1\n"
            "    } while false\n"
            '    println("ran " + str(count))\n'
            "\n"
            "    let mut total = 0\n"
            "    let mut i = 0\n"
            "    do {\n"
            "        i = i + 1\n"
            "        total = total + i\n"
            "    } while i < 5\n"
            '    println("total " + str(total))\n'
            "\n"
            "    let mut n = 0\n"
            "    do {\n"
            "        n = n + 1\n"
            "    } until n >= 3\n"
            '    println("until " + str(n))\n'
            "\n"
            "    // continue re-tests the condition instead of restarting the body\n"
            "    let mut seen = 0\n"
            "    let mut j = 0\n"
            "    do {\n"
            "        j = j + 1\n"
            "        if j % 2 == 0 {\n"
            "            continue\n"
            "        }\n"
            "        seen = seen + j\n"
            "    } while j < 5\n"
            '    println("seen " + str(seen))\n'
            "\n"
            "    let mut k = 0\n"
            "    do {\n"
            "        k = k + 1\n"
            "        if k == 3 {\n"
            "            break\n"
            "        }\n"
            "    } while true\n"
            '    println("break " + str(k))\n'
            "\n"
            "    // the condition may be written on the line after the closing brace\n"
            "    let mut m = 0\n"
            "    do {\n"
            "        m = m + 1\n"
            "    }\n"
            "    while m < 3\n"
            '    println("nextline " + str(m))\n'
            "}\n"
        )
        expected = "\n".join(
            [
                "ran 1",
                "total 15",
                "until 3",
                "seen 9",
                "break 3",
                "nextline 3",
            ]
        ) + "\n"
        self.assert_program(main, expected)


# ---------------------------------------------------------------------------
# guard
# ---------------------------------------------------------------------------


class GuardIntegrationTests(V023Base):
    def test_guard_end_to_end(self) -> None:
        main = (
            "fn check(n: Int) -> Str {\n"
            "    guard n > 0 else {\n"
            '        println("rejected " + str(n))\n'
            '        return "negative"\n'
            "    }\n"
            '    "positive"\n'
            "}\n"
            "\n"
            "fn need_positive(n: Int) -> Int {\n"
            "    guard n > 0 else {\n"
            '        raise CustomError(E, 42, "not positive")\n'
            "    }\n"
            "    n * 10\n"
            "}\n"
            "\n"
            "fn classify(n: Int) -> Int {\n"
            "    guard n >= 0 else {\n"
            "        if n == -1 {\n"
            "            return 0\n"
            "        } else {\n"
            "            return 1\n"
            "        }\n"
            "    }\n"
            "    n\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(check(5))\n"
            "    println(check(-2))\n"
            "\n"
            "    let mut i = 0\n"
            "    let mut found = -1\n"
            "    loop {\n"
            "        i = i + 1\n"
            "        guard i < 4 else {\n"
            "            break\n"
            "        }\n"
            "        found = i\n"
            "    }\n"
            '    println("loop " + str(i) + " " + str(found))\n'
            "\n"
            "    let mut total = 0\n"
            "    let mut n = 0\n"
            "    while n < 5 {\n"
            "        n = n + 1\n"
            "        guard n % 2 == 1 else {\n"
            "            continue\n"
            "        }\n"
            "        total = total + n\n"
            "    }\n"
            '    println("odd total " + str(total))\n'
            "\n"
            '    println("classified " + str(classify(-3)))\n'
            "\n"
            "    println(str(need_positive(2)))\n"
            "    try {\n"
            "        println(str(need_positive(-1)))\n"
            "    } except CustomError(E, 42) as err {\n"
            '        println("caught " + err.message)\n'
            "    }\n"
            "}\n"
        )
        expected = "\n".join(
            [
                "positive",
                "rejected -2",
                "negative",
                "loop 4 3",
                "odd total 9",
                "classified 1",
                "20",
                "caught not positive",
            ]
        ) + "\n"
        self.assert_program(main, expected)


# ---------------------------------------------------------------------------
# defer
# ---------------------------------------------------------------------------


class DeferIntegrationTests(V023Base):
    def test_defer_lifo_and_jumps_end_to_end(self) -> None:
        main = (
            "fn work() -> Int {\n"
            '    defer println("work cleanup")\n'
            '    defer println("work second")\n'
            '    println("work body")\n'
            "    return 42\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            '    defer println("main cleanup")\n'
            "    println(str(work()))\n"
            "    for i in 0..3 {\n"
            '        defer println("iteration " + str(i))\n'
            "        if i == 1 {\n"
            "            continue\n"
            "        }\n"
            "        if i == 2 {\n"
            "            break\n"
            "        }\n"
            '        println("body " + str(i))\n'
            "    }\n"
            "    if true {\n"
            '        defer println("if cleanup")\n'
            '        println("if body")\n'
            "    }\n"
            '    println("main body done")\n'
            "}\n"
        )
        expected = "\n".join(
            [
                "work body",
                "work second",
                "work cleanup",
                "42",
                "body 0",
                "iteration 0",
                "iteration 1",
                "iteration 2",
                "if body",
                "if cleanup",
                "main body done",
                "main cleanup",
            ]
        ) + "\n"
        self.assert_program(main, expected)

    def test_defer_with_exceptions_and_finally_end_to_end(self) -> None:
        main = (
            "fn risky() -> Int {\n"
            '    defer println("risky cleanup")\n'
            '    raise CustomError(E, 7, "boom")\n'
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            '    defer println("main cleanup")\n'
            "    try {\n"
            "        println(str(risky()))\n"
            "    } except CustomError(E, 7) as err {\n"
            '        println("caught " + err.message)\n'
            "    } finally {\n"
            '        defer println("finally cleanup")\n'
            '        println("finally body")\n'
            "    }\n"
            "\n"
            "    try {\n"
            '        defer println("try cleanup")\n'
            '        println("try body")\n'
            '        raise CustomError(E, 1, "from try")\n'
            "    } except CustomError(E, 1) as err {\n"
            '        println("caught " + err.message)\n'
            "    }\n"
            "\n"
            '    println("after")\n'
            "}\n"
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
        self.assert_program(main, expected)

    def test_raise_from_defer_propagates_and_runs_remaining_cleanup_once(self) -> None:
        main = (
            "fn failing_cleanup() -> Void {\n"
            '    defer println("first registered")\n'
            "    defer {\n"
            '        raise CustomError(E, 3, "cleanup failed")\n'
            "    }\n"
            '    println("failing body")\n'
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    try {\n"
            "        failing_cleanup()\n"
            "    } except CustomError(E, 3) as err {\n"
            '        println("caught " + err.message)\n'
            "    }\n"
            '    println("after")\n'
            "}\n"
        )
        expected = "\n".join(
            [
                "failing body",
                "first registered",
                "caught cleanup failed",
                "after",
            ]
        ) + "\n"
        self.assert_program(main, expected)


# ---------------------------------------------------------------------------
# is / is not / not is and as?
# ---------------------------------------------------------------------------


class IsAsIntegrationTests(V023Base):
    def test_is_type_checks_end_to_end(self) -> None:
        main = (
            "fn kind(value: Any) -> Str {\n"
            "    if value is Int {\n"
            '        "int"\n'
            "    } else if value is Str {\n"
            '        "str"\n'
            "    } else if value is Float {\n"
            '        "float"\n'
            "    } else if value is Bool {\n"
            '        "bool"\n'
            "    } else {\n"
            '        "other"\n'
            "    }\n"
            "}\n"
            "\n"
            "class Animal {\n"
            "    let name: Str\n"
            "    fn init(name: Str) -> Void {\n"
            "        self.name = name\n"
            "    }\n"
            "}\n"
            "\n"
            "class Dog(Animal) {\n"
            "    fn init(name: Str) -> Void {\n"
            "        super.init(name)\n"
            "    }\n"
            "}\n"
            "\n"
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "enum Shape {\n"
            "    Circle(Int),\n"
            "    Empty,\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(kind(1))\n"
            '    println(kind("hi"))\n'
            "    println(kind(1.5))\n"
            "    println(kind(true))\n"
            "    println(kind([1, 2]))\n"
            "\n"
            '    let animal = Animal("cat")\n'
            '    let dog = Dog("rex")\n'
            '    println("dog-dog " + str(dog is Dog))\n'
            '    println("dog-animal " + str(dog is Animal))\n'
            '    println("animal-dog " + str(animal is Dog))\n'
            '    println("animal-animal " + str(animal is Animal))\n'
            '    println("not-animal " + str(animal is not Dog))\n'
            '    println("not-is " + str(dog not is Animal))\n'
            "\n"
            "    let point = Point { x: 1, y: 2 }\n"
            "    let shape = Shape::Circle(3)\n"
            '    println("struct " + str(point is Point))\n'
            '    println("struct-as-enum " + str(point is Shape))\n'
            '    println("enum " + str(shape is Shape))\n'
            '    println("enum-as-struct " + str(shape is Point))\n'
            "\n"
            "    let numbers: Any = [1, 2, 3]\n"
            '    let words: Any = ["a", "b"]\n'
            "    let empty: [Int] = []\n"
            "    let one: Any = 1\n"
            '    let two: Any = "two"\n'
            "    let mixed_values: [Any] = [one, two]\n"
            "    let mixed: Any = mixed_values\n"
            '    println("array-int " + str(numbers is [Int]))\n'
            '    println("array-str " + str(numbers is [Str]))\n'
            '    println("words-int " + str(words is [Int]))\n'
            '    println("empty " + str(empty is [Int]))\n'
            '    println("empty-str " + str(empty is [Str]))\n'
            '    println("mixed " + str(mixed is [Int]))\n'
            "\n"
            '    let pair: Any = (1, "one")\n'
            "    let wrong: Any = (1, 2)\n"
            '    println("tuple " + str(pair is (Int, Str)))\n'
            '    println("tuple-swap " + str(pair is (Str, Int)))\n'
            '    println("tuple-wrong " + str(wrong is (Int, Str)))\n'
            "\n"
            "    let some: Int? = 5\n"
            "    let none: Int? = nil\n"
            '    println("some " + str(some is Int?))\n'
            '    println("none " + str(none is Int?))\n'
            '    println("none-int " + str(none is Int))\n'
            '    println("none-any " + str(none is Any))\n'
            "\n"
            '    let err = CustomError(E, 5, "boom")\n'
            '    println("error " + str(err is Error))\n'
            '    println("int-error " + str(1 is Error))\n'
            "\n"
            "    let code: Any = 'A'\n"
            "    let big: Any = 7L\n"
            '    println("char-int " + str(code is Int))\n'
            '    println("long-int " + str(big is Int))\n'
            '    println("not-paren " + str(not ("abc" is Int)))\n'
            "}\n"
        )
        expected = "\n".join(
            [
                "int",
                "str",
                "float",
                "bool",
                "other",
                "dog-dog true",
                "dog-animal true",
                "animal-dog false",
                "animal-animal true",
                "not-animal true",
                "not-is false",
                "struct true",
                "struct-as-enum false",
                "enum true",
                "enum-as-struct false",
                "array-int true",
                "array-str false",
                "words-int false",
                "empty true",
                "empty-str true",
                "mixed false",
                "tuple true",
                "tuple-swap false",
                "tuple-wrong false",
                "some true",
                "none true",
                "none-int false",
                "none-any true",
                "error true",
                "int-error false",
                "char-int true",
                "long-int true",
                "not-paren true",
            ]
        ) + "\n"
        self.assert_program(main, expected)

    def test_as_safe_cast_end_to_end(self) -> None:
        main = (
            "fn describe(value: Any) -> Str {\n"
            "    let n = value as? Int\n"
            "    match n {\n"
            '        nil => "not an integer"\n'
            '        v => "integer " + str(v!)\n'
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(describe(41))\n"
            '    println(describe("41"))\n'
            "    let boxed: Any = 1\n"
            "    // no numeric conversion: an Int does not become a Float\n"
            "    println(str(boxed as? Float))\n"
            "    let casted: Int? = boxed as? Int\n"
            "    println(str(casted!))\n"
            "    println(str(casted == nil))\n"
            '    let text: Any = "hello"\n'
            "    let text_opt: Str? = text as? Str\n"
            "    println(text_opt!)\n"
            "    println(str(text_opt == nil))\n"
            "    let miss: Str? = boxed as? Str\n"
            "    println(str(miss == nil))\n"
            "    let as_float: Float? = 2.5 as? Float\n"
            "    println(str(as_float!))\n"
            "}\n"
        )
        expected = "\n".join(
            [
                "integer 41",
                "not an integer",
                "nil",
                "1",
                "false",
                "hello",
                "false",
                "true",
                "2.5",
            ]
        ) + "\n"
        self.assert_program(main, expected)

    def test_generic_erasure_end_to_end(self) -> None:
        main = (
            "struct Box[T] {\n"
            "    value: T,\n"
            "}\n"
            "\n"
            "fn kind[T](value: T) -> Str {\n"
            "    if value is Int {\n"
            '        "int"\n'
            "    } else if value is Str {\n"
            '        "str"\n'
            "    } else {\n"
            '        "other"\n'
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let boxed_int: Any = Box[Int] { value: 1 }\n"
            '    let boxed_str: Any = Box[Str] { value: "s" }\n'
            "    // type arguments are erased: only the base struct name is compared\n"
            "    println(str(boxed_int is Box[Int]))\n"
            "    println(str(boxed_int is Box[Str]))\n"
            "    println(str(boxed_str is Box[Str]))\n"
            "    // the runtime value decides, not the type parameter\n"
            "    println(kind[Int](1))\n"
            '    println(kind[Str]("s"))\n'
            "    println(kind[Any](boxed_int))\n"
            "    let value: Any = 5\n"
            "    let casted: Int? = value as? Int\n"
            "    println(str(casted!))\n"
            "}\n"
        )
        expected = "\n".join(
            ["true", "true", "true", "int", "str", "other", "5"]
        ) + "\n"
        self.assert_program(main, expected)


# ---------------------------------------------------------------------------
# Destructuring and tuple field access
# ---------------------------------------------------------------------------


class DestructureIntegrationTests(V023Base):
    def test_destructuring_and_tuple_fields_end_to_end(self) -> None:
        main = (
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            '    let (a, b) = (3, "three")\n'
            '    println(str(a) + " " + b)\n'
            "\n"
            '    let (number, (word, flag)) = (1, ("one", true))\n'
            '    println(str(number) + " " + word + " " + str(flag))\n'
            "\n"
            "    let (first, _) = (7, 8)\n"
            "    println(str(first))\n"
            "\n"
            '    let (labelled, label): (Int, Str) = (9, "nine")\n'
            '    println(str(labelled) + " " + label)\n'
            "\n"
            "    let point = Point { x: 5, y: 6 }\n"
            "    let Point { x, y } = point\n"
            "    println(str(x + y))\n"
            "\n"
            "    let Point { x: px, y: py } = point\n"
            '    println(str(px) + "," + str(py))\n'
            "\n"
            "    let Point { x: kept, y: _ } = point\n"
            "    println(str(kept))\n"
            "\n"
            "    let mut (left, right) = (1, 2)\n"
            "    left = 10\n"
            "    right = 20\n"
            "    println(str(left + right))\n"
            "\n"
            '    let pairs = [(1, "one"), (2, "two")]\n'
            "    for (n, name) in pairs {\n"
            '        println(name + ":" + str(n))\n'
            "    }\n"
            "\n"
            "    let points = [Point { x: 3, y: 4 }, Point { x: 7, y: 8 }]\n"
            "    for Point { x: sx, y: sy } in points {\n"
            "        println(str(sx + sy))\n"
            "    }\n"
            "\n"
            '    let pair = (42, "answer")\n'
            "    println(str(pair.0))\n"
            "    println(pair.1)\n"
            "    println(str((7, 8).1))\n"
            "}\n"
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
            ]
        ) + "\n"
        self.assert_program(main, expected)

    def test_module_qualified_struct_destructuring(self) -> None:
        main = (
            "import util\n"
            "\n"
            "fn main() -> Void {\n"
            "    let p = util::make(2, 3)\n"
            "    let util::Point { x, y } = p\n"
            "    println(str(x + y))\n"
            "    let util::Point { x: px, y: _ } = p\n"
            "    println(str(px))\n"
            "}\n"
        )
        util_module = (
            "export struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "export fn make(x: Int, y: Int) -> Point {\n"
            "    Point { x: x, y: y }\n"
            "}\n"
        )
        self.assert_program(main, "5\n2\n", files={"src/util.lk": util_module})


# ---------------------------------------------------------------------------
# finally on early exits
# ---------------------------------------------------------------------------


class FinallyIntegrationTests(V023Base):
    def test_finally_runs_on_return_break_continue_end_to_end(self) -> None:
        main = (
            "fn pick(n: Int) -> Int {\n"
            "    try {\n"
            "        if n < 0 {\n"
            "            return -1\n"
            "        }\n"
            "        n * 2\n"
            "    } finally {\n"
            '        println("cleanup")\n'
            "    }\n"
            "}\n"
            "\n"
            "fn value_before_finally() -> Int {\n"
            "    let mut value = 1\n"
            "    try {\n"
            "        return value\n"
            "    } finally {\n"
            "        value = 2\n"
            '        println("value " + str(value))\n'
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(pick(5)))\n"
            "    println(str(pick(-1)))\n"
            "\n"
            "    let mut i = 0\n"
            "    while true {\n"
            "        i = i + 1\n"
            "        try {\n"
            "            if i == 2 {\n"
            "                break\n"
            "            }\n"
            "        } finally {\n"
            '            println("break finally " + str(i))\n'
            "        }\n"
            "    }\n"
            '    println("after break " + str(i))\n'
            "\n"
            "    let mut total = 0\n"
            "    for n in 0..4 {\n"
            "        try {\n"
            "            if n == 2 {\n"
            "                continue\n"
            "            }\n"
            "            if n == 3 {\n"
            "                break\n"
            "            }\n"
            "            total = total + n\n"
            "        } finally {\n"
            '            println("loop finally " + str(n))\n'
            "        }\n"
            "    }\n"
            '    println("total " + str(total))\n'
            "\n"
            "    println(str(value_before_finally()))\n"
            "}\n"
        )
        expected = "\n".join(
            [
                "cleanup",
                "10",
                "cleanup",
                "-1",
                "break finally 1",
                "break finally 2",
                "after break 2",
                "loop finally 0",
                "loop finally 1",
                "loop finally 2",
                "loop finally 3",
                "total 1",
                "value 2",
                "1",
            ]
        ) + "\n"
        self.assert_program(main, expected)

    def test_try_except_followed_by_statement(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    try {\n"
            '        raise CustomError(E, 1, "x")\n'
            "    } except CustomError(E, 1) as err {\n"
            '        println("caught " + err.message)\n'
            "    }\n"
            '    println("after")\n'
            "}\n"
        )
        self.assert_program(main, "caught x\nafter\n")


# ---------------------------------------------------------------------------
# Diagnostics for the new syntax
# ---------------------------------------------------------------------------


class NewDiagnosticIntegrationTests(V023Base):
    def test_e2019_guard_else_must_exit(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    guard true else {\n"
            '        println("no exit")\n'
            "    }\n"
            "}\n"
        )
        self.assert_error(main, "E2019", "guard", "else block must exit")

    def test_e2020_defer_body_return(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    defer {\n"
            "        return\n"
            "    }\n"
            "}\n"
        )
        self.assert_error(main, "E2020", "body cannot use `return`")

    def test_e2020_defer_body_break_does_not_stack_e2006(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    loop {\n"
            "        defer {\n"
            "            break\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        result = self.assert_error(main, "E2020", "body cannot use `break`")
        self.assertNotIn("E2006", result.stderr)

    def test_e2020_defer_body_continue_does_not_stack_e2007(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    while true {\n"
            "        defer {\n"
            "            continue\n"
            "        }\n"
            "    }\n"
            "}\n"
        )
        result = self.assert_error(main, "E2020", "body cannot use `continue`")
        self.assertNotIn("E2007", result.stderr)

    def test_e3028_unsupported_is_targets(self) -> None:
        targets = ["Char", "Long", "Void", "Int::Signed", "fn(Int) -> Int"]
        for target in targets:
            with self.subTest(target=target):
                main = (
                    "fn main() -> Void {\n"
                    "    let value = 1\n"
                    "    println(str(value is %s))\n"
                    "}\n" % target
                )
                self.assert_error(
                    main,
                    "E3028",
                    "Runtime type test is not supported for `%s`" % target,
                )

    def test_e3028_type_parameter_target(self) -> None:
        main = (
            "export fn check[T](value: T) -> Bool {\n"
            "    value is T\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(check[Int](1)))\n"
            "}\n"
        )
        self.assert_error(
            main, "E3028", "Runtime type test is not supported for `T`"
        )

    def test_e3028_optional_target_of_as_safe_cast(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    let value: Any = 1\n"
            "    let casted = value as? Int?\n"
            "    println(str(casted == nil))\n"
            "}\n"
        )
        self.assert_error(
            main, "E3028", "Runtime type test is not supported for `Int?`"
        )

    def test_e3029_tuple_index_out_of_range(self) -> None:
        main = (
            "fn main() -> Void {\n"
            '    let pair = (1, "two")\n'
            "    println(str(pair.2))\n"
            "}\n"
        )
        self.assert_error(
            main,
            "E3029",
            "Tuple index `2` is out of range for `(Int, Str)`",
        )

    def test_e3024_destructuring_type_mismatch(self) -> None:
        self.assert_error(
            "fn main() -> Void {\n"
            "    let (a, b) = 5\n"
            "    println(str(a + b))\n"
            "}\n",
            "E3024",
            "Pattern type mismatch",
        )
        self.assert_error(
            "fn main() -> Void {\n"
            "    for (a, b) in [1, 2, 3] {\n"
            "        println(str(a))\n"
            "    }\n"
            "}\n",
            "E3024",
            "Pattern type mismatch",
        )

    def test_e2009_unknown_destructuring_field(self) -> None:
        main = (
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Point { x, z } = p\n"
            "    println(str(x))\n"
            "}\n"
        )
        self.assert_error(main, "E2009", "Unknown field `z`")

    def test_e2011_duplicate_destructuring_field(self) -> None:
        main = (
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Point { x, x: y } = p\n"
            "    println(str(x) + str(y))\n"
            "}\n"
        )
        self.assert_error(main, "E2011", "Duplicate field `x`")

    def test_e2005_immutable_destructuring_binding(self) -> None:
        main = (
            "fn main() -> Void {\n"
            "    let (a, b) = (1, 2)\n"
            "    a = 5\n"
            "    println(str(a + b))\n"
            "}\n"
        )
        self.assert_error(
            main, "E2005", "Cannot assign to immutable binding `a`"
        )

    def test_new_codes_have_chinese_diagnostics(self) -> None:
        cases = [
            (
                "E2019",
                "fn main() -> Void {\n"
                "    guard true else {\n"
                '        println("no exit")\n'
                "    }\n"
                "}\n",
            ),
            (
                "E2020",
                "fn main() -> Void {\n"
                "    defer {\n"
                "        return\n"
                "    }\n"
                "}\n",
            ),
            (
                "E3028",
                "fn main() -> Void {\n"
                "    let value = 1\n"
                "    println(str(value is Char))\n"
                "}\n",
            ),
            (
                "E3029",
                "fn main() -> Void {\n"
                '    let pair = (1, "two")\n'
                "    println(str(pair.2))\n"
                "}\n",
            ),
        ]
        for code, main in cases:
            with self.subTest(code=code):
                result = self.assert_error(main, code, lang="zh")
                self.assertTrue(
                    any(
                        "\u4e00" <= character <= "\u9fff"
                        for character in result.stderr
                    ),
                    "expected CJK characters in Chinese diagnostics:\n"
                    + result.stderr,
                )


# ---------------------------------------------------------------------------
# Formatter and AST tools on the new syntax
# ---------------------------------------------------------------------------


class NewSyntaxToolingTests(V023Base):
    MISFORMATTED = (
        "fn main() ->Void{\n"
        'defer println("cleanup")\n'
        "let mut i=0\n"
        "do{i=i+1}while i<2\n"
        "let any_value: Any=5\n"
        "let ok=true and not false\n"
        "let (a,b)=(i,2)\n"
        "if (any_value is Int) and ok{\n"
        "let casted: Int?=any_value as? Int\n"
        "println(str(casted!))\n"
        "}\n"
        "println(str(a+b))\n"
        "}\n"
    )

    def test_fmt_preserves_new_syntax(self) -> None:
        root = self.project(self.MISFORMATTED)
        check = util.run_cli("fmt", ".", "--check", cwd=root)
        self.assertEqual(check.returncode, 1)
        self.assertIn("would reformat", check.stderr)

        formatted = util.run_cli("fmt", ".", cwd=root)
        self.assertEqual(formatted.returncode, 0, formatted.stderr)

        recheck = util.run_cli("fmt", ".", "--check", cwd=root)
        self.assertEqual(recheck.returncode, 0, recheck.stderr)
        self.assertIn("format check passed", recheck.stdout)

        # Formatting must not change the program's meaning.
        run = util.run_cli("run", ".", cwd=root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "5\n4\ncleanup\n")

    def test_dump_tokens_and_dump_ast_handle_new_syntax(self) -> None:
        source = self.base / "v023_syntax.lk"
        source.write_text(
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let mut i = 0\n"
            "    do {\n"
            "        i = i + 1\n"
            "    } while i < 3\n"
            "    guard i > 0 else {\n"
            "        return\n"
            "    }\n"
            '    defer println("done")\n'
            "    let (a, b) = (i, 2)\n"
            "    let (c, (d, _)) = (1, (2, 3))\n"
            "    let p = Point { x: 1, y: 2 }\n"
            "    let Point { x, y } = p\n"
            "    let ok = true and not false\n"
            "    let any_value: Any = i\n"
            "    let test = any_value is Int\n"
            "    let casted: Int? = any_value as? Int\n"
            "    let pair = (1, 2)\n"
            "    println(str(pair.0 + pair.1))\n"
            "    println(str(a + b + c + d + x + y + i + pair.1))\n"
            "    println(str(ok) + str(test) + str(casted!))\n"
            "}\n",
            encoding="utf-8",
        )

        tokens = util.run_cli("dump-tokens", str(source))
        self.assertEqual(tokens.returncode, 0, tokens.stderr)
        self.assertIn("KIND", tokens.stdout)
        for keyword in ("guard", "defer", "do", "while", "is", "as"):
            self.assertIn(keyword, tokens.stdout)
        self.assertNotIn("Traceback", tokens.stderr)

        tree = util.run_cli("dump-ast", str(source))
        self.assertEqual(tree.returncode, 0, tree.stderr)
        data = json.loads(tree.stdout)
        self.assertIsInstance(data, dict)
        self.assertIn("decls", data)
        self.assertNotIn("Traceback", tree.stderr)


if __name__ == "__main__":
    unittest.main()

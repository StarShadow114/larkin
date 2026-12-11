"""End-to-end tests for language extensions added after the initial drop.

Covers generic impl blocks, generic methods (explicit and inferred type
arguments), negative range patterns, string iteration, higher-order function
values with `Any` parameters, nested generics and the interaction between
``compiler.warnings_as_errors`` and ``larkin test``.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration import util


class ExtendedLanguageFeatures(unittest.TestCase):
    """Every extension must work through the real CLI, end to end."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _run(self, main: str, **kwargs: object) -> str:
        root = self.base
        util.write_project(root, main, **kwargs)  # type: ignore[arg-type]
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_generic_impl_methods(self) -> None:
        output = self._run(
            "struct Box[T] {\n"
            "    value: T,\n"
            "}\n"
            "\n"
            "impl Box[T] {\n"
            "    fn get(self) -> T { self.value }\n"
            "    fn replace(self, value: T) -> Box[T] {\n"
            "        Box[T] { value: value }\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let i = Box[Int] { value: 7 }\n"
            "    println(str(i.get()))\n"
            "    println(str(i.replace(9).get()))\n"
            "    let s = Box[Str] { value: \"hi\" }\n"
            "    println(s.get())\n"
            "}\n"
        )
        self.assertEqual(output.splitlines(), ["7", "9", "hi"])

    def test_generic_method_explicit_and_inferred(self) -> None:
        output = self._run(
            "struct Box[T] { value: T }\n"
            "\n"
            "impl Box[T] {\n"
            "    fn map[U](self, f: fn(T) -> U) -> Box[U] {\n"
            "        Box[U] { value: f(self.value) }\n"
            "    }\n"
            "}\n"
            "\n"
            "fn double(x: Int) -> Int { x * 2 }\n"
            "\n"
            "fn main() -> Void {\n"
            "    let b = Box[Int] { value: 21 }\n"
            "    println(str(b.map[Int](double).value))\n"
            "    println(str(b.map(double).value))\n"
            "    println(b.map[Str](str).value)\n"
            "}\n"
        )
        self.assertEqual(output.splitlines(), ["42", "42", "21"])

    def test_cross_module_generic_impl_and_trait(self) -> None:
        output = self._run(
            "import { Box, Describe } from util::box\n"
            "\n"
            "fn main() -> Void {\n"
            "    let b = Box[Int] { value: 5 }\n"
            "    println(str(b.get()))\n"
            "    println(b.describe())\n"
            "}\n",
            files={
                "src/util/box.lk": (
                    "export trait Describe {\n"
                    "    fn describe(self) -> Str\n"
                    "}\n"
                    "\n"
                    "export struct Box[T] { value: T }\n"
                    "\n"
                    "impl Box[T] {\n"
                    "    fn get(self) -> T { self.value }\n"
                    "}\n"
                    "\n"
                    "impl Describe for Box[Int] {\n"
                    "    fn describe(self) -> Str { \"box of int\" }\n"
                    "}\n"
                )
            },
        )
        self.assertEqual(output.splitlines(), ["5", "box of int"])

    def test_negative_range_patterns(self) -> None:
        output = self._run(
            "fn classify(n: Int) -> Str {\n"
            "    match n {\n"
            "        -9..-1 => \"negative digit\",\n"
            "        -1000..-10 => \"negative\",\n"
            "        0 => \"zero\",\n"
            "        _ => \"positive\",\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(classify(-5))\n"
            "    println(classify(-50))\n"
            "    println(classify(0))\n"
            "    println(classify(7))\n"
            "}\n"
        )
        self.assertEqual(
            output.splitlines(),
            ["negative digit", "negative", "zero", "positive"],
        )

    def test_string_iteration_yields_char_codes(self) -> None:
        output = self._run(
            "fn main() -> Void {\n"
            "    let mut total = 0\n"
            "    for ch in \"abc\" {\n"
            "        total += ch as Int\n"
            "    }\n"
            "    println(str(total))\n"
            "}\n"
        )
        self.assertEqual(output.splitlines(), ["294"])

    def test_nested_generic_types(self) -> None:
        output = self._run(
            "struct Pair[A, B] { first: A, second: B }\n"
            "\n"
            "fn main() -> Void {\n"
            "    let p = Pair[Pair[Int, Str], [Int]] {\n"
            "        first: Pair[Int, Str] { first: 1, second: \"x\" },\n"
            "        second: [10, 20],\n"
            "    }\n"
            "    println(str(p.first.first))\n"
            "    println(p.first.second)\n"
            "    println(str(p.second[1]))\n"
            "}\n"
        )
        self.assertEqual(output.splitlines(), ["1", "x", "20"])

    def test_function_value_with_any_parameter_argument(self) -> None:
        # `str` has type fn(Any) -> Str and is usable where fn(Int) -> Str is
        # expected: function parameters are contravariant.
        output = self._run(
            "struct Box[T] { value: T }\n"
            "\n"
            "impl Box[T] {\n"
            "    fn map[U](self, f: fn(T) -> U) -> Box[U] {\n"
            "        Box[U] { value: f(self.value) }\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let b = Box[Int] { value: 42 }\n"
            "    let text = b.map[Str](str)\n"
            "    println(text.value)\n"
            "}\n"
        )
        self.assertEqual(output.splitlines(), ["42"])


class TestRunnerWarnings(unittest.TestCase):
    """`larkin test` must honour compiler.warnings_as_errors."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _test_file(self) -> dict[str, str]:
        return {
            "tests/math_test.lk": (
                "@test\n"
                "fn arithmetic() -> Void {\n"
                "    let unused = 1\n"
                "    assert(1 + 1 == 2)\n"
                "}\n"
            )
        }

    def test_warnings_as_errors_fails_the_test_run(self) -> None:
        util.write_project(
            self.base,
            "fn main() -> Void { println(str(1)) }\n",
            warnings_as_errors=True,
            files=self._test_file(),
        )
        result = util.run_cli("test", str(self.base))
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("warnings are treated as errors", result.stderr)
        self.assertIn("W0001", result.stderr)

    def test_warnings_as_errors_off_still_runs_tests(self) -> None:
        util.write_project(
            self.base,
            "fn main() -> Void { println(str(1)) }\n",
            files=self._test_file(),
        )
        result = util.run_cli("test", str(self.base))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1/1 tests passed", result.stdout)


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()


class DebugInfoTests(unittest.TestCase):
    """`compiler.debug_info` controls the bytecode line table."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _project(self, debug_info: bool) -> None:
        config = util.make_project_yml(name="dbg").replace(
            "debug_info: true",
            "debug_info: %s" % str(debug_info).lower(),
        )
        util.write_project(
            self.base,
            "fn boom() -> Void { panic(\"kaboom\") }\n"
            "fn main() -> Void { boom() }\n",
            name="dbg",
            project_yml_text=config,
        )

    def test_debug_info_true_records_locations(self) -> None:
        self._project(True)
        result = util.run_cli("run", str(self.base))
        self.assertEqual(result.returncode, 1)
        self.assertIn("main::boom at", result.stderr)
        self.assertIn("src/main.lk:2:21", result.stderr)

    def test_debug_info_false_zeroes_line_table(self) -> None:
        self._project(False)
        result = util.run_cli("run", str(self.base))
        self.assertEqual(result.returncode, 1)
        self.assertIn("main::boom at", result.stderr)
        self.assertIn(":1:1", result.stderr)
        self.assertNotIn(":2:21", result.stderr)

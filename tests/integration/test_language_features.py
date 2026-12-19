"""End-to-end coverage of every implemented language feature.

Each test compiles and runs a small program with the real CLI and compares the
program's stdout byte for byte.  Expected output is deliberately limited to
``Int``/``Bool``/``Str`` values so the tests are portable and deterministic.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from tests.integration.util import make_project_yml, run_cli, write_files, write_project


class LanguageFeatureTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _run(
        self,
        source: str,
        *,
        expected: str,
        files: dict[str, str] | None = None,
        name: str = "feature",
    ) -> None:
        root = write_project(self.base / name, source, name=name, files=files)
        result = run_cli("run", ".", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(result.stdout, expected)

    # -- literals, arithmetic, casts -----------------------------------
    def test_arithmetic_operators_and_precedence(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    println(str(2 + 3 * 4))\n"
            "    println(str((2 + 3) * 4))\n"
            "    println(str(7 / 2))\n"
            "    println(str(-7 / 2))\n"
            "    println(str(7 % 3))\n"
            "    println(str(2 ** 10))\n"
            "    println(str(0xF + 0b10))\n"
            "    println(str(1_000 * 2))\n"
            "    println(str(9223372036854775807 + 1))\n"
            "}\n",
            expected="14\n20\n3\n-3\n1\n1024\n17\n2000\n-9223372036854775808\n",
            name="arithmetic",
        )

    def test_bitwise_operators(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    println(str(0b1010 & 0b0110))\n"
            "    println(str(0b1010 | 0b0110))\n"
            "    println(str(0b1010 ^ 0b0110))\n"
            "    println(str(1 << 5))\n"
            "    println(str(-8 >> 1))\n"
            "    println(str(~0))\n"
            "}\n",
            expected="2\n14\n12\n32\n-4\n-1\n",
            name="bitwise",
        )

    def test_boolean_logic_and_comparisons(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    println(str(3 < 5))\n"
            "    println(str(3 >= 3))\n"
            "    println(str(3 != 4))\n"
            "    println(str(true && !false))\n"
            "    println(str(false || true))\n"
            "    println(str(\"apple\" < \"banana\"))\n"
            "    println(str([1, 2] == [1, 2]))\n"
            "}\n",
            expected="true\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\n",
            name="booleans",
        )

    def test_casts_and_conversions(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    println(str(3 as Float))\n"
            "    println(str(3.9 as Int))\n"
            "    println(str('A' as Int))\n"
            "    println(str(66 as Char))\n"
            "    println(str(float(7)))\n"
            "    println(str(int('Z')))\n"
            "    println(str(5 as Int))\n"
            "    println(str(2.5 as Float))\n"
            "}\n",
            expected="3.0\n3\n65\n66\n7.0\n90\n5\n2.5\n",
            name="casts",
        )

    # -- control flow ---------------------------------------------------
    def test_control_flow(self) -> None:
        self._run(
            "fn classify(n: Int) -> Str {\n"
            "    if n < 0 {\n"
            "        \"negative\"\n"
            "    } else if n == 0 {\n"
            "        \"zero\"\n"
            "    } else {\n"
            "        \"positive\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(classify(-1))\n"
            "    println(classify(0))\n"
            "    println(classify(1))\n"
            "\n"
            "    let mut total = 0\n"
            "    let mut i = 1\n"
            "    while i <= 5 {\n"
            "        total = total + i\n"
            "        i = i + 1\n"
            "    }\n"
            "    println(str(total))\n"
            "\n"
            "    let items = [1, 2, 3, 4]\n"
            "    let mut sum = 0\n"
            "    for item in items {\n"
            "        sum = sum + item\n"
            "    }\n"
            "    println(str(sum))\n"
            "\n"
            "    for n in 0..3 {\n"
            "        print(str(n))\n"
            "    }\n"
            "    println(\"\")\n"
            "\n"
            "    let mut letters = 0\n"
            "    for _ch in \"abc\" {\n"
            "        letters = letters + 1\n"
            "    }\n"
            "    println(str(letters))\n"
            "\n"
            "    let mut found = 0\n"
            "    let mut k = 0\n"
            "    loop {\n"
            "        k = k + 1\n"
            "        if k % 2 == 0 {\n"
            "            continue\n"
            "        }\n"
            "        if k > 9 {\n"
            "            break\n"
            "        }\n"
            "        found = found + k\n"
            "    }\n"
            "    println(str(found))\n"
            "\n"
            "    let label = if total > 10 { \"big\" } else { \"small\" }\n"
            "    println(label)\n"
            "}\n",
            expected=(
                "negative\nzero\npositive\n15\n10\n012\n3\n25\nbig\n"
            ),
            name="control-flow",
        )

    # -- brackets, arrays, slices, tuples ------------------------------
    def test_arrays_slices_and_half_open_ranges(self) -> None:
        self._run(
            "fn sum(items: [Int]) -> Int {\n"
            "    let mut total = 0\n"
            "    for item in items {\n"
            "        total = total + item\n"
            "    }\n"
            "    total\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let numbers = [10, 20, 30, 40]\n"
            "    println(str(numbers[0]))\n"
            "    println(str(numbers[3]))\n"
            "    let middle = numbers[1..3]\n"
            "    println(str(len(middle)))\n"
            "    println(str(middle[0]))\n"
            "    println(str(middle[1]))\n"
            "    let empty: [Int] = []\n"
            "    println(str(len(empty)))\n"
            "    println(str(sum(numbers)))\n"
            "\n"
            "    let mut values = [1, 2, 3]\n"
            "    values[0] = 9\n"
            "    push(values, 4)\n"
            "    println(str(values[0]))\n"
            "    println(str(len(values)))\n"
            "\n"
            "    let grid = [[1, 2], [3, 4]]\n"
            "    let row = grid[1]\n"
            "    println(str(row[0]))\n"
            "}\n",
            expected="10\n40\n2\n20\n30\n0\n100\n9\n4\n3\n",
            name="arrays",
        )

    def test_tuples_are_destructured_by_match(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    let pair = (7, \"seven\")\n"
            "    println(str(pair == (7, \"seven\")))\n"
            "    let text = match pair {\n"
            "        (number, word) => word + \":\" + str(number)\n"
            "        _ => \"?\"\n"
            "    }\n"
            "    println(text)\n"
            "}\n",
            expected="true\nseven:7\n",
            name="tuples",
        )

    # -- strings and chars ---------------------------------------------
    def test_strings_and_chars(self) -> None:
        self._run(
            "fn main() -> Void {\n"
            "    let greeting = \"hello\" + \", \" + \"world\"\n"
            "    println(greeting)\n"
            "    println(str(len(greeting)))\n"
            "    println(str(greeting[0]))\n"
            "    println(greeting[0..5])\n"
            "    println(greeting[7..12])\n"
            "    println(str(greeting == \"hello, world\"))\n"
            "    println(r\"a\\nb\")\n"
            "    println(str(len(r\"a\\nb\")))\n"
            "    let multi = \"\"\"alpha\nbeta\"\"\"\n"
            "    println(str(len(multi)))\n"
            "    println(multi)\n"
            "    println(str(len(\"\\u{1F600}\")))\n"
            "    println(str(int('A')))\n"
            "}\n",
            expected=(
                "hello, world\n"
                "12\n"
                "104\n"
                "hello\n"
                "world\n"
                "true\n"
                "a\\nb\n"
                "4\n"
                "10\n"
                "alpha\n"
                "beta\n"
                "1\n"
                "65\n"
            ),
            name="strings",
        )

    # -- structs, enums, methods --------------------------------------
    def test_structs_methods_and_field_mutation(self) -> None:
        self._run(
            "struct Point {\n"
            "    x: Int,\n"
            "    y: Int,\n"
            "}\n"
            "\n"
            "struct Line {\n"
            "    start: Point,\n"
            "    end: Point,\n"
            "}\n"
            "\n"
            "impl Point {\n"
            "    fn sum(self) -> Int {\n"
            "        self.x + self.y\n"
            "    }\n"
            "\n"
            "    fn moved(self, dx: Int, dy: Int) -> Point {\n"
            "        Point { x: self.x + dx, y: self.y + dy }\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let p = Point { x: 3, y: 4 }\n"
            "    println(str(p.sum()))\n"
            "    let q = p.moved(1, 1)\n"
            "    println(str(q.x) + \",\" + str(q.y))\n"
            "    let mut r = Point { x: 0, y: 0 }\n"
            "    r.x = 10\n"
            "    r.y = 20\n"
            "    println(str(r.sum()))\n"
            "    let line = Line { start: p, end: q }\n"
            "    println(str(line.start.x))\n"
            "    println(str(line.end.y))\n"
            "}\n",
            expected="7\n4,5\n30\n3\n5\n",
            name="structs",
        )

    def test_enums_and_match_patterns(self) -> None:
        self._run(
            "enum Token {\n"
            "    Word(Str),\n"
            "    Number(Int),\n"
            "    Blank,\n"
            "}\n"
            "\n"
            "fn describe(token: Token) -> Str {\n"
            "    match token {\n"
            "        Token::Word(text) if len(text) > 3 => \"long word\"\n"
            "        Token::Word(_text) => \"short word\"\n"
            "        Token::Number(0) => \"zero\"\n"
            "        Token::Number(1..9) => \"digit\"\n"
            "        Token::Number(_n) => \"big number\"\n"
            "        Token::Blank => \"blank\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(describe(Token::Word(\"hello\")))\n"
            "    println(describe(Token::Word(\"hi\")))\n"
            "    println(describe(Token::Number(0)))\n"
            "    println(describe(Token::Number(7)))\n"
            "    println(describe(Token::Number(50)))\n"
            "    println(describe(Token::Blank))\n"
            "\n"
            "    let n = 7\n"
            "    let kind = match n {\n"
            "        0 => \"zero\"\n"
            "        1..9 => \"digit\"\n"
            "        _ => \"many\"\n"
            "    }\n"
            "    println(kind)\n"
            "\n"
            "    let maybe: Int? = nil\n"
            "    let state = match maybe {\n"
            "        nil => \"absent\"\n"
            "        value => \"present \" + str(value!)\n"
            "    }\n"
            "    println(state)\n"
            "}\n",
            expected=(
                "long word\nshort word\nzero\ndigit\nbig number\nblank\ndigit\nabsent\n"
            ),
            name="enums",
        )

    def test_traits_with_static_dispatch(self) -> None:
        self._run(
            "trait Shape {\n"
            "    fn area(self) -> Int\n"
            "    fn name(self) -> Str\n"
            "}\n"
            "\n"
            "struct Square {\n"
            "    side: Int,\n"
            "}\n"
            "\n"
            "struct Rectangle {\n"
            "    width: Int,\n"
            "    height: Int,\n"
            "}\n"
            "\n"
            "impl Shape for Square {\n"
            "    fn area(self) -> Int {\n"
            "        self.side * self.side\n"
            "    }\n"
            "\n"
            "    fn name(self) -> Str {\n"
            "        \"square\"\n"
            "    }\n"
            "}\n"
            "\n"
            "impl Shape for Rectangle {\n"
            "    fn area(self) -> Int {\n"
            "        self.width * self.height\n"
            "    }\n"
            "\n"
            "    fn name(self) -> Str {\n"
            "        \"rectangle\"\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let square = Square { side: 4 }\n"
            "    let rectangle = Rectangle { width: 3, height: 5 }\n"
            "    println(square.name())\n"
            "    println(str(square.area()))\n"
            "    println(rectangle.name())\n"
            "    println(str(rectangle.area()))\n"
            "}\n",
            expected="square\n16\nrectangle\n15\n",
            name="traits",
        )

    def test_optionals_nil_and_unwrap(self) -> None:
        self._run(
            "fn maybe_side(value: Int?) -> Int {\n"
            "    match value {\n"
            "        nil => 0\n"
            "        side => side!\n"
            "    }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let present: Int? = 7\n"
            "    let absent: Int? = nil\n"
            "    println(str(present!))\n"
            "    println(str(maybe_side(present)))\n"
            "    println(str(maybe_side(absent)))\n"
            "    let mut current: Int? = nil\n"
            "    current = 3\n"
            "    println(str(current!))\n"
            "}\n",
            expected="7\n7\n0\n3\n",
            name="optionals",
        )

    # -- generics -------------------------------------------------------
    def test_generics_explicit_and_inferred(self) -> None:
        self._run(
            "struct Pair[A, B] {\n"
            "    first: A,\n"
            "    second: B,\n"
            "}\n"
            "\n"
            "enum Option2[T] {\n"
            "    Absent,\n"
            "    Present(T),\n"
            "}\n"
            "\n"
            "fn identity[T](value: T) -> T {\n"
            "    value\n"
            "}\n"
            "\n"
            "fn first_of[A, B](pair: Pair[A, B]) -> A {\n"
            "    pair.first\n"
            "}\n"
            "\n"
            "fn boxed[T](value: T) -> Option2[T] {\n"
            "    Option2::Present(value)\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(identity[Int](7)))\n"
            "    println(identity[Str](\"generic\"))\n"
            "    println(str(identity(8)))\n"
            "    let pair = Pair { first: 1, second: \"one\" }\n"
            "    println(str(pair.first))\n"
            "    println(pair.second)\n"
            "    println(str(first_of(pair)))\n"
            "    let maybe = boxed(42)\n"
            "    let value = match maybe {\n"
            "        Option2::Present(n) => n\n"
            "        Option2::Absent => 0\n"
            "    }\n"
            "    println(str(value))\n"
            "    let text = boxed[Str](\"boxed\")\n"
            "    let unwrapped = match text {\n"
            "        Option2::Present(n) => n\n"
            "        Option2::Absent => \"\"\n"
            "    }\n"
            "    println(unwrapped)\n"
            "}\n",
            expected="7\ngeneric\n8\n1\none\n1\n42\nboxed\n",
            name="generics",
        )

    # -- functions as values, modules, attributes ----------------------
    def test_function_types_and_higher_order_use(self) -> None:
        self._run(
            "fn double(n: Int) -> Int {\n"
            "    n * 2\n"
            "}\n"
            "\n"
            "fn apply(f: fn(Int) -> Int, value: Int) -> Int {\n"
            "    f(value)\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let op: fn(Int) -> Int = double\n"
            "    println(str(op(5)))\n"
            "    println(str(apply(double, 6)))\n"
            "}\n",
            expected="10\n12\n",
            name="functions",
        )

    def test_multi_file_modules_and_import_aliases(self) -> None:
        root = self.base / "modules"
        write_files(
            root,
            {
                "project.yml": make_project_yml("modules", entry="src/main.lk"),
                "src/util/math.lk": (
                    "export fn abs(n: Int) -> Int {\n"
                    "    if n < 0 { -n } else { n }\n"
                    "}\n"
                ),
                "src/util/text.lk": (
                    "export fn greet(name: Str) -> Str {\n"
                    '    "hello, " + name\n'
                    "}\n"
                ),
                "src/main.lk": (
                    "import util::math\n"
                    "import util::text as txt\n"
                    "import util::text::greet as greeting\n"
                    "\n"
                    "fn main() -> Void {\n"
                    "    println(str(math::abs(-7)))\n"
                    '    println(txt::greet("larkin"))\n'
                    '    println(greeting("world"))\n'
                    "}\n"
                ),
            },
        )
        result = run_cli("run", ".", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "7\nhello, larkin\nhello, world\n")

    def test_attributes_inline_and_deprecated(self) -> None:
        root = write_project(
            self.base / "attributes",
            "@deprecated(\"use fresh instead\")\n"
            "fn old() -> Int {\n"
            "    1\n"
            "}\n"
            "\n"
            "@inline\n"
            "fn fast() -> Int {\n"
            "    2\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(old() + fast()))\n"
            "}\n",
        )
        result = run_cli("run", ".", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "3\n")
        self.assertIn("W0006", result.stderr)

    @unittest.skipUnless(
        sys.platform.startswith("linux"), "the cfg directive test targets linux"
    )
    def test_cfg_directive_linux(self) -> None:
        self._run(
            "#cfg(target: \"linux\")\n"
            "fn platform() -> Str {\n"
            "    \"linux\"\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(platform())\n"
            "}\n",
            expected="linux\n",
            name="cfg",
        )


    # -- 0.2.4 anonymous functions and generic function values --------
    def test_lambda_closure_end_to_end(self) -> None:
        self._run(
            "fn make_adder(n: Int) -> fn(Int) -> Int {\n"
            "    let inner = fn(x: Int) -> Int { x + n }\n"
            "    inner\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let add = make_adder(10)\n"
            "    println(str(add(5)))\n"
            "    let scale = 3\n"
            "    let nested = fn(y: Int) -> Int {\n"
            "        let g = fn(z: Int) -> Int { z * scale }\n"
            "        g(y) + 1\n"
            "    }\n"
            "    println(str(nested(4)))\n"
            "}\n",
            expected="15\n13\n",
            name="lambda",
        )

    def test_generic_function_value_end_to_end(self) -> None:
        self._run(
            "fn id[T](x: T) -> T { x }\n"
            "\n"
            "fn main() -> Void {\n"
            "    let f = id::<Int>\n"
            "    println(str(f(42)))\n"
            "    let g = id::<Str>\n"
            "    println(g(\"ok\"))\n"
            "    println(str(id::<Int>(9)))\n"
            "}\n",
            expected="42\nok\n9\n",
            name="generic_value",
        )


if __name__ == "__main__":
    unittest.main()

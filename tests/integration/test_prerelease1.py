"""End-to-end tests for the 0.2.5-PreRelease1 language extensions.

Each test compiles and runs a temporary project through the real CLI, so the
parser, checker, code generator, VM and diagnostics are all exercised. The
diagnostic tests check both English and Chinese wording.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration import util

ALL_FEATURES = '''const MAX: Int = 1024
static SEED: Int = 7
static mut COUNTER: Int = 0

trait Show { fn show(self) -> Str }
struct Foo { n: Int }
impl Show for Foo { fn show(self) -> Str { "foo" } }

fn add(a: Int, b: Int = 10) -> Int { a + b }

fn display[T: Show](v: T) -> Str where T: Show { str(v) }

fn main() -> Void {
    let name = "world"
    println($"hello {name} {MAX} {1 + 2}")
    println(str(add(3)))
    println(str(add(3, 4)))
    println(display(Foo { n: 1 }))
    switch 2 {
        case 1: println("one")
        case 2, 3: println("two or three")
        default: println("other")
    }
    let p = &mut COUNTER
    *p = MAX
    println(str(*p))
    let mut xs = [Int]()
    push(xs, SEED)
    println(str(len(xs)))
    println(str(xs[0]))
}
'''

EXPECTED = (
    "hello world 1024 3\n"
    "13\n"
    "7\n"
    "main::Foo(1)\n"
    "two or three\n"
    "1024\n"
    "1\n"
    "7\n"
)

BOUND_FAIL = '''trait Show { fn show(self) -> Str }
fn display[T: Show](v: T) -> Str { str(v) }
fn main() -> Void { println(display(3)) }
'''

CONST_FAIL = '''const X: Int = 1 + 1
fn main() -> Void { }
'''

STATIC_FAIL = '''static mut COUNTER: Int = 0
fn main() -> Void { COUNTER = 5 }
'''

EMPTY_FAIL = '''fn main() -> Void { let xs = [] }
'''


def _project(root: Path, main: str) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "project.yml").write_text(
        'name: pr1\nversion: "0.1.0"\nlang: en\nentry: src/main.lk\npackages: {}\n',
        encoding="utf-8",
    )
    (root / "src" / "main.lk").write_text(main, encoding="utf-8")


CROSS_MODULE_MAIN = '''import util::math
fn main() -> Void {
    println(str(math::scaled(3)))
    println(str(math::scaled(3, 4)))
}
'''

CROSS_MODULE_LIB = '''export fn scaled(x: Int, factor: Int = 10) -> Int { x * factor }
'''

NONCONST_DEFAULT = '''fn f(x: Int, y: Int = 1 + 1) -> Int { x + y }
fn main() -> Void { println(str(f(1))) }
'''


class PreRelease1IntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _run(self, main: str):
        root = self.base / "project"
        _project(root, main)
        return util.run_cli("run", str(root))

    def test_all_features_run(self) -> None:
        result = self._run(ALL_FEATURES)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)

    def test_trait_bound_not_satisfied(self) -> None:
        result = self._run(BOUND_FAIL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E3030", result.stderr)
        self.assertIn("must implement `Show`", result.stderr)
        zh = util.run_cli("check", str(self.base / "project"), "--lang", "zh")
        self.assertIn("E3030", zh.stderr)
        self.assertIn("特质约束未满足", zh.stderr)

    def test_const_initializer_must_be_constant(self) -> None:
        result = self._run(CONST_FAIL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E3031", result.stderr)

    def test_static_mut_requires_borrow(self) -> None:
        result = self._run(STATIC_FAIL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E3032", result.stderr)
        self.assertIn("`&mut`", result.stderr)

    def test_bare_empty_array_still_reports_e3023(self) -> None:
        result = self._run(EMPTY_FAIL)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E3023", result.stderr)
        self.assertIn("[Int]()", result.stderr)

    def test_defaults_work_across_modules(self) -> None:
        root = self.base / "cross"
        (root / "src" / "util").mkdir(parents=True)
        (root / "project.yml").write_text(
            'name: cross\nversion: "0.1.0"\nlang: en\nentry: src/main.lk\npackages: {}\n',
            encoding="utf-8",
        )
        (root / "src" / "main.lk").write_text(CROSS_MODULE_MAIN, encoding="utf-8")
        (root / "src" / "util" / "math.lk").write_text(CROSS_MODULE_LIB, encoding="utf-8")
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "30\n12\n")

    def test_nonconstant_default_reports_e3031(self) -> None:
        result = self._run(NONCONST_DEFAULT)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("E3031", result.stderr)

    def test_version_string(self) -> None:
        result = util.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn("0.2.5-PreRelease2", result.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

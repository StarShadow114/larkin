"""End-to-end tests for phase 2: headers, subcategories, imports and lazy."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration import util


class Phase2Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def project(self, main: str, *, files: dict[str, str] | None = None) -> Path:
        root = self.base
        util.write_project(root, main, files=files)
        return root

    def run_project(self, main: str, *, files: dict[str, str] | None = None):
        root = self.project(main, files=files)
        return util.run_cli("run", str(root))


class HeaderIntegrationTests(Phase2Base):
    def test_test_file_run_reports_e0201_without_traceback(self) -> None:
        root = self.project(
            "#let ~:head_define::test = <True>\n"
            "\n"
            "@test\n"
            "fn works() -> Void { assert(true) }\n"
        )
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0201", result.stderr)
        self.assertIn("larkin test", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_test_command_runs_explicit_file(self) -> None:
        root = self.project(
            "#let ~:head_define::test = <True>\n"
            "\n"
            "@test\n"
            "fn works() -> Void { assert(true) }\n"
        )
        result = util.run_cli("test", str(root / "src" / "main.lk"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1/1 tests passed", result.stdout)

    def test_entry_override(self) -> None:
        result = self.run_project(
            "#let ~:head_define::entry = <\"start\">\n"
            "\n"
            "fn start() -> Void { println(\"started\") }\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "started")

    def test_header_lang_overrides_project_language(self) -> None:
        config = util.make_project_yml(name="zhdemo", lang="en")
        root = self.project(
            "#let ~:head_define::lang = <\"zh\">\n"
            "#let ~:head_define::test = <True>\n"
            "fn helper() -> Void { }\n"
        )
        (root / "project.yml").write_text(config, encoding="utf-8")
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("没有入口函数", result.stderr)

    def test_formatter_preserves_header_lines(self) -> None:
        source = (
            "#let ~:head_define::test = <True>\n"
            "#let config::mode = <\"debug\">\n"
            "\n"
            "fn helper() -> Void { }\n"
        )
        root = self.project(source)
        result = util.run_cli("fmt", str(root / "src" / "main.lk"))
        self.assertEqual(result.returncode, 0, result.stderr)
        after = (root / "src" / "main.lk").read_text(encoding="utf-8")
        self.assertIn("#let ~:head_define::test = <True>", after)
        self.assertIn('#let config::mode = <"debug">', after)

    def test_cfg_reads_custom_values(self) -> None:
        result = self.run_project(
            "#let config::mode = <\"debug\">\n"
            "#let config::level = <3>\n"
            "\n"
            "fn main() -> Void {\n"
            "    if cfg(\"config::mode\") == \"debug\" { println(\"debug\") }\n"
            "    if cfg(\"config::level\") == 3 { println(\"three\") }\n"
            "    if cfg(\"config::missing\") { println(\"missing\") }\n"
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["debug", "three"])


class SubcategoryIntegrationTests(Phase2Base):
    def test_upcast_is_implicit_and_downcast_needs_as(self) -> None:
        result = self.run_project(
            "fn takes_int(value: Int) -> Int { value * 2 }\n"
            "\n"
            "fn main() -> Void {\n"
            "    let signed = 21 as Int::Signed\n"
            "    println(str(takes_int(signed)))\n"
            "    let plain: Int = signed\n"
            "    println(str(plain))\n"
            "    let back = plain as Int::Signed\n"
            "    println(str(back))\n"
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["42", "21", "21"])

    def test_downcast_without_as_is_e0711(self) -> None:
        root = self.project(
            "fn main() -> Void {\n"
            "    let plain: Int = 1\n"
            "    let signed: Int::Signed = plain\n"
            "    println(str(signed))\n"
            "}\n"
        )
        result = util.run_cli("check", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0711", result.stderr)

    def test_undeclared_custom_subcategory_is_e0710(self) -> None:
        root = self.project(
            "struct Foo { value: Int }\n"
            "\n"
            "fn main() -> Void {\n"
            "    let item: Foo::Bar = Foo { value: 1 } as Foo::Bar\n"
            "    println(str(item.value))\n"
            "}\n"
        )
        result = util.run_cli("check", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0710", result.stderr)

    def test_custom_subcategory_methods_and_fields(self) -> None:
        result = self.run_project(
            "struct Foo { value: Int }\n"
            "\n"
            "impl Foo::Bar {\n"
            "    fn bar(self) -> Int { self.value + 1 }\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            "    let base = Foo { value: 1 }\n"
            "    let bar = base as Foo::Bar\n"
            "    println(str(bar.bar()))\n"
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "2")


class ImportIntegrationTests(Phase2Base):
    def test_all_import_forms_and_directory_module(self) -> None:
        result = self.run_project(
            "import util::math\n"
            "import util::geo as geo\n"
            "import { abs as abs2 } from util::math\n"
            "import * from lib::strings\n"
            "from util::math import twice\n"
            "import dot.path\n"
            "import dot::dir\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(str(math::abs(-3)))\n"
            "    println(str(geo::distance(2, 7)))\n"
            "    println(str(abs2(-4)))\n"
            "    println(shout(\"hey\"))\n"
            "    println(str(twice(5)))\n"
            "    println(path::where())\n"
            "    println(dir::dirname())\n"
            "}\n",
            files={
                "src/util/math.lk": (
                    "export fn abs(n: Int) -> Int {\n"
                    "    if n < 0 { -n } else { n }\n"
                    "}\n"
                    "export fn twice(n: Int) -> Int { n * 2 }\n"
                ),
                "src/util/geo.lk": (
                    "export fn distance(a: Int, b: Int) -> Int {\n"
                    "    if a > b { a - b } else { b - a }\n"
                    "}\n"
                ),
                "src/lib/strings.lk": (
                    "export fn shout(text: Str) -> Str { text + \"!\" }\n"
                ),
                "src/dot/path.lk": (
                    "export fn where() -> Str { \"dot path\" }\n"
                ),
                "src/dot/dir/mod.lk": (
                    "export fn dirname() -> Str { \"directory module\" }\n"
                ),
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["3", "5", "4", "hey!", "10", "dot path", "directory module"],
        )

    def test_cycle_reports_e0501_with_chain(self) -> None:
        files = {
            "src/a.lk": "import b\nexport fn value() -> Int { b::value() }\n",
            "src/b.lk": "import a\nexport fn value() -> Int { 1 }\n",
        }
        root = self.project(
            "import a\nfn main() -> Void { println(str(a::value())) }\n",
            files=files,
        )
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0501", result.stderr)
        self.assertIn("a -> b -> a", result.stderr)

    def test_missing_module_is_e0502(self) -> None:
        root = self.project(
            "import nope::missing\nfn main() -> Void { }\n"
        )
        result = util.run_cli("check", str(root))
        self.assertIn("E0502", result.stderr)

    def test_missing_export_is_e0503(self) -> None:
        root = self.project(
            "import { fake } from util::math\n"
            "fn main() -> Void { }\n",
            files={"src/util/math.lk": "export fn real() -> Int { 1 }\n"},
        )
        result = util.run_cli("check", str(root))
        self.assertIn("E0503", result.stderr)

    def test_conflicting_import_name_is_e0504(self) -> None:
        root = self.project(
            "import { abs } from util::math\n"
            "import { abs } from util::float\n"
            "fn main() -> Void { println(str(abs(1))) }\n",
            files={
                "src/util/math.lk": "export fn abs(n: Int) -> Int { n }\n",
                "src/util/float.lk": "export fn abs(n: Float) -> Float { n }\n",
            },
        )
        result = util.run_cli("check", str(root))
        self.assertIn("E0504", result.stderr)


class LazyIntegrationTests(Phase2Base):
    def test_unused_lazy_has_no_side_effect_and_access_runs_once(self) -> None:
        root = self.project(
            "fn compute() -> Int {\n"
            "    println(\"computing\")\n"
            "    41\n"
            "}\n"
            "\n"
            "fn unused() -> Int {\n"
            "    println(\"unused\")\n"
            "    1\n"
            "}\n"
            "\n"
            "lazy let table = compute()\n"
            "lazy let never = unused()\n"
            "\n"
            "fn main() -> Void {\n"
            "    println(\"main\")\n"
            "    println(str(table))\n"
            "    println(str(table))\n"
            "}\n"
        )
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(), ["main", "computing", "41", "41"]
        )

    def test_lazy_cycle_reports_e0801_with_chain(self) -> None:
        root = self.project(
            "lazy let a = b\n"
            "lazy let b = a\n"
            "fn main() -> Void { println(str(a)) }\n"
        )
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0801", result.stderr)
        self.assertIn("main::a -> main::b -> main::a", result.stderr)

    def test_lazy_on_struct_is_e0802(self) -> None:
        root = self.project(
            "lazy struct Foo { value: Int }\nfn main() -> Void { }\n"
        )
        result = util.run_cli("check", str(root))
        self.assertIn("E0802", result.stderr)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

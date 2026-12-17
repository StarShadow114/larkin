"""End-to-end tests for Larkin 0.2.4-PreRelease1: classes across modules.

Every scenario builds and runs a throw-away project through the real CLI,
covering exported/imported classes, qualified and aliased constructors,
class type annotations, subclassing imported bases, ``super``, inherited
fields, virtual dispatch and classes in package-like modules.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from tests.integration import util


def prog(text: str) -> str:
    return dedent(text).lstrip("\n")


ANIMAL_LIB = prog(
    """
    export class Animal {
        let name: Str
        mut energy: Int

        fn init(name: Str) -> Void {
            self.name = name
            self.energy = 100
        }

        fn speak(self) -> Str { return "..." }

        fn describe(self) -> Str {
            return self.name + " says " + self.speak()
        }
    }

    export class Dog(Animal) {
        fn init(name: Str) -> Void {
            super.init(name)
            self.energy = 120
        }

        fn speak(self) -> Str { return "woof" }
    }

    class Secret {
        let value: Int
    }
    """
)

SHAPES_LIB = prog(
    """
    export class Shape {
        let label: Str
        let sides: Int

        fn init(label: Str, sides: Int) -> Void {
            self.label = label
            self.sides = sides
        }

        fn describe(self) -> Str {
            return self.label + "(" + str(self.sides) + ")"
        }
    }

    class HiddenShape {
        let label: Str
    }
    """
)

FILES = {
    "src/lib/animal.lk": ANIMAL_LIB,
    "src/mathx/shapes.lk": SHAPES_LIB,
}


class V024ClassesIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self._counter = 0

    def project(
        self, main: str, *, files: dict[str, str] | None = None, name: str | None = None
    ) -> Path:
        self._counter += 1
        project_name = name or "classes%d" % self._counter
        root = self.base / project_name
        util.write_project(root, main, name=project_name, files=files)
        return root

    def assert_run(
        self, main: str, expected: str, *, files: dict[str, str] | None = None
    ) -> None:
        root = self.project(main, files=files)
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)

    def assert_check(
        self,
        main: str,
        *codes: str,
        files: dict[str, str] | None = None,
    ) -> None:
        root = self.project(main, files=files)
        result = util.run_cli("check", str(root))
        self.assertEqual(result.returncode, 1, result.stderr)
        for code in codes:
            self.assertIn(code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    # -- construction and methods --------------------------------------

    def test_qualified_constructor_methods_and_type_annotation(self) -> None:
        main = prog(
            """
            import lib::animal

            fn main() -> Void {
                let a: animal::Animal = animal::Animal("cat")
                println(a.speak())
                println(a.describe())
                println(str(a.energy))
            }
            """
        )
        self.assert_run(main, "...\ncat says ...\n100\n", files=FILES)

    def test_aliased_module_constructor_and_subclass(self) -> None:
        main = prog(
            """
            import lib::animal as zoo

            class Cat(zoo::Animal) {
                fn init(name: Str) -> Void {
                    super.init(name)
                    self.energy = 90
                }

                fn speak(self) -> Str { return "meow" }
            }

            fn main() -> Void {
                let a: zoo::Animal = Cat("tom")
                let b = zoo::Animal("cat")
                println(a.speak())
                println(a.describe())
                println(str(a.energy))
                println(b.describe())
            }
            """
        )
        self.assert_run(
            main,
            "meow\ntom says meow\n90\ncat says ...\n",
            files=FILES,
        )

    def test_named_import_alias_and_wildcard_classes(self) -> None:
        main = prog(
            """
            import { Animal as Beast } from lib::animal
            import * from lib::animal

            fn main() -> Void {
                let a = Beast("cat")
                let b = Animal("ant")
                let d = Dog("rex")
                println(a.describe())
                println(b.speak())
                println(d.describe())
            }
            """
        )
        self.assert_run(
            main,
            "cat says ...\n...\nrex says woof\n",
            files=FILES,
        )

    def test_exported_subclass_and_cross_module_is(self) -> None:
        main = prog(
            """
            import lib::animal

            fn main() -> Void {
                let d = animal::Dog("rex")
                let a: animal::Animal = animal::Dog("pup")
                println(d.describe())
                println(a.speak())
                println(str(d is animal::Dog))
                println(str(a is animal::Animal))
                println(str(a is animal::Dog))
                println(str(a is not animal::Dog))
            }
            """
        )
        self.assert_run(
            main,
            "rex says woof\nwoof\ntrue\ntrue\ntrue\nfalse\n",
            files=FILES,
        )

    def test_three_level_inheritance_across_modules(self) -> None:
        main = prog(
            """
            import lib::animal

            class Puppy(animal::Dog) {
                fn speak(self) -> Str { return "yip" }
            }

            fn main() -> Void {
                let p: animal::Animal = Puppy("pip")
                println(p.speak())
                println(p.describe())
                println(str(p.energy))
                println(str(p is animal::Dog))
                println(str(p is animal::Animal))
                println(str(p is Puppy))
                let q = Puppy("pup")
                println(q.speak())
                println(str(q.energy))
            }
            """
        )
        self.assert_run(
            main,
            "yip\npip says yip\n120\ntrue\ntrue\ntrue\nyip\n120\n",
            files=FILES,
        )

    def test_exported_subclass_imported_by_another_module(self) -> None:
        models = prog(
            """
            import { Animal } from lib::animal

            export class Cat(Animal) {
                fn init(name: Str) -> Void {
                    super.init(name)
                    self.energy = 90
                }

                fn speak(self) -> Str { return "meow" }
            }
            """
        )
        main = prog(
            """
            import { Cat } from models
            import { Animal } from lib::animal

            fn main() -> Void {
                let c = Cat("tom")
                let a: Animal = c
                println(c.speak())
                println(c.describe())
                println(a.speak())
                println(a.describe())
                println(str(c.energy))
                println(str(a is Cat))
                println(str(c is Animal))
            }
            """
        )
        files = dict(FILES)
        files["src/models.lk"] = models
        self.assert_run(
            main,
            "meow\ntom says meow\nmeow\ntom says meow\n90\ntrue\ntrue\n",
            files=files,
        )

    # -- package-like modules ------------------------------------------

    def test_package_module_qualified_and_aliased(self) -> None:
        main = prog(
            """
            import mathx::shapes as sh
            import { Shape } from mathx::shapes

            fn main() -> Void {
                let a = sh::Shape("square", 4)
                let b = Shape("triangle", 3)
                let c: Shape = sh::Shape("hexagon", 6)
                println(a.describe())
                println(b.describe())
                println(c.describe())
                let shapes: [Shape] = [a, b, c]
                for s in shapes {
                    println(str(s.sides))
                }
            }
            """
        )
        self.assert_run(
            main,
            "square(4)\ntriangle(3)\nhexagon(6)\n4\n3\n6\n",
            files=FILES,
        )

    def test_package_parent_module_and_nested_qualified_path(self) -> None:
        # `mathx` is a directory module (`src/mathx/mod.lk`); `mathx::shapes`
        # is a sibling module (`src/mathx/shapes.lk`).
        mathx = prog(
            """
            export class Box {
                let value: Int

                fn init(value: Int) -> Void {
                    self.value = value
                }

                fn get(self) -> Int {
                    return self.value
                }
            }
            """
        )
        main = prog(
            """
            import mathx
            import mathx::shapes
            import mathx::shapes as sh

            fn main() -> Void {
                let box = mathx::Box(7)
                let a = mathx::shapes::Shape("square", 4)
                let b = shapes::Shape("triangle", 3)
                let c = sh::Shape("hexagon", 6)
                println(str(box.get()))
                println(a.describe())
                println(b.describe())
                println(c.describe())
            }
            """
        )
        files = dict(FILES)
        files["src/mathx/mod.lk"] = mathx
        self.assert_run(
            main,
            "7\nsquare(4)\ntriangle(3)\nhexagon(6)\n",
            files=files,
        )

    # -- diagnostics ----------------------------------------------------

    def test_cross_module_constructor_and_member_diagnostics(self) -> None:
        main = prog(
            """
            import lib::animal

            fn main() -> Void {
                let a = animal::Animal(1)
                a.fly()
                println(str(a.wings))
                let b = animal::Animal()
            }
            """
        )
        self.assert_check(main, "E3006", "E2015", "E2009", "E3005", files=FILES)

    def test_private_class_import_is_rejected(self) -> None:
        main = prog(
            """
            import { Secret } from lib::animal

            fn main() -> Void {
            }
            """
        )
        self.assert_check(main, "E0503", files=FILES)

    def test_wildcard_import_does_not_bind_private_class(self) -> None:
        main = prog(
            """
            import * from lib::animal

            fn main() -> Void {
                let s = Secret(1)
            }
            """
        )
        self.assert_check(main, "E2002", files=FILES)

    def test_unresolved_imported_base_reports_e2003(self) -> None:
        main = prog(
            """
            import { Animal } from lib::animal

            class Bad(Missing) {
            }
            """
        )
        self.assert_check(main, "E2003", files=FILES)


if __name__ == "__main__":
    unittest.main()

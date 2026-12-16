"""Unit tests for exporting and importing user classes across modules.

These tests drive the real parser and checker in-process (no subprocess), so
they are fast and inspect the semantic annotations directly.  End-to-end
execution (virtual dispatch, ``super``, layouts) lives in
``tests/integration/test_v024_classes.py``.
"""

from __future__ import annotations

import unittest
from textwrap import dedent

from larkin import ast, typesys
from larkin.checker import check_module
from larkin.diag import DiagnosticBag
from larkin.parser import parse_source

__all__ = [
    "ClassExportImportTests",
    "ClassInheritanceCheckerTests",
    "ClassDiagnosticTests",
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def prog(text: str) -> str:
    """Dedent a triple-quoted Larkin program and drop the leading newline."""
    return dedent(text).lstrip("\n")


def parse_and_check(
    specs: list[tuple[str, str]],
) -> tuple[
    dict[str, ast.Module],
    dict[str, typesys.Interface],
    dict[str, DiagnosticBag],
]:
    """Parse and check modules given in dependency order.

    ``specs`` is a list of ``(module_path, source)`` pairs; dependencies must
    come before the modules that import them.  Returns ``(modules,
    interfaces, bags)`` keyed by module path.
    """
    interfaces: dict[str, typesys.Interface] = {}
    modules: dict[str, ast.Module] = {}
    bags: dict[str, DiagnosticBag] = {}
    for module_path, source in specs:
        bag = DiagnosticBag()
        module = parse_source(source, f"{module_path}.lk", module_path, bag)
        interface = check_module(module, dict(interfaces), bag)
        interfaces[module_path] = interface
        modules[module_path] = module
        bags[module_path] = bag
    return modules, interfaces, bags


def codes(bag: DiagnosticBag) -> list[str]:
    return [diagnostic.code for diagnostic in bag.diagnostics]


def walk(node: ast.Node):
    yield node
    for child in node.children():
        yield from walk(child)


def nodes_of(module: ast.Module, kind: type) -> list:
    return [node for node in walk(module) if isinstance(node, kind)]


def construct_calls(module: ast.Module) -> list[ast.Call]:
    return [
        call
        for call in nodes_of(module, ast.Call)
        if getattr(call, "call_kind", None) == "construct"
    ]


def construct_call(module: ast.Module, class_name: str) -> ast.Call:
    for call in construct_calls(module):
        if getattr(call, "class_name", None) == class_name:
            return call
    names = [getattr(call, "class_name", None) for call in construct_calls(module)]
    raise AssertionError(
        f"no construct call for {class_name!r}; found {names!r}"
    )


def method_calls(module: ast.Module, method_name: str) -> list[ast.Call]:
    result = []
    for call in nodes_of(module, ast.Call):
        if getattr(call, "call_kind", None) != "method":
            continue
        callee = call.callee
        if isinstance(callee, ast.FieldAccess) and callee.name == method_name:
            result.append(call)
    return result


def field_access(module: ast.Module, obj_name: str, field_name: str) -> ast.FieldAccess:
    for node in nodes_of(module, ast.FieldAccess):
        if node.name != field_name:
            continue
        if isinstance(node.obj, ast.Var) and node.obj.name == obj_name:
            return node
    raise AssertionError(
        f"no field access {obj_name}.{field_name}"
    )


def let_named(module: ast.Module, name: str) -> ast.LetStmt:
    for node in nodes_of(module, ast.LetStmt):
        if node.name == name:
            return node
    raise AssertionError(f"no let binding named {name!r}")


def class_decl(module: ast.Module, name: str) -> ast.ClassDecl:
    for node in nodes_of(module, ast.ClassDecl):
        if node.name == name:
            return node
    raise AssertionError(f"no class {name!r}")


def fn_decl(module: ast.Module, name: str) -> ast.FnDecl:
    for node in nodes_of(module, ast.FnDecl):
        if node.name == name:
            return node
    raise AssertionError(f"no function {name!r}")


# -- test fixtures ----------------------------------------------------------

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

ANIMAL = typesys.NamedType("lib::animal::Animal")
DOG = typesys.NamedType("lib::animal::Dog")


# ---------------------------------------------------------------------------
# Import forms and construction
# ---------------------------------------------------------------------------


class ClassExportImportTests(unittest.TestCase):
    def test_wildcard_import_binds_exported_classes(self) -> None:
        main = prog(
            """
            import * from lib::animal

            fn main() -> Void {
                let a = Animal("cat")
                let d = Dog("rex")
                println(a.speak())
                println(d.describe())
                println(str(d.energy))
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["lib::animal"]), [])
        self.assertEqual(codes(bags["main"]), [])

        animal_call = construct_call(modules["main"], "lib::animal::Animal")
        self.assertEqual(animal_call.init_target, "lib::animal::Animal::init")
        self.assertEqual(animal_call.class_fields, ["name", "energy"])
        self.assertEqual(animal_call.type, ANIMAL)
        self.assertEqual(animal_call.callee.binding_kind, "class")
        self.assertEqual(animal_call.mono_args, [])
        self.assertIsNone(animal_call.mono_key)

        dog_call = construct_call(modules["main"], "lib::animal::Dog")
        self.assertEqual(dog_call.init_target, "lib::animal::Dog::init")
        self.assertEqual(dog_call.class_fields, ["name", "energy"])
        self.assertEqual(dog_call.type, DOG)

        speak = method_calls(modules["main"], "speak")
        self.assertEqual(len(speak), 1)
        self.assertEqual(speak[0].target_name, "lib::animal::Animal::speak")
        self.assertTrue(speak[0].virtual_method)
        self.assertEqual(speak[0].method_name, "speak")
        self.assertTrue(speak[0].is_method_call)
        self.assertEqual(speak[0].receiver_type, ANIMAL)

        describe = method_calls(modules["main"], "describe")
        self.assertEqual(len(describe), 1)
        self.assertEqual(describe[0].target_name, "lib::animal::Animal::describe")
        # `d` is statically a Dog; `describe` is inherited from Animal.
        self.assertEqual(describe[0].receiver_type, DOG)
        self.assertTrue(describe[0].virtual_method)

        energy = field_access(modules["main"], "d", "energy")
        self.assertEqual(energy.field_index, 1)
        self.assertTrue(energy.class_field)
        self.assertEqual(energy.type, typesys.INT)

    def test_qualified_and_aliased_construction(self) -> None:
        main = prog(
            """
            import lib::animal
            import lib::animal as zoo

            fn main() -> Void {
                let a = animal::Animal("cat")
                let d = zoo::Dog("rex")
                println(a.describe())
                println(d.describe())
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        animal_call = construct_call(modules["main"], "lib::animal::Animal")
        self.assertIsInstance(animal_call.callee, ast.Path)
        self.assertEqual(animal_call.callee.binding_kind, "class")
        self.assertEqual(animal_call.callee.type, ANIMAL)
        self.assertEqual(animal_call.init_target, "lib::animal::Animal::init")
        dog_call = construct_call(modules["main"], "lib::animal::Dog")
        self.assertIsInstance(dog_call.callee, ast.Path)
        self.assertEqual(dog_call.init_target, "lib::animal::Dog::init")
        self.assertEqual(dog_call.type, DOG)

    def test_named_import_alias_binds_original_class(self) -> None:
        main = prog(
            """
            import { Animal as Beast } from lib::animal
            import { Dog } from lib::animal

            fn main() -> Void {
                let b = Beast("cat")
                let d = Dog("rex")
                println(b.describe())
                println(d.describe())
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        beast = construct_call(modules["main"], "lib::animal::Animal")
        self.assertIsInstance(beast.callee, ast.Var)
        self.assertEqual(beast.callee.binding_kind, "class")
        self.assertEqual(beast.init_target, "lib::animal::Animal::init")
        dog = construct_call(modules["main"], "lib::animal::Dog")
        self.assertEqual(dog.init_target, "lib::animal::Dog::init")
        # The alias changes the local binding, never the target's name.
        self.assertNotIn("Beast", [c.class_name for c in construct_calls(modules["main"])])

    def test_single_item_path_import_binds_class(self) -> None:
        main = prog(
            """
            import lib::animal::Animal as Beast

            fn main() -> Void {
                let b = Beast("cat")
                println(b.describe())
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        call = construct_call(modules["main"], "lib::animal::Animal")
        self.assertEqual(call.init_target, "lib::animal::Animal::init")

    def test_class_type_annotations_via_named_import_and_qualifier(self) -> None:
        main = prog(
            """
            import lib::animal
            import { Animal, Dog } from lib::animal

            fn make(kind: Str) -> Animal {
                if kind == "dog" {
                    Dog("rex")
                } else {
                    animal::Animal("cat")
                }
            }

            fn main() -> Void {
                let a: Animal = make("cat")
                let pets: [Animal] = [a, animal::Animal("ant"), Dog("rex"), make("dog")]
                for pet in pets {
                    println(pet.speak())
                }
                let b: lib::animal::Animal = animal::Animal("bee")
                println(b.speak())
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        make = fn_decl(modules["main"], "make")
        self.assertEqual(make.ret_type, ANIMAL)
        self.assertEqual(make.param_types, [typesys.STR])
        body_value = make.body.items[-1]
        self.assertIsInstance(body_value, ast.IfExpr)
        self.assertEqual(body_value.type, ANIMAL)
        self.assertEqual(body_value.then.items[-1].type, DOG)
        self.assertEqual(body_value.else_.items[-1].type, ANIMAL)

        a = let_named(modules["main"], "a")
        self.assertEqual(a.type.resolved_type, ANIMAL)
        pets = let_named(modules["main"], "pets")
        self.assertEqual(
            pets.type.resolved_type, typesys.ArrayType(ANIMAL)
        )
        b = let_named(modules["main"], "b")
        self.assertEqual(b.type.resolved_type, ANIMAL)

        for pet in [n for n in nodes_of(modules["main"], ast.ForExpr)]:
            self.assertEqual(pet.iter_kind, "array")
        speak = method_calls(modules["main"], "speak")
        self.assertEqual(len(speak), 2)
        for call in speak:
            self.assertEqual(call.target_name, "lib::animal::Animal::speak")
            self.assertTrue(call.virtual_method)
            self.assertEqual(call.receiver_type, ANIMAL)

    def test_package_module_qualified_and_aliased_classes(self) -> None:
        mathx = 'export fn version() -> Str { return "mathx 1" }\n'
        main = prog(
            """
            import mathx
            import mathx::shapes as sh

            fn main() -> Void {
                let a = mathx::shapes::Shape("square", 4)
                let b = sh::Shape("triangle", 3)
                println(a.describe())
                println(b.describe())
                println(mathx::version())
            }
            """
        )
        modules, _, bags = parse_and_check(
            [
                ("mathx", mathx),
                ("mathx::shapes", SHAPES_LIB),
                ("main", main),
            ]
        )
        for module_path in ("mathx", "mathx::shapes", "main"):
            self.assertEqual(codes(bags[module_path]), [], module_path)
        shape = typesys.NamedType("mathx::shapes::Shape")
        first = construct_call(modules["main"], "mathx::shapes::Shape")
        self.assertEqual(first.init_target, "mathx::shapes::Shape::init")
        self.assertEqual(first.class_fields, ["label", "sides"])
        self.assertEqual(first.type, shape)
        self.assertIsInstance(first.callee, ast.Path)
        self.assertEqual(first.callee.binding_kind, "class")
        describe = method_calls(modules["main"], "describe")
        self.assertEqual(len(describe), 2)
        for call in describe:
            self.assertEqual(call.target_name, "mathx::shapes::Shape::describe")
            self.assertTrue(call.virtual_method)
        version_calls = [
            call
            for call in nodes_of(modules["main"], ast.Call)
            if getattr(call, "call_kind", None) == "fn"
        ]
        self.assertEqual(len(version_calls), 1)
        self.assertEqual(version_calls[0].target_name, "mathx::version")

    def test_package_module_named_and_wildcard_imports(self) -> None:
        named = prog(
            """
            import { Shape } from mathx::shapes

            fn main() -> Void {
                let s = Shape("hexagon", 6)
                println(s.describe())
            }
            """
        )
        wildcard = prog(
            """
            import * from mathx::shapes

            fn main() -> Void {
                let s = Shape("circle", 1)
                println(s.describe())
            }
            """
        )
        modules, interfaces, bags = parse_and_check(
            [
                ("mathx::shapes", SHAPES_LIB),
                ("app_named", named),
                ("app_wild", wildcard),
            ]
        )
        self.assertEqual(codes(bags["mathx::shapes"]), [])
        self.assertEqual(codes(bags["app_named"]), [])
        self.assertEqual(codes(bags["app_wild"]), [])
        for module_path in ("app_named", "app_wild"):
            call = construct_call(modules[module_path], "mathx::shapes::Shape")
            self.assertEqual(call.init_target, "mathx::shapes::Shape::init")
        self.assertEqual(set(interfaces["mathx::shapes"].classes), {"Shape"})
        self.assertIn("HiddenShape", interfaces["mathx::shapes"].private_names)

    def test_interface_exports_class_layout_and_private_names(self) -> None:
        _, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB)]
        )
        self.assertEqual(codes(bags["lib::animal"]), [])
        interface = interfaces["lib::animal"]
        self.assertEqual(set(interface.classes), {"Animal", "Dog"})
        self.assertIn("Secret", interface.private_names)
        animal = interface.classes["Animal"]
        self.assertIsNone(animal.base)
        self.assertEqual(animal.field_names, ("name", "energy"))
        self.assertEqual(
            set(animal.method_map()), {"init", "speak", "describe"}
        )
        dog = interface.classes["Dog"]
        self.assertEqual(dog.base, "lib::animal::Animal")
        self.assertEqual(dog.field_names, ("name", "energy"))
        dog_methods = dog.method_map()
        self.assertEqual(
            set(dog_methods), {"init", "speak", "describe"}
        )
        self.assertEqual(
            dog_methods["speak"].receiver_type, typesys.NamedType("lib::animal::Dog")
        )
        self.assertEqual(
            dog_methods["init"].receiver_type, typesys.NamedType("lib::animal::Dog")
        )
        self.assertEqual(
            dog_methods["describe"].receiver_type,
            typesys.NamedType("lib::animal::Animal"),
        )
        # Interface JSON round-trip preserves class layouts and bases.
        restored = typesys.Interface.from_json(interface.to_json())
        self.assertEqual(restored.classes["Dog"].base, "lib::animal::Animal")
        self.assertEqual(restored.classes["Dog"].field_names, ("name", "energy"))

    def test_wildcard_import_excludes_private_class(self) -> None:
        main = prog(
            """
            import * from lib::animal

            fn main() -> Void {
                let s = Secret(1)
            }
            """
        )
        modules, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertIn("E2002", codes(bags["main"]))
        self.assertEqual(construct_calls(modules["main"]), [])

    def test_private_class_import_reports_e0503(self) -> None:
        main = prog(
            """
            import { Secret } from lib::animal

            fn main() -> Void {
            }
            """
        )
        _, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertIn("E0503", codes(bags["main"]))
        self.assertNotIn("Secret", interfaces["main"].classes)

    def test_class_path_used_as_value_is_not_callable(self) -> None:
        main = prog(
            """
            import lib::animal

            fn main() -> Void {
                let a = animal::Animal
            }
            """
        )
        _, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertIn("E3007", codes(bags["main"]))


# ---------------------------------------------------------------------------
# Inheritance across modules (checker annotations)
# ---------------------------------------------------------------------------


class ClassInheritanceCheckerTests(unittest.TestCase):
    def _cat_main(self) -> str:
        return prog(
            """
            import { Animal } from lib::animal

            export class Cat(Animal) {
                fn init(name: Str) -> Void {
                    super.init(name)
                    self.energy = 90
                }

                fn speak(self) -> Str { return "meow" }
            }

            fn main() -> Void {
                let a: Animal = Cat("tom")
                println(a.speak())
                println(a.describe())
                println(str(a.energy))
                println(str(a is Cat))
                println(str(a is Animal))
            }
            """
        )

    def test_subclass_imported_base_named_import(self) -> None:
        modules, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", self._cat_main())]
        )
        self.assertEqual(codes(bags["lib::animal"]), [])
        self.assertEqual(codes(bags["main"]), [])

        # The exported interface carries the inherited layout and methods.
        cat_sig = interfaces["main"].classes["Cat"]
        self.assertEqual(cat_sig.base, "lib::animal::Animal")
        self.assertEqual(cat_sig.field_names, ("name", "energy"))
        cat_methods = cat_sig.method_map()
        self.assertEqual(set(cat_methods), {"init", "speak", "describe"})
        self.assertEqual(
            cat_methods["init"].receiver_type,
            typesys.NamedType("main::Cat"),
        )
        self.assertEqual(
            cat_methods["speak"].receiver_type,
            typesys.NamedType("main::Cat"),
        )
        self.assertEqual(
            cat_methods["describe"].receiver_type,
            typesys.NamedType("lib::animal::Animal"),
        )

        # Declaration annotations on the subclass.
        cat_decl = class_decl(modules["main"], "Cat")
        self.assertEqual(cat_decl.field_names, ["name", "energy"])
        self.assertIsInstance(cat_decl.base.resolved_type, typesys.NamedType)
        self.assertEqual(cat_decl.base.resolved_type, ANIMAL)
        init_decl = fn_decl(modules["main"], "init")
        self.assertEqual(init_decl.qualified_name, "main::Cat::init")
        self.assertTrue(init_decl.is_method)
        self.assertEqual(
            init_decl.receiver_type, typesys.NamedType("main::Cat")
        )
        self.assertEqual(init_decl.param_types, [typesys.STR])
        speak_decl = fn_decl(modules["main"], "speak")
        self.assertEqual(speak_decl.qualified_name, "main::Cat::speak")

        # Construction and upcast to the imported base.
        cat_call = construct_call(modules["main"], "main::Cat")
        self.assertEqual(cat_call.init_target, "main::Cat::init")
        self.assertEqual(cat_call.class_fields, ["name", "energy"])
        self.assertEqual(cat_call.type, typesys.NamedType("main::Cat"))
        a = let_named(modules["main"], "a")
        self.assertEqual(a.type.resolved_type, ANIMAL)
        self.assertEqual(a.init.type, typesys.NamedType("main::Cat"))

        # `super.init(name)` is a direct (non-virtual) call to the imported base.
        super_calls = [
            call
            for call in nodes_of(modules["main"], ast.Call)
            if isinstance(call.callee, ast.FieldAccess)
            and isinstance(call.callee.obj, ast.SuperExpr)
        ]
        self.assertEqual(len(super_calls), 1)
        super_call = super_calls[0]
        self.assertEqual(super_call.target_name, "lib::animal::Animal::init")
        self.assertTrue(super_call.is_method_call)
        self.assertFalse(super_call.virtual_method)

        # Calls through the base-typed binding target the base method and are
        # dispatched virtually.
        a_speak = [
            call
            for call in method_calls(modules["main"], "speak")
            if call.receiver_type == ANIMAL
        ]
        self.assertEqual(len(a_speak), 1)
        self.assertEqual(a_speak[0].target_name, "lib::animal::Animal::speak")
        self.assertTrue(a_speak[0].virtual_method)
        a_describe = [
            call
            for call in method_calls(modules["main"], "describe")
            if call.receiver_type == ANIMAL
        ]
        self.assertEqual(len(a_describe), 1)
        self.assertEqual(
            a_describe[0].target_name, "lib::animal::Animal::describe"
        )
        self.assertTrue(a_describe[0].virtual_method)

        # Inherited field index and assignment through `self`.
        energy = field_access(modules["main"], "a", "energy")
        self.assertEqual(energy.field_index, 1)
        self.assertTrue(energy.class_field)
        self_energy = field_access(modules["main"], "self", "energy")
        self.assertEqual(self_energy.field_index, 1)
        self.assertTrue(self_energy.class_field)
        assigns = nodes_of(modules["main"], ast.Assign)
        self.assertEqual(len(assigns), 1)
        self.assertEqual(assigns[0].target, self_energy)

        # Cross-module `is` tests resolve to class descriptors.
        tests = {
            node.target_type: node
            for node in nodes_of(modules["main"], ast.TypeTest)
        }
        self.assertIn(typesys.NamedType("main::Cat"), tests)
        self.assertIn(ANIMAL, tests)
        self.assertEqual(
            tests[typesys.NamedType("main::Cat")].test_desc,
            ["class", "main::Cat"],
        )
        self.assertEqual(tests[ANIMAL].test_desc, ["class", "lib::animal::Animal"])

    def test_subclass_imported_base_module_alias(self) -> None:
        main = prog(
            """
            import lib::animal

            export class Cat(animal::Animal) {
                fn init(name: Str) -> Void {
                    super.init(name)
                }

                fn speak(self) -> Str { return "meow" }
            }

            fn main() -> Void {
                let a: animal::Animal = Cat("tom")
                println(a.speak())
                println(a.describe())
                println(str(a.energy))
            }
            """
        )
        modules, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        cat_sig = interfaces["main"].classes["Cat"]
        self.assertEqual(cat_sig.base, "lib::animal::Animal")
        self.assertEqual(cat_sig.field_names, ("name", "energy"))
        a = let_named(modules["main"], "a")
        self.assertEqual(a.type.resolved_type, ANIMAL)
        self.assertEqual(a.init.type, typesys.NamedType("main::Cat"))
        a_speak = [
            call
            for call in method_calls(modules["main"], "speak")
            if call.receiver_type == ANIMAL
        ]
        self.assertEqual(len(a_speak), 1)
        self.assertEqual(a_speak[0].target_name, "lib::animal::Animal::speak")
        self.assertTrue(a_speak[0].virtual_method)
        energy = field_access(modules["main"], "a", "energy")
        self.assertEqual(energy.field_index, 1)

    def test_three_level_inheritance_with_imported_chain(self) -> None:
        main = prog(
            """
            import lib::animal

            export class Puppy(animal::Dog) {
                fn speak(self) -> Str { return "yip" }
            }

            fn main() -> Void {
                let p: animal::Animal = Puppy("pip")
                println(p.speak())
                println(p.describe())
                println(str(p.energy))
                println(str(p is animal::Dog))
                println(str(p is Puppy))
            }
            """
        )
        modules, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertEqual(codes(bags["main"]), [])
        puppy = interfaces["main"].classes["Puppy"]
        self.assertEqual(puppy.base, "lib::animal::Dog")
        self.assertEqual(puppy.field_names, ("name", "energy"))
        methods = puppy.method_map()
        self.assertEqual(
            methods["init"].receiver_type, DOG
        )
        self.assertEqual(
            methods["speak"].receiver_type,
            typesys.NamedType("main::Puppy"),
        )
        self.assertEqual(
            methods["describe"].receiver_type, ANIMAL
        )
        call = construct_call(modules["main"], "main::Puppy")
        self.assertEqual(call.init_target, "lib::animal::Dog::init")
        self.assertEqual(call.class_fields, ["name", "energy"])
        tests = {
            node.target_type: node
            for node in nodes_of(modules["main"], ast.TypeTest)
        }
        self.assertEqual(tests[DOG].test_desc, ["class", "lib::animal::Dog"])
        self.assertEqual(
            tests[typesys.NamedType("main::Puppy")].test_desc,
            ["class", "main::Puppy"],
        )

    def test_exported_subclass_imported_by_another_module(self) -> None:
        base = prog(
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
        app = prog(
            """
            import { Cat } from main
            import { Animal } from lib::animal

            fn main() -> Void {
                let c = Cat("tom")
                let a: Animal = c
                println(c.speak())
                println(c.describe())
                println(str(c.energy))
                println(str(a is Cat))
            }
            """
        )
        modules, interfaces, bags = parse_and_check(
            [
                ("lib::animal", ANIMAL_LIB),
                ("main", base),
                ("app", app),
            ]
        )
        self.assertEqual(codes(bags["main"]), [])
        self.assertEqual(codes(bags["app"]), [])
        cat_call = construct_call(modules["app"], "main::Cat")
        self.assertEqual(cat_call.init_target, "main::Cat::init")
        self.assertEqual(cat_call.class_fields, ["name", "energy"])
        self.assertEqual(cat_call.type, typesys.NamedType("main::Cat"))
        c_speak = method_calls(modules["app"], "speak")[0]
        self.assertEqual(c_speak.target_name, "main::Cat::speak")
        self.assertTrue(c_speak.virtual_method)
        c_describe = method_calls(modules["app"], "describe")[0]
        self.assertEqual(c_describe.target_name, "lib::animal::Animal::describe")
        self.assertTrue(c_describe.virtual_method)
        energy = field_access(modules["app"], "c", "energy")
        self.assertEqual(energy.field_index, 1)
        a = let_named(modules["app"], "a")
        self.assertEqual(a.type.resolved_type, ANIMAL)
        self.assertEqual(a.init.type, typesys.NamedType("main::Cat"))


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------


class ClassDiagnosticTests(unittest.TestCase):
    def test_unresolved_base_reports_e2003(self) -> None:
        main = prog(
            """
            import { Animal } from lib::animal

            class Bad(Missing) {
            }
            """
        )
        _, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        self.assertIn("E2003", codes(bags["main"]))
        self.assertNotIn("Traceback", "\n".join(codes(bags["main"])))

    def test_struct_cannot_be_a_base_class(self) -> None:
        main = prog(
            """
            struct Point {
                x: Int,
                y: Int,
            }

            class Bad(Point) {
            }
            """
        )
        _, _, bags = parse_and_check([("main", main)])
        self.assertIn("E2003", codes(bags["main"]))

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
        _, _, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB), ("main", main)]
        )
        found = codes(bags["main"])
        self.assertIn("E3006", found)
        self.assertIn("E2015", found)
        self.assertIn("E2009", found)
        self.assertIn("E3005", found)

    def test_import_all_respects_export_visibility(self) -> None:
        _, interfaces, bags = parse_and_check(
            [("lib::animal", ANIMAL_LIB)]
        )
        self.assertEqual(codes(bags["lib::animal"]), [])
        interface = interfaces["lib::animal"]
        self.assertNotIn("Secret", interface.classes)
        self.assertIn("Secret", interface.private_names)


if __name__ == "__main__":
    unittest.main()

"""Unit tests for the v0.2.4 pre-release collaboration features.

Covers:

* direct class function calls (``Class::fn(...)``, ``module::Class::fn(...)``);
* ``team`` namespaces (static members, sibling calls, imports, visibility);
* ``together { share ... }`` tuple expressions and ``share`` diagnostics;
* diagnostics E2021-E2024, formatter/AST-dump smoke tests and end-to-end runs.

Some tests drive the real parser/checker in-process; runtime behaviour is
checked through the CLI in throw-away temporary projects.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent

from larkin import ast, lsp, typesys
from larkin.astdump import dump_ast_json
from larkin.checker import check_module
from larkin.diag import DiagnosticBag
from larkin.fmt import format_source
from larkin.parser import parse_source
from larkin.project import FormatOptions
from larkin.tokens import KEYWORDS
from tests.integration import util

__all__ = [
    "TokenAndSurfaceTests",
    "StaticCallCheckerTests",
    "TeamCheckerTests",
    "TogetherCheckerTests",
    "CollabRuntimeTests",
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
    """Parse and check modules given in dependency order."""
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


def error_codes(bag: DiagnosticBag) -> list[str]:
    return [code for code in codes(bag) if code.startswith("E")]


def diagnostics(bag: DiagnosticBag, code: str) -> list:
    return [diagnostic for diagnostic in bag.diagnostics if diagnostic.code == code]


def walk(node: ast.Node):
    yield node
    for child in node.children():
        yield from walk(child)


def nodes_of(module: ast.Module, kind: type) -> list:
    return [node for node in walk(module) if isinstance(node, kind)]


def calls(module: ast.Module, kind: str | None = None) -> list[ast.Call]:
    result = [node for node in nodes_of(module, ast.Call)]
    if kind is not None:
        result = [
            call for call in result if getattr(call, "call_kind", None) == kind
        ]
    return result


def static_calls(module: ast.Module) -> list[ast.Call]:
    return [
        call
        for call in nodes_of(module, ast.Call)
        if getattr(call, "static_receiver", False)
    ]


def method_calls(module: ast.Module, name: str) -> list[ast.Call]:
    result = []
    for call in calls(module, "method"):
        callee = call.callee
        if isinstance(callee, ast.FieldAccess) and callee.name == name:
            result.append(call)
    return result


def fn_decl(module: ast.Module, name: str) -> ast.FnDecl:
    for node in nodes_of(module, ast.FnDecl):
        if node.name == name:
            return node
    raise AssertionError(f"no function {name!r}")


def class_decl(module: ast.Module, name: str) -> ast.ClassDecl:
    for node in nodes_of(module, ast.ClassDecl):
        if node.name == name:
            return node
    raise AssertionError(f"no class/team {name!r}")


def together_nodes(module: ast.Module) -> list[ast.TogetherExpr]:
    return nodes_of(module, ast.TogetherExpr)


def share_nodes(module: ast.Module) -> list[ast.ShareExpr]:
    return nodes_of(module, ast.ShareExpr)


# ---------------------------------------------------------------------------
# Tokens, parser surface, AST dump and formatter
# ---------------------------------------------------------------------------


class TokenAndSurfaceTests(unittest.TestCase):
    def test_new_keywords_registered(self) -> None:
        for word in ("team", "together", "share"):
            self.assertIn(word, KEYWORDS)
            self.assertIn(word, lsp._KEYWORDS)
            self.assertIn(word, lsp._KEYWORD_HELP)

    def test_together_parses_to_ast(self) -> None:
        source = prog(
            """
            fn main() -> Void {
                let pair = together { share 1; share "two" }
                println(str(pair.0))
            }
            """
        )
        bag = DiagnosticBag()
        module = parse_source(source, "<test>.lk", "main", bag)
        self.assertEqual(codes(bag), [])
        together = together_nodes(module)
        self.assertEqual(len(together), 1)
        node = together[0]
        self.assertEqual(len(node.shares), 2)
        self.assertTrue(all(isinstance(s, ast.ShareExpr) for s in node.shares))
        first, second = node.shares
        self.assertIsInstance(first.value, ast.IntLit)
        self.assertEqual(first.value.value, 1)
        self.assertIsInstance(second.value, ast.StrLit)
        self.assertEqual(second.value.value, "two")

    def test_share_outside_parses_to_share_expr(self) -> None:
        source = prog(
            """
            fn main() -> Void {
                let x = share 5
            }
            """
        )
        bag = DiagnosticBag()
        module = parse_source(source, "<test>.lk", "main", bag)
        self.assertEqual(codes(bag), [])
        shares = share_nodes(module)
        self.assertEqual(len(shares), 1)
        self.assertIsInstance(shares[0].value, ast.IntLit)

    def test_team_parses_to_class_decl(self) -> None:
        source = prog(
            """
            export team Math {
                fn square(n: Int) -> Int { return n * n }

                fn pair(n: Int) -> Int { return square(n) + square(n) }
            }
            """
        )
        bag = DiagnosticBag()
        module = parse_source(source, "<test>.lk", "main", bag)
        self.assertEqual(codes(bag), [])
        team = class_decl(module, "Math")
        self.assertTrue(team.is_team)
        self.assertTrue(team.exported)
        self.assertIsNone(team.base)
        self.assertEqual(team.fields, [])
        self.assertEqual([m.name for m in team.methods], ["square", "pair"])
        # Team functions get the implicit receiver slot like class methods.
        for method in team.methods:
            self.assertEqual(method.params[0].name, "self")
        # Ordinary classes keep is_team == False.
        plain_bag = DiagnosticBag()
        plain = parse_source(
            "class Plain {\n    fn a() -> Void { }\n}\n",
            "<test>.lk",
            "main",
            plain_bag,
        )
        self.assertEqual(codes(plain_bag), [])
        self.assertFalse(class_decl(plain, "Plain").is_team)

    def test_team_only_accepts_fn_members(self) -> None:
        bag = DiagnosticBag()
        parse_source(
            "team Bad {\n    let x: Int\n}\n", "<test>.lk", "main", bag
        )
        errors = diagnostics(bag, "E1001")
        self.assertTrue(errors)
        self.assertEqual(errors[0].args.get("expected"), "`fn`")

    def test_astdump_smoke_for_team_and_together(self) -> None:
        source = prog(
            """
            export team Tools {
                fn inc(n: Int) -> Int { return n + 1 }
            }

            fn main() -> Void {
                let pair = together { share Tools::inc(1); share 2 }
                println(str(pair.0))
            }
            """
        )
        bag = DiagnosticBag()
        module = parse_source(source, "<test>.lk", "main", bag)
        self.assertEqual(codes(bag), [])
        text = dump_ast_json(module)
        data = json.loads(text)
        self.assertEqual(data["kind"], "Module")
        self.assertIn('"TogetherExpr"', text)
        self.assertIn('"ShareExpr"', text)
        self.assertIn('"is_team": true', text)

    def test_formatter_keeps_new_syntax(self) -> None:
        source = prog(
            """
            team Tools {
                fn inc(n: Int) -> Int { return n + 1 }
            }

            fn main() -> Void {
                let pair = together {
                    share Tools::inc(1)
                    share 2
                }
                println(str(pair.0))
            }
            """
        )
        options = FormatOptions()
        first = format_source(source, "<test>.lk", options)
        self.assertFalse(first.changed, first.text)
        second = format_source(first.text, "<test>.lk", options)
        self.assertEqual(second.text, first.text)
        self.assertFalse(second.changed)

    def test_formatter_normalizes_together_spacing(self) -> None:
        source = "fn main() -> Void {\n    let pair = together{share 1;share 2}\n    println(str(pair.0))\n}\n"
        result = format_source(source, "<test>.lk", FormatOptions())
        self.assertIn("together { share 1; share 2 }", result.text)
        again = format_source(result.text, "<test>.lk", FormatOptions())
        self.assertFalse(again.changed)
        self.assertEqual(again.text, result.text)


# ---------------------------------------------------------------------------
# Static class function calls (checker)
# ---------------------------------------------------------------------------

STATIC_CLASS_LIB = prog(
    """
    export class foo {
        let value: Int

        fn init(value: Int) -> Void {
            self.value = value
        }

        fn get(self) -> Int { return self.value }

        fn a() -> Void { println("a") }

        fn add(x: Int, y: Int) -> Int { return x + y }

        fn id[T](value: T) -> T { return value }
    }
    """
)


class StaticCallCheckerTests(unittest.TestCase):
    def test_class_member_static_flags(self) -> None:
        modules, interfaces, bags = parse_and_check(
            [("lib", STATIC_CLASS_LIB)]
        )
        self.assertEqual(codes(bags["lib"]), [])
        signature = interfaces["lib"].classes["foo"]
        methods = signature.method_map()
        self.assertTrue(methods["a"].static)
        self.assertTrue(methods["add"].static)
        self.assertTrue(methods["id"].static)
        self.assertFalse(methods["init"].static)
        self.assertFalse(methods["get"].static)
        self.assertFalse(signature.is_team)
        # `init` is never static even though its name is not `self`-using.
        foo_decl = class_decl(modules["lib"], "foo")
        init_decl = next(m for m in foo_decl.methods if m.name == "init")
        self.assertFalse(init_decl.is_static)
        a_decl = next(m for m in foo_decl.methods if m.name == "a")
        self.assertTrue(a_decl.is_static)
        self.assertEqual(a_decl.qualified_name, "lib::foo::a")
        # Interface JSON round-trips the static flag.
        restored = typesys.Interface.from_json(interfaces["lib"].to_json())
        self.assertTrue(restored.classes["foo"].method_map()["a"].static)
        self.assertFalse(restored.classes["foo"].method_map()["init"].static)

    def test_static_call_import_forms(self) -> None:
        apps = {
            "app_mod": "import lib\n",
            "app_alias": "import lib as l\n",
            "app_named": "import { foo } from lib\n",
            "app_named_alias": "import { foo as bar } from lib\n",
            "app_wild": "import * from lib\n",
        }
        bodies = {
            "app_mod": "lib::foo::a()",
            "app_alias": "l::foo::a()",
            "app_named": "foo::a()",
            "app_named_alias": "bar::a()",
            "app_wild": "foo::a()",
        }
        specs: list[tuple[str, str]] = [("lib", STATIC_CLASS_LIB)]
        for name, header in apps.items():
            specs.append(
                (name, header + "\nfn main() -> Void {\n    " + bodies[name] + "\n}\n")
            )
        modules, _, bags = parse_and_check(specs)
        for name in apps:
            with self.subTest(app=name):
                self.assertEqual(codes(bags[name]), [])
                calls_found = static_calls(modules[name])
                self.assertEqual(len(calls_found), 1)
                call = calls_found[0]
                self.assertEqual(call.call_kind, "fn")
                self.assertTrue(call.static_receiver)
                self.assertEqual(call.target_name, "lib::foo::a")
                self.assertEqual(call.mono_key, "lib::foo::a")
                self.assertFalse(call.is_method_call)
                self.assertIsInstance(call.callee, ast.Path)
                self.assertEqual(call.callee.binding_kind, "fn")
                self.assertEqual(call.callee.fn_name, "lib::foo::a")
                self.assertIsNone(call.receiver_type)

    def test_local_static_call_annotations(self) -> None:
        main = prog(
            """
            class foo {
                fn a() -> Void { println("a") }

                fn add(x: Int, y: Int) -> Int { return x + y }
            }

            fn main() -> Void {
                foo::a()
                println(str(foo::add(2, 3)))
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        self.assertEqual(codes(bags["main"]), [])
        static = static_calls(modules["main"])
        self.assertEqual(
            sorted(call.target_name for call in static),
            ["main::foo::a", "main::foo::add"],
        )
        for call in static:
            self.assertEqual(call.call_kind, "fn")
            self.assertTrue(call.static_receiver)
            self.assertEqual(call.mono_key, call.target_name)
            self.assertFalse(call.is_method_call)

    def test_inherited_and_overridden_static_calls(self) -> None:
        main = prog(
            """
            class Base {
                fn tag() -> Str { return "base" }

                fn twice(n: Int) -> Int { return n + n }

                fn label(self) -> Str { return "base:" + self.tag() }
            }

            class Sub(Base) {
                fn extra() -> Int { return 7 }
            }

            class Over(Base) {
                fn tag() -> Str { return "over" }
            }

            fn main() -> Void {
                println(Sub::tag())
                println(str(Sub::twice(4)))
                println(str(Sub::extra()))
                println(Over::tag())
                println(Base::tag())
                println(Sub::label())
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        # `Sub::label` is inherited from Base and uses `self`: E2021.
        e2021 = diagnostics(bags["main"], "E2021")
        self.assertEqual(len(e2021), 1)
        self.assertEqual(e2021[0].args.get("name"), "label")
        self.assertEqual(e2021[0].args.get("class"), "Sub")
        static = static_calls(modules["main"])
        targets = [call.target_name for call in static]
        # Inherited static members resolve to the declaring class.
        self.assertIn("main::Base::tag", targets)
        self.assertIn("main::Base::twice", targets)
        self.assertIn("main::Sub::extra", targets)
        # An override resolves to the overriding class.
        self.assertIn("main::Over::tag", targets)
        self.assertEqual(targets.count("main::Base::tag"), 2)
        for call in static:
            self.assertEqual(call.call_kind, "fn")
            self.assertTrue(call.static_receiver)
        # The non-static call site is not marked as a static call.
        self.assertNotIn("main::Sub::label", targets)

    def test_init_and_self_using_methods_are_e2021(self) -> None:
        main = prog(
            """
            class Box {
                let value: Int

                fn init(v: Int) -> Void { self.value = v }

                fn get(self) -> Int { return self.value }

                fn tag() -> Str { return "box" }
            }

            class Base {
                fn tag() -> Str { return "base" }
            }

            class Sub(Base) {
                fn via_super() -> Str { return super.tag() }
            }

            fn main() -> Void {
                let a = Box::init(1)
                let b = Box::get()
                let c = Box::tag()
                let d = Sub::via_super()
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        found = diagnostics(bags["main"], "E2021")
        self.assertEqual(len(found), 3)
        names = sorted(diag.args.get("name") for diag in found)
        self.assertEqual(names, ["get", "init", "via_super"])
        for diag in found:
            self.assertIn("class", diag.args)
            self.assertNotIn("Traceback", str(diag.args))
        # `Box::init` and `Box::get` are class `Box`; the super user is `Sub`.
        by_name = {diag.args.get("name"): diag for diag in found}
        self.assertEqual(by_name["init"].args.get("class"), "Box")
        self.assertEqual(by_name["get"].args.get("class"), "Box")
        self.assertEqual(by_name["via_super"].args.get("class"), "Sub")
        # The legal static call is still annotated.
        legal = [
            call
            for call in static_calls(modules["main"])
            if call.target_name == "main::Box::tag"
        ]
        self.assertEqual(len(legal), 1)

    def test_static_call_arguments_and_generics(self) -> None:
        main = prog(
            """
            class foo {
                fn a() -> Void { println("a") }

                fn add(x: Int, y: Int) -> Int { return x + y }

                fn id[T](value: T) -> T { return value }
            }

            fn main() -> Void {
                let bad1 = foo::add(1)
                let bad2 = foo::add(1, "x")
                let bad3 = foo::a(1)
                let g1 = foo::id(5)
                let g2 = foo::id[Str]("x")
                let bad4 = foo::id[Int, Str](1)
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        found = codes(bags["main"])
        self.assertIn("E3005", found)
        self.assertIn("E3006", found)
        self.assertIn("E3016", found)
        self.assertEqual(found.count("E3005"), 2)
        # Generic static calls are monomorphised like other calls.
        generic = [
            call
            for call in static_calls(modules["main"])
            if call.target_name == "main::foo::id"
        ]
        keys = sorted(call.mono_key for call in generic if call.mono_key)
        # The bad4 call (wrong explicit arity) still binds T=Int from its
        # argument, so two $Int calls exist alongside the explicit $Str call.
        self.assertEqual(
            keys,
            ["main::foo::id$Int", "main::foo::id$Int", "main::foo::id$Str"],
        )
        int_calls = [
            call for call in generic if call.mono_key == "main::foo::id$Int"
        ]
        str_calls = [
            call for call in generic if call.mono_key == "main::foo::id$Str"
        ]
        for call in int_calls:
            self.assertEqual(call.mono_args, [typesys.INT])
        for call in str_calls:
            self.assertEqual(call.mono_args, [typesys.STR])
        for call in generic:
            self.assertTrue(call.static_receiver)

    def test_unknown_class_member_reports_e2002(self) -> None:
        main = prog(
            """
            class foo {
                fn a() -> Void { println("a") }
            }

            fn main() -> Void {
                foo::missing()
            }
            """
        )
        _, _, bags = parse_and_check([("main", main)])
        self.assertIn("E2002", codes(bags["main"]))
        self.assertNotIn("E2021", codes(bags["main"]))


# ---------------------------------------------------------------------------
# Teams (checker)
# ---------------------------------------------------------------------------


class TeamCheckerTests(unittest.TestCase):
    def test_team_signature_and_sibling_calls(self) -> None:
        main = prog(
            """
            export team Math {
                fn square(n: Int) -> Int { return n * n }

                fn sum_squares(a: Int, b: Int) -> Int {
                    return square(a) + square(b)
                }

                fn label() -> Str { return "math" }
            }

            fn main() -> Void {
                println(str(Math::square(5)))
                println(str(Math::sum_squares(3, 4)))
                println(Math::label())
            }
            """
        )
        modules, interfaces, bags = parse_and_check([("main", main)])
        self.assertEqual(codes(bags["main"]), [])
        signature = interfaces["main"].classes["Math"]
        self.assertTrue(signature.is_team)
        self.assertIsNone(signature.base)
        self.assertEqual(signature.fields, ())
        methods = signature.method_map()
        self.assertEqual(set(methods), {"square", "sum_squares", "label"})
        for method in methods.values():
            self.assertTrue(method.static)
        self.assertEqual(
            methods["square"].receiver_type,
            typesys.NamedType("main::Math"),
        )
        restored = typesys.Interface.from_json(
            interfaces["main"].to_json()
        )
        self.assertTrue(restored.classes["Math"].is_team)
        self.assertTrue(restored.classes["Math"].method_map()["square"].static)

        static = static_calls(modules["main"])
        targets = sorted(call.target_name for call in static)
        self.assertEqual(
            targets,
            [
                "main::Math::label",
                "main::Math::square",
                "main::Math::square",
                "main::Math::square",
                "main::Math::sum_squares",
            ],
        )
        # The two sibling calls live inside sum_squares.
        sibling_calls = static_calls(
            fn_decl(modules["main"], "sum_squares")
        )
        self.assertEqual(len(sibling_calls), 2)
        for call in sibling_calls:
            self.assertEqual(call.target_name, "main::Math::square")
            self.assertTrue(call.static_receiver)
            self.assertIsInstance(call.callee, ast.Var)
            self.assertEqual(call.callee.binding_kind, "fn")
            self.assertEqual(call.callee.fn_name, "main::Math::square")
        # The recursive sibling inside sum_squares is a Var call annotated
        # with the qualified target.
        sum_decl = fn_decl(modules["main"], "sum_squares")
        self.assertEqual(sum_decl.qualified_name, "main::Math::sum_squares")
        self.assertTrue(sum_decl.is_static)

    def test_team_cross_module_import_forms(self) -> None:
        lib = prog(
            """
            export team Tools {
                fn inc(n: Int) -> Int { return n + 1 }

                fn inc_twice(n: Int) -> Int { return inc(inc(n)) }
            }
            """
        )
        apps = {
            "app_mod": "import pkg::sub\n",
            "app_alias": "import pkg::sub as ps\n",
            "app_named": "import { Tools } from pkg::sub\n",
            "app_named_alias": "import { Tools as T } from pkg::sub\n",
            "app_wild": "import * from pkg::sub\n",
        }
        bodies = {
            "app_mod": "sub::Tools::inc(41)",
            "app_alias": "ps::Tools::inc(41)",
            "app_named": "Tools::inc(41)",
            "app_named_alias": "T::inc(41)",
            "app_wild": "Tools::inc(41)",
        }
        specs: list[tuple[str, str]] = [("pkg::sub", lib)]
        for name, header in apps.items():
            specs.append(
                (name, header + "\nfn main() -> Void {\n    println(str(" + bodies[name] + "))\n}\n")
            )
        modules, interfaces, bags = parse_and_check(specs)
        self.assertEqual(codes(bags["pkg::sub"]), [])
        self.assertTrue(interfaces["pkg::sub"].classes["Tools"].is_team)
        for name in apps:
            with self.subTest(app=name):
                self.assertEqual(codes(bags[name]), [])
                static = static_calls(modules[name])
                self.assertEqual(len(static), 1)
                call = static[0]
                self.assertEqual(call.target_name, "pkg::sub::Tools::inc")
                self.assertEqual(call.mono_key, "pkg::sub::Tools::inc")
                self.assertTrue(call.static_receiver)
                self.assertEqual(call.call_kind, "fn")
        # Sibling call inside the imported team still targets Tools::inc twice.
        lib_module = modules["pkg::sub"]
        siblings = static_calls(fn_decl(lib_module, "inc_twice"))
        self.assertEqual(len(siblings), 2)
        for call in siblings:
            self.assertEqual(call.target_name, "pkg::sub::Tools::inc")

    def test_team_visibility_and_private_import(self) -> None:
        lib = prog(
            """
            export team Public {
                fn a() -> Int { return 1 }
            }

            team Hidden {
                fn b() -> Int { return 2 }
            }
            """
        )
        names_import = prog(
            """
            import { Hidden } from lib

            fn main() -> Void {
                println(str(Hidden::b()))
            }
            """
        )
        wildcard_import = prog(
            """
            import * from lib

            fn main() -> Void {
                println(str(Hidden::b()))
            }
            """
        )
        _, interfaces, bags = parse_and_check(
            [
                ("lib", lib),
                ("app_named", names_import),
                ("app_wild", wildcard_import),
            ]
        )
        self.assertEqual(codes(bags["lib"]), [])
        self.assertEqual(set(interfaces["lib"].classes), {"Public"})
        self.assertIn("Hidden", interfaces["lib"].private_names)
        self.assertIn("E0503", codes(bags["app_named"]))
        self.assertIn("E2002", codes(bags["app_wild"]))

    def test_team_function_using_self_is_not_callable(self) -> None:
        main = prog(
            """
            team Weird {
                fn a() -> Int { return 1 }

                fn b() -> Int { return self.a() }

                fn c() -> Int { return b() }
            }

            fn main() -> Void {
                println(str(Weird::a()))
                println(str(Weird::b()))
                println(str(Weird::c()))
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        found = diagnostics(bags["main"], "E2021")
        names = sorted(diag.args.get("name") for diag in found)
        # `Weird::b()` is non-static (uses self); the sibling call `b()` inside
        # `c` is also E2021 because `b` is not a static member.
        self.assertEqual(names, ["b", "b"])
        for diag in found:
            self.assertEqual(diag.args.get("class"), "Weird")
        weird = class_decl(modules["main"], "Weird")
        flags = {m.name: m.is_static for m in weird.methods}
        # `c` itself does not mention self/super, so its own member flag is
        # static; the non-static sibling call inside it is still E2021.
        self.assertEqual(flags, {"a": True, "b": False, "c": True})
        targets = [call.target_name for call in static_calls(modules["main"])]
        self.assertEqual(targets, ["main::Weird::a", "main::Weird::c"])

    def test_team_is_not_a_type_value_or_constructor(self) -> None:
        main = prog(
            """
            team T {
                fn a() -> Int { return 1 }
            }

            fn main() -> Void {
                let _t = T()
                let _x: T = _t
                let _y = T
                let _z: [T] = []
            }
            """
        )
        _, _, bags = parse_and_check([("main", main)])
        found = diagnostics(bags["main"], "E2024")
        self.assertEqual(len(found), 4)
        for diag in found:
            self.assertEqual(diag.args.get("name"), "T")
        self.assertEqual(
            [code for code in error_codes(bags["main"])],
            ["E2024", "E2024", "E2024", "E2024"],
        )

    def test_imported_team_is_not_a_type_or_constructor(self) -> None:
        lib = prog(
            """
            export team Remote {
                fn ping() -> Str { return "pong" }
            }
            """
        )
        app = prog(
            """
            import { Remote } from lib

            fn main() -> Void {
                let _r = Remote()
                let _x: Remote = _r
                println(Remote::ping())
            }
            """
        )
        modules, _, bags = parse_and_check([("lib", lib), ("app", app)])
        self.assertEqual(codes(bags["lib"]), [])
        found = diagnostics(bags["app"], "E2024")
        self.assertEqual(len(found), 2)
        for diag in found:
            self.assertEqual(diag.args.get("name"), "Remote")
        # The static member call itself is legal.
        static = static_calls(modules["app"])
        self.assertEqual(len(static), 1)
        self.assertEqual(static[0].target_name, "lib::Remote::ping")

    def test_team_and_class_duplicate_name(self) -> None:
        main = prog(
            """
            team Foo {
                fn a() -> Void { }
            }

            class Foo {
            }
            """
        )
        _, _, bags = parse_and_check([("main", main)])
        duplicates = diagnostics(bags["main"], "E2004")
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0].args.get("name"), "Foo")


# ---------------------------------------------------------------------------
# together / share (checker)
# ---------------------------------------------------------------------------


class TogetherCheckerTests(unittest.TestCase):
    def test_together_type_and_tuple_access(self) -> None:
        main = prog(
            """
            fn main() -> Void {
                let pair = together { share 1; share "x" }
                println(str(pair.0))
                println(pair.1)
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        self.assertEqual(codes(bags["main"]), [])
        together = together_nodes(modules["main"])
        self.assertEqual(len(together), 1)
        self.assertEqual(
            together[0].type, typesys.TupleType((typesys.INT, typesys.STR))
        )
        self.assertEqual(
            together[0].shares[0].type, typesys.INT
        )
        self.assertEqual(
            together[0].shares[1].type, typesys.STR
        )
        # tuple element access is annotated with the tuple index
        fields = nodes_of(modules["main"], ast.FieldAccess)
        tuple_fields = {
            node.name: node for node in fields if getattr(node, "tuple_index", None) is not None
        }
        self.assertEqual(tuple_fields["0"].tuple_index, 0)
        self.assertEqual(tuple_fields["0"].type, typesys.INT)
        self.assertEqual(tuple_fields["1"].tuple_index, 1)
        self.assertEqual(tuple_fields["1"].type, typesys.STR)

    def test_together_destructuring_and_nesting(self) -> None:
        main = prog(
            """
            fn main() -> Void {
                let (a, b) = together { share 1; share 2 }
                println(str(a + b))
                let nested = together {
                    share together { share 1; share 2 }
                    share 3
                }
                println(str(nested.0.1) + str(nested.1))
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        self.assertEqual(codes(bags["main"]), [])
        together = together_nodes(modules["main"])
        self.assertEqual(len(together), 3)
        simple, outer, inner = together
        self.assertEqual(
            simple.type, typesys.TupleType((typesys.INT, typesys.INT))
        )
        self.assertEqual(
            outer.type,
            typesys.TupleType(
                (typesys.TupleType((typesys.INT, typesys.INT)), typesys.INT)
            ),
        )
        self.assertEqual(
            inner.type, typesys.TupleType((typesys.INT, typesys.INT))
        )

    def test_together_expected_tuple_and_nil_context(self) -> None:
        main = prog(
            """
            fn main() -> Void {
                let good: (Int, Str) = together { share 1; share "x" }
                println(good.1)
                let opt: (Int?, Int) = together { share nil; share 2 }
                println(str(opt.1))
                let _bad: (Int, Int) = together { share 1; share "x" }
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        self.assertEqual(
            [code for code in error_codes(bags["main"])], ["E3001"]
        )
        mismatch = diagnostics(bags["main"], "E3001")[0]
        self.assertEqual(mismatch.args.get("expected"), "(Int, Int)")
        self.assertEqual(mismatch.args.get("found"), "(Int, Str)")
        # `nil` was checked against the expected optional element type: no E3017.
        self.assertNotIn("E3017", codes(bags["main"]))
        together = together_nodes(modules["main"])
        self.assertEqual(
            together[1].shares[0].type, typesys.NIL
        )

    def test_together_requires_two_shares_e2022(self) -> None:
        main = prog(
            """
            fn main() -> Void {
                let _empty = together { }
                let _single = together { share 1 }
                let _checked = together { share missing }
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        found = diagnostics(bags["main"], "E2022")
        self.assertEqual(len(found), 3)
        self.assertIn("E2001", codes(bags["main"]))
        together = together_nodes(modules["main"])
        self.assertEqual(len(together), 3)
        for node in together:
            self.assertEqual(node.type, typesys.ErrorType())

    def test_share_outside_together_e2023(self) -> None:
        main = prog(
            """
            fn helper() -> Void {
                share println("x")
            }

            fn main() -> Void {
                let _a = share 1
                let _b = share missing
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        found = diagnostics(bags["main"], "E2023")
        self.assertEqual(len(found), 3)
        self.assertIn("E2001", codes(bags["main"]))
        shares = share_nodes(modules["main"])
        self.assertEqual(len(shares), 3)
        for node in shares:
            self.assertEqual(node.type, typesys.ErrorType())

    def test_together_non_share_item_reports_e1001(self) -> None:
        main = prog(
            """
            fn main() -> Void {
                let pair = together {
                    let x = 1
                    share 2
                    share 3
                }
                println(str(pair.0) + str(pair.1))
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        parse_errors = diagnostics(bags["main"], "E1001")
        self.assertEqual(len(parse_errors), 1)
        self.assertEqual(parse_errors[0].args.get("expected"), "`share`")
        # Recovery keeps parsing the following shares.
        together = together_nodes(modules["main"])
        self.assertEqual(len(together), 1)
        self.assertEqual(len(together[0].shares), 2)
        self.assertNotIn("E2022", codes(bags["main"]))

    def test_together_evaluation_order_is_checked_left_to_right(self) -> None:
        main = prog(
            """
            fn step(tag: Str, value: Int) -> Int {
                println(tag)
                return value
            }

            fn main() -> Void {
                let pair = together { share step("a", 1); share step("b", 2) }
                println(str(pair.0) + str(pair.1))
            }
            """
        )
        modules, _, bags = parse_and_check([("main", main)])
        self.assertEqual(codes(bags["main"]), [])
        together = together_nodes(modules["main"])
        self.assertEqual(len(together), 1)
        names = [
            share.value.args[0].value for share in together[0].shares
        ]
        self.assertEqual(names, ["a", "b"])


# ---------------------------------------------------------------------------
# End-to-end CLI runs
# ---------------------------------------------------------------------------


class CollabRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self._counter = 0

    def project(
        self,
        main: str,
        *,
        files: dict[str, str] | None = None,
        name: str | None = None,
    ) -> Path:
        self._counter += 1
        project_name = name or "collab%d" % self._counter
        root = self.base / project_name
        util.write_project(root, main, name=project_name, files=files)
        return root

    def assert_run(
        self,
        main: str,
        expected: str,
        *,
        files: dict[str, str] | None = None,
    ) -> None:
        root = self.project(main, files=files)
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)

    def test_user_example_class_function_call(self) -> None:
        main = prog(
            """
            export class foo {
                fn a() -> Void { println("a") }
            }

            fn main() -> Void {
                foo::a()
            }
            """
        )
        self.assert_run(main, "a\n")

    def test_static_calls_args_return_inheritance(self) -> None:
        main = prog(
            """
            class Base {
                fn twice(n: Int) -> Int { return n + n }

                fn label() -> Str { return "base" }
            }

            class Sub(Base) {
                fn extra(x: Int) -> Int { return x + 1 }
            }

            class Over(Base) {
                fn label() -> Str { return "over" }
            }

            class Util {
                fn identity[T](value: T) -> T { return value }
            }

            fn main() -> Void {
                println(str(Base::twice(21)))
                println(str(Sub::twice(5)))
                println(str(Sub::extra(9)))
                println(Base::label())
                println(Sub::label())
                println(Over::label())
                println(str(Util::identity(7)))
                println(Util::identity[Str]("ok"))
            }
            """
        )
        self.assert_run(
            main, "42\n10\n10\nbase\nbase\nover\n7\nok\n"
        )

    def test_instance_calls_unaffected(self) -> None:
        main = prog(
            """
            class Counter {
                mut value: Int

                fn init(start: Int) -> Void { self.value = start }

                fn bump(self) -> Int {
                    self.value = self.value + 1
                    return self.value
                }

                fn plus(self, n: Int) -> Int { return self.value + n }

                fn zero() -> Int { return 0 }
            }

            fn main() -> Void {
                let c = Counter(1)
                println(str(c.bump()))
                println(str(c.bump()))
                println(str(c.plus(10)))
                println(str(Counter::zero()))
            }
            """
        )
        self.assert_run(main, "2\n3\n13\n0\n")

    def test_team_local_sibling_and_cross_module_import(self) -> None:
        tools = prog(
            """
            export team Tools {
                fn inc(n: Int) -> Int { return n + 1 }

                fn inc_twice(n: Int) -> Int { return inc(inc(n)) }
            }
            """
        )
        main = prog(
            """
            import { Tools } from lib::tools

            team Local {
                fn double(n: Int) -> Int { return n * 2 }

                fn quadruple(n: Int) -> Int { return double(double(n)) }
            }

            fn main() -> Void {
                println(str(Tools::inc(41)))
                println(str(Tools::inc_twice(40)))
                println(str(Local::double(6)))
                println(str(Local::quadruple(6)))
            }
            """
        )
        self.assert_run(
            main,
            "42\n42\n12\n24\n",
            files={"src/lib/tools.lk": tools},
        )

    def test_together_order_destructuring_and_nesting(self) -> None:
        main = prog(
            """
            fn probe(tag: Str, value: Int) -> Int {
                println(tag)
                return value
            }

            fn main() -> Void {
                let pair = together {
                    share probe("first", 1)
                    share probe("second", 2)
                }
                println(str(pair.0) + "," + str(pair.1))
                let (a, b) = together { share 10; share 20 }
                println(str(a + b))
                let nested = together {
                    share together { share "x"; share "y" }
                    share 3
                }
                println(nested.0.1 + str(nested.1))
            }
            """
        )
        self.assert_run(main, "first\nsecond\n1,2\n30\ny3\n")

    def test_cli_check_reports_new_diagnostics(self) -> None:
        main = prog(
            """
            class Locked {
                let value: Int

                fn init(v: Int) -> Void { self.value = v }

                fn get(self) -> Int { return self.value }

                fn free() -> Int { return 1 }
            }

            team T {
                fn a() -> Int { return 1 }

                fn b(self) -> Int { return self.a() }
            }

            fn main() -> Void {
                let _x = Locked::init(1)
                let _y = Locked::get()
                let _z = T::b()
                let _t = T()
                let _pair = together { share 1 }
                let _bad = share 2
            }
            """
        )
        root = self.project(main)
        result = util.run_cli("check", str(root))
        self.assertEqual(result.returncode, 1, result.stderr)
        for code in ("E2021", "E2022", "E2023", "E2024"):
            self.assertIn(code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()

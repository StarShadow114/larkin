"""Unit tests for the Larkin parser (:mod:`larkin.parser`) and AST dump.

The suite is organised by concern:

* :class:`TopLevelTests`           – every declaration form, attributes,
                                     directives, doc comments
* :class:`PrecedenceTests`         – expression precedence / associativity
* :class:`ControlFlowTests`        – if/while/for/loop/match/return/blocks
* :class:`TypeTests`               – every syntactic type form
* :class:`BracketDisambiguationTests` – the speculative ``[`` disambiguation
* :class:`SemicolonNewlineTests`   – the optional-semicolon / newline rules
* :class:`ErrorRecoveryTests`      – malformed input, E1xxx codes, no crashes
* :class:`AstDumpTests`            – ``larkin dump-ast`` representation
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from larkin import ast
from larkin.astdump import ast_to_json, dump_ast_json
from larkin.diag import DiagnosticBag
from larkin.lexer import tokenize
from larkin.parser import Parser, parse_file, parse_source


def parse(source: str, module_path: str = "main"):
    """Parse ``source`` and return ``(module, bag)``."""
    bag = DiagnosticBag()
    module = parse_source(source, "<test>.lk", module_path, bag)
    return module, bag


def codes(bag: DiagnosticBag) -> list[str]:
    return [diagnostic.code for diagnostic in bag.diagnostics]


def function_body(source: str) -> ast.Block:
    """Parse ``fn main() -> Void { <source> }`` and return the body."""
    module, bag = parse("fn main() -> Void {\n" + source + "\n}\n")
    if bag.diagnostics:
        raise AssertionError(f"unexpected diagnostics: {codes(bag)}")
    return module.decls[0].body


def expression(source: str) -> ast.Expr:
    """Parse a single expression statement inside a function body."""
    body = function_body(source)
    return body.items[0]


class ParserTestCase(unittest.TestCase):
    def parse_ok(self, source: str, module_path: str = "main"):
        module, bag = parse(source, module_path)
        self.assertEqual(codes(bag), [], f"diagnostics for {source!r}")
        self.assertIsInstance(module, ast.Module)
        return module

    def first_decl(self, source: str):
        module = self.parse_ok(source)
        self.assertGreaterEqual(len(module.decls), 1)
        return module.decls[0]

    def assert_codes(self, source: str, *expected: str):
        module, bag = parse(source)
        found = codes(bag)
        for code in expected:
            self.assertIn(code, found, f"missing {code} for {source!r}: {found}")
        return module, bag


# ---------------------------------------------------------------------------
# Top-level declarations
# ---------------------------------------------------------------------------


class TopLevelTests(ParserTestCase):
    def test_empty_module(self):
        module, bag = parse("")
        self.assertEqual(codes(bag), [])
        self.assertIsInstance(module, ast.Module)
        self.assertEqual(module.module_path, "main")
        self.assertEqual(module.decls, [])
        self.assertIsNone(module.doc)

    def test_module_path_is_preserved(self):
        module, bag = parse("fn main() {}")
        self.assertEqual(module.module_path, "main")
        module, bag = parse("fn main() {}", module_path="util::str")
        self.assertEqual(module.module_path, "util::str")

    def test_parser_can_be_constructed_directly(self):
        bag = DiagnosticBag()
        tokens = tokenize("fn f() {}", "<direct>.lk", bag)
        parser = Parser(tokens, "<direct>.lk", "mod", bag)
        module = parser.parse_module()
        self.assertEqual(codes(bag), [])
        self.assertEqual(len(module.decls), 1)
        self.assertIsInstance(module.decls[0], ast.FnDecl)

    def test_simple_function(self):
        decl = self.first_decl("fn main() -> Void {\n}\n")
        self.assertIsInstance(decl, ast.FnDecl)
        self.assertEqual(decl.name, "main")
        self.assertEqual(decl.type_params, [])
        self.assertEqual(decl.params, [])
        self.assertFalse(decl.exported)
        self.assertEqual(decl.attrs, [])
        self.assertIsNone(decl.doc)
        self.assertIsInstance(decl.ret, ast.TypeName)
        self.assertEqual(decl.ret.name, "Void")
        self.assertIsInstance(decl.body, ast.Block)
        self.assertEqual(decl.body.items, [])

    def test_function_params_and_return(self):
        module = self.parse_ok(
            "fn add(a: Int, b: Int) -> Int {\n  a + b\n}\n"
        )
        decl = module.decls[0]
        self.assertEqual([p.name for p in decl.params], ["a", "b"])
        self.assertEqual([p.type.name for p in decl.params], ["Int", "Int"])
        self.assertEqual(decl.ret.name, "Int")
        self.assertEqual(len(decl.body.items), 1)
        self.assertIsInstance(decl.body.items[0], ast.Binary)
        self.assertEqual(decl.body.items[0].op, "+")

    def test_function_without_return_annotation(self):
        decl = self.first_decl("fn f() {}")
        self.assertIsNone(decl.ret)

    def test_generic_function(self):
        decl = self.first_decl("fn identity[T](x: T) -> T { x }")
        self.assertEqual(decl.type_params, ["T"])
        self.assertEqual(decl.params[0].type.name, "T")
        self.assertEqual(decl.ret.name, "T")

    def test_generic_function_multiple_params(self):
        decl = self.first_decl("fn pick[A, B](a: A, b: B) -> A { a }")
        self.assertEqual(decl.type_params, ["A", "B"])

    def test_exported_function(self):
        decl = self.first_decl("export fn run() {}")
        self.assertTrue(decl.exported)

    def test_struct(self):
        decl = self.first_decl(
            "struct Point {\n  x: Int,\n  y: Float,\n}\n"
        )
        self.assertIsInstance(decl, ast.StructDecl)
        self.assertEqual(decl.name, "Point")
        self.assertFalse(decl.exported)
        self.assertEqual([field.name for field in decl.fields], ["x", "y"])
        self.assertEqual([field.type.name for field in decl.fields], ["Int", "Float"])

    def test_generic_struct(self):
        decl = self.first_decl(
            "struct Pair[A, B] {\n  first: A,\n  second: B,\n}\n"
        )
        self.assertEqual(decl.type_params, ["A", "B"])
        self.assertEqual([field.type.name for field in decl.fields], ["A", "B"])

    def test_exported_struct(self):
        decl = self.first_decl("export struct S { value: Int }")
        self.assertTrue(decl.exported)

    def test_enum(self):
        decl = self.first_decl("enum Color {\n  Red,\n  Green,\n  Blue,\n}\n")
        self.assertIsInstance(decl, ast.EnumDecl)
        self.assertEqual(decl.name, "Color")
        self.assertEqual([variant.name for variant in decl.variants],
                         ["Red", "Green", "Blue"])
        for variant in decl.variants:
            self.assertEqual(variant.payload, [])

    def test_enum_with_payloads(self):
        decl = self.first_decl(
            "enum Option[T] {\n  Some(T),\n  Pair(Int, Str),\n  None,\n}\n"
        )
        self.assertEqual(decl.type_params, ["T"])
        self.assertEqual([variant.name for variant in decl.variants],
                         ["Some", "Pair", "None"])
        self.assertEqual(len(decl.variants[0].payload), 1)
        self.assertEqual(decl.variants[0].payload[0].name, "T")
        self.assertEqual(len(decl.variants[1].payload), 2)
        self.assertEqual(decl.variants[2].payload, [])

    def test_trait(self):
        decl = self.first_decl(
            "trait Shape {\n  fn area(self) -> Int\n  fn name(self) -> Str\n}\n"
        )
        self.assertIsInstance(decl, ast.TraitDecl)
        self.assertEqual(decl.name, "Shape")
        self.assertEqual(len(decl.methods), 2)
        for method in decl.methods:
            self.assertIsNone(method.body)
        self.assertEqual(decl.methods[0].params[0].name, "self")
        self.assertIsNone(decl.methods[0].params[0].type)

    def test_impl_inherent(self):
        decl = self.first_decl(
            "impl Point {\n  fn get_x(self) -> Int {\n    self.x\n  }\n}\n"
        )
        self.assertIsInstance(decl, ast.ImplDecl)
        self.assertIsNone(decl.trait)
        self.assertEqual(decl.type.name, "Point")
        self.assertEqual(len(decl.methods), 1)
        self.assertIsNotNone(decl.methods[0].body)
        body_item = decl.methods[0].body.items[0]
        self.assertIsInstance(body_item, ast.FieldAccess)
        self.assertEqual(body_item.name, "x")

    def test_impl_trait(self):
        decl = self.first_decl(
            "impl Shape for Point {\n  fn area(self) -> Int {\n    1\n  }\n}\n"
        )
        self.assertIsNotNone(decl.trait)
        self.assertEqual(decl.trait.name, "Shape")
        self.assertEqual(decl.type.name, "Point")
        self.assertEqual(len(decl.methods), 1)
        self.assertEqual(decl.methods[0].name, "area")

    def test_import_path(self):
        decl = self.first_decl("import util::math")
        self.assertIsInstance(decl, ast.ImportDecl)
        self.assertEqual(decl.kind, "path")
        self.assertEqual(decl.path, ["util", "math"])
        self.assertIsNone(decl.alias)
        self.assertIsNone(decl.names)

    def test_import_path_alias(self):
        decl = self.first_decl("import util::math as m")
        self.assertEqual(decl.kind, "path")
        self.assertEqual(decl.path, ["util", "math"])
        self.assertEqual(decl.alias, "m")

    def test_import_names(self):
        decl = self.first_decl("import { x, y as z } from util::math")
        self.assertEqual(decl.kind, "names")
        self.assertEqual(decl.path, ["util", "math"])
        self.assertIsNone(decl.alias)
        self.assertEqual([name.name for name in decl.names], ["x", "y"])
        self.assertIsNone(decl.names[0].alias)
        self.assertEqual(decl.names[1].alias, "z")

    def test_import_names_multiline(self):
        decl = self.first_decl(
            "import {\n  x,\n  y as z,\n} from util::math\n"
        )
        self.assertEqual(decl.kind, "names")
        self.assertEqual([name.name for name in decl.names], ["x", "y"])

    def test_attributes(self):
        decl = self.first_decl(
            "@test\n@deprecated(\"old\")\nfn f() {}\n"
        )
        self.assertEqual([attr.name for attr in decl.attrs], ["test", "deprecated"])
        self.assertEqual(decl.attrs[0].args, [])
        self.assertEqual(decl.attrs[0].named, {})
        self.assertEqual(len(decl.attrs[1].args), 1)
        self.assertIsInstance(decl.attrs[1].args[0], ast.StrLit)
        self.assertEqual(decl.attrs[1].args[0].value, "old")

    def test_attribute_named_argument(self):
        decl = self.first_decl("@tag(name: \"x\")\nfn f() {}\n")
        self.assertEqual(list(decl.attrs[0].named), ["name"])
        self.assertIsInstance(decl.attrs[0].named["name"], ast.StrLit)

    def test_attribute_same_line_as_declaration(self):
        decl = self.first_decl("@inline fn f() {}")
        self.assertEqual([attr.name for attr in decl.attrs], ["inline"])

    def test_export_after_attribute(self):
        decl = self.first_decl("@test\nexport fn f() {}")
        self.assertTrue(decl.exported)
        self.assertEqual([attr.name for attr in decl.attrs], ["test"])

    def test_directive_is_attached_dynamically(self):
        decl = self.first_decl("#cfg(target: \"linux\")\nfn f() {}\n")
        directives = getattr(decl, "directives", [])
        self.assertEqual(len(directives), 1)
        self.assertIsInstance(directives[0], ast.Directive)
        self.assertEqual(directives[0].name, "cfg")
        self.assertEqual(list(directives[0].args), ["target"])
        self.assertIsInstance(directives[0].args["target"], ast.StrLit)
        self.assertEqual(directives[0].args["target"].value, "linux")

    def test_multiple_directives_and_attributes(self):
        decl = self.first_decl(
            "#cfg(target: \"linux\")\n#cfg(target: \"macos\")\n@inline\nfn f() {}\n"
        )
        self.assertEqual(len(getattr(decl, "directives", [])), 2)
        self.assertEqual([attr.name for attr in decl.attrs], ["inline"])

    def test_doc_comment_single_line(self):
        decl = self.first_decl("/// Does things.\nfn f() {}\n")
        self.assertEqual(decl.doc, "Does things.")

    def test_doc_comment_multiple_lines(self):
        decl = self.first_decl("/// One.\n/// Two.\nfn f() {}\n")
        self.assertEqual(decl.doc, "One.\nTwo.")

    def test_module_doc_comment(self):
        module = self.parse_ok("/// Module documentation.\n\nfn main() {}\n")
        self.assertEqual(module.doc, "Module documentation.")
        self.assertIsNone(module.decls[0].doc)

    def test_doc_comment_directly_before_first_decl_is_attached(self):
        module = self.parse_ok("/// Function docs.\nfn main() {}\n")
        self.assertIsNone(module.doc)
        self.assertEqual(module.decls[0].doc, "Function docs.")

    def test_declaration_order_preserved(self):
        module = self.parse_ok(
            "import util::math\n"
            "struct S { a: Int }\n"
            "enum E { A }\n"
            "trait T { fn m(self) -> Int }\n"
            "impl S { fn m(self) -> Int { 1 } }\n"
            "fn main() {}\n"
        )
        kinds = [type(decl).__name__ for decl in module.decls]
        self.assertEqual(
            kinds,
            [
                "ImportDecl",
                "StructDecl",
                "EnumDecl",
                "TraitDecl",
                "ImplDecl",
                "FnDecl",
            ],
        )


# ---------------------------------------------------------------------------
# Expression precedence and associativity
# ---------------------------------------------------------------------------


class PrecedenceTests(ParserTestCase):
    def test_multiplication_binds_tighter_than_addition(self):
        expr = expression("1 + 2 * 3")
        self.assertEqual(expr.op, "+")
        self.assertIsInstance(expr.right, ast.Binary)
        self.assertEqual(expr.right.op, "*")

    def test_parentheses_override_precedence(self):
        expr = expression("(1 + 2) * 3")
        self.assertEqual(expr.op, "*")
        self.assertIsInstance(expr.left, ast.Binary)
        self.assertEqual(expr.left.op, "+")

    def test_subtraction_is_left_associative(self):
        expr = expression("1 - 2 - 3")
        self.assertEqual(expr.op, "-")
        self.assertIsInstance(expr.left, ast.Binary)
        self.assertEqual(expr.left.op, "-")
        self.assertIsInstance(expr.right, ast.IntLit)

    def test_power_is_right_associative(self):
        expr = expression("2 ** 3 ** 2")
        self.assertEqual(expr.op, "**")
        self.assertIsInstance(expr.left, ast.IntLit)
        self.assertIsInstance(expr.right, ast.Binary)
        self.assertEqual(expr.right.op, "**")

    def test_unary_minus_binds_looser_than_power(self):
        expr = expression("-2 ** 2")
        self.assertIsInstance(expr, ast.Unary)
        self.assertEqual(expr.op, "-")
        self.assertIsInstance(expr.operand, ast.Binary)
        self.assertEqual(expr.operand.op, "**")

    def test_logical_precedence(self):
        expr = expression("a || b && c")
        self.assertEqual(expr.op, "||")
        self.assertIsInstance(expr.right, ast.Binary)
        self.assertEqual(expr.right.op, "&&")

    def test_comparison_lower_than_arithmetic(self):
        expr = expression("1 + 2 < 10")
        self.assertEqual(expr.op, "<")
        self.assertIsInstance(expr.left, ast.Binary)
        self.assertEqual(expr.left.op, "+")

    def test_logical_and_lower_than_comparison(self):
        expr = expression("1 < 2 && true")
        self.assertEqual(expr.op, "&&")
        self.assertIsInstance(expr.left, ast.Binary)
        self.assertEqual(expr.left.op, "<")

    def test_unary_not(self):
        expr = expression("!flag && ready")
        self.assertEqual(expr.op, "&&")
        self.assertIsInstance(expr.left, ast.Unary)
        self.assertEqual(expr.left.op, "!")

    def test_cast_binds_tighter_than_addition(self):
        expr = expression("x as Int + 1")
        self.assertEqual(expr.op, "+")
        self.assertIsInstance(expr.left, ast.Cast)
        self.assertEqual(expr.left.target.name, "Int")

    def test_bitwise_precedence(self):
        expr = expression("1 | 2 & 3")
        self.assertEqual(expr.op, "|")
        self.assertIsInstance(expr.right, ast.Binary)
        self.assertEqual(expr.right.op, "&")

    def test_shift_lower_than_addition(self):
        expr = expression("1 << 2 + 3")
        self.assertEqual(expr.op, "<<")
        self.assertIsInstance(expr.right, ast.Binary)
        self.assertEqual(expr.right.op, "+")

    def test_equality_is_left_associative(self):
        expr = expression("a == b == c")
        self.assertEqual(expr.op, "==")
        self.assertIsInstance(expr.left, ast.Binary)
        self.assertEqual(expr.left.op, "==")

    def test_range_expression(self):
        expr = expression("0..10")
        self.assertIsInstance(expr, ast.RangeExpr)
        self.assertIsInstance(expr.start, ast.IntLit)
        self.assertEqual(expr.start.value, 0)
        self.assertEqual(expr.end.value, 10)

    def test_assignment_statement(self):
        body = function_body("x = 1")
        assign = body.items[0]
        self.assertIsInstance(assign, ast.Assign)
        self.assertEqual(assign.op, "=")
        self.assertIsInstance(assign.target, ast.Var)

    def test_compound_assignment(self):
        for op in ("+=", "-=", "*=", "/=", "%="):
            body = function_body(f"x {op} 1")
            assign = body.items[0]
            self.assertIsInstance(assign, ast.Assign)
            self.assertEqual(assign.op, op)

    def test_chained_assignment_is_right_associative(self):
        assign = expression("a = b = 1")
        self.assertIsInstance(assign, ast.Assign)
        self.assertIsInstance(assign.target, ast.Var)
        self.assertIsInstance(assign.value, ast.Assign)
        self.assertEqual(assign.value.target.name, "b")

    def test_invalid_assignment_target_reports_e1010(self):
        module, bag = self.assert_codes("fn f() {\n1 = 2\n}\n", "E1010")
        assign = module.decls[0].body.items[0]
        self.assertIsInstance(assign, ast.Assign)

    def test_unary_reference_and_deref(self):
        ref = expression("&x")
        self.assertIsInstance(ref, ast.Unary)
        self.assertEqual(ref.op, "&")
        deref = expression("*p")
        self.assertIsInstance(deref, ast.Unary)
        self.assertEqual(deref.op, "*")
        both = expression("&*p")
        self.assertEqual(both.op, "&")
        self.assertEqual(both.operand.op, "*")

    def test_comparison_operators(self):
        for op in ("==", "!=", "<", "<=", ">", ">="):
            expr = expression(f"a {op} b")
            self.assertIsInstance(expr, ast.Binary)
            self.assertEqual(expr.op, op)

    def test_bitwise_operators(self):
        for op in ("&", "|", "^", "<<", ">>"):
            expr = expression(f"a {op} b")
            self.assertIsInstance(expr, ast.Binary)
            self.assertEqual(expr.op, op)


# ---------------------------------------------------------------------------
# Control flow
# ---------------------------------------------------------------------------


class ControlFlowTests(ParserTestCase):
    def test_if_else(self):
        item = function_body("if ready {\n  1\n} else {\n  2\n}").items[0]
        self.assertIsInstance(item, ast.IfExpr)
        self.assertIsInstance(item.cond, ast.Var)
        self.assertIsInstance(item.then, ast.Block)
        self.assertIsInstance(item.else_, ast.Block)

    def test_if_without_else(self):
        item = function_body("if ready {\n  1\n}").items[0]
        self.assertIsInstance(item, ast.IfExpr)
        self.assertIsNone(item.else_)

    def test_else_if_chain(self):
        item = function_body(
            "if a {\n  1\n} else if b {\n  2\n} else {\n  3\n}"
        ).items[0]
        self.assertIsInstance(item, ast.IfExpr)
        self.assertIsInstance(item.else_, ast.IfExpr)
        self.assertIsInstance(item.else_.else_, ast.Block)

    def test_while_loop(self):
        item = function_body("while running {\n  tick()\n}").items[0]
        self.assertIsInstance(item, ast.WhileExpr)
        self.assertIsInstance(item.cond, ast.Var)
        self.assertEqual(len(item.body.items), 1)

    def test_for_loop_over_range(self):
        item = function_body("for i in 0..10 {\n  work(i)\n}").items[0]
        self.assertIsInstance(item, ast.ForExpr)
        self.assertEqual(item.name, "i")
        self.assertIsInstance(item.iterable, ast.RangeExpr)
        self.assertEqual(len(item.body.items), 1)

    def test_loop_break_continue(self):
        item = function_body("loop {\n  break\n  continue\n}").items[0]
        self.assertIsInstance(item, ast.LoopExpr)
        self.assertIsInstance(item.body.items[0], ast.BreakExpr)
        self.assertIsInstance(item.body.items[1], ast.ContinueExpr)

    def test_return_with_value(self):
        item = function_body("return 1").items[0]
        self.assertIsInstance(item, ast.ReturnExpr)
        self.assertIsInstance(item.value, ast.IntLit)

    def test_return_without_value(self):
        item = function_body("return").items[0]
        self.assertIsInstance(item, ast.ReturnExpr)
        self.assertIsNone(item.value)

    def test_block_as_expression(self):
        let = function_body("let x = {\n  1\n}").items[0]
        self.assertIsInstance(let, ast.LetStmt)
        self.assertIsInstance(let.init, ast.Block)

    def test_if_expression_as_initializer(self):
        let = function_body(
            "let x = if ready {\n  1\n} else {\n  2\n}"
        ).items[0]
        self.assertIsInstance(let.init, ast.IfExpr)

    def test_match_patterns(self):
        body = function_body(
            "match n {\n"
            '  0 => "zero",\n'
            '  1..9 => "digit",\n'
            '  Some(x) => "some",\n'
            '  Option::None => "none",\n'
            '  (a, b) => "pair",\n'
            '  nil => "nil",\n'
            '  _ => "other",\n'
            "}"
        )
        match = body.items[0]
        self.assertIsInstance(match, ast.MatchExpr)
        self.assertIsInstance(match.subject, ast.Var)
        self.assertEqual(len(match.arms), 7)
        patterns = [arm.pattern for arm in match.arms]
        self.assertIsInstance(patterns[0], ast.LitPat)
        self.assertIsInstance(patterns[1], ast.RangePat)
        self.assertEqual(patterns[1].lo, 1)
        self.assertEqual(patterns[1].hi, 9)
        self.assertIsInstance(patterns[2], ast.EnumPat)
        self.assertEqual(patterns[2].name, "Some")
        self.assertEqual(len(patterns[2].payload), 1)
        self.assertIsInstance(patterns[2].payload[0], ast.BindingPat)
        self.assertIsInstance(patterns[3], ast.EnumPat)
        self.assertEqual(patterns[3].name, "None")
        self.assertEqual(patterns[3].qualifier, "Option")
        self.assertIsInstance(patterns[4], ast.TuplePat)
        self.assertEqual(len(patterns[4].items), 2)
        self.assertIsInstance(patterns[5], ast.NilPat)
        self.assertIsInstance(patterns[6], ast.WildcardPat)

    def test_match_guard(self):
        body = function_body(
            "match n {\n  x if x > 0 => 1,\n  _ => 0,\n}"
        )
        arm = body.items[0].arms[0]
        self.assertIsInstance(arm.guard, ast.Binary)
        self.assertEqual(arm.guard.op, ">")
        self.assertIsInstance(arm.body, ast.IntLit)

    def test_return_inside_if(self):
        body = function_body("if ready {\n  return 1\n}")
        then_block = body.items[0].then
        self.assertIsInstance(then_block.items[0], ast.ReturnExpr)

    def test_nested_blocks(self):
        body = function_body("{\n  {\n    1\n  }\n}")
        self.assertIsInstance(body.items[0], ast.Block)
        self.assertIsInstance(body.items[0].items[0], ast.Block)


# ---------------------------------------------------------------------------
# Types
# ---------------------------------------------------------------------------


class TypeTests(ParserTestCase):
    def typed_params(self, source: str) -> list[ast.TypeExpr]:
        module = self.parse_ok(source)
        return [param.type for param in module.decls[0].params]

    def test_primitive_types(self):
        types = self.typed_params(
            "fn f(a: Int, b: Float, c: Bool, d: Char, e: Str, g: Void, h: Any) {}"
        )
        self.assertEqual(
            [type_expr.name for type_expr in types],
            ["Int", "Float", "Bool", "Char", "Str", "Void", "Any"],
        )

    def test_array_type(self):
        module = self.parse_ok("fn f(a: [Int]) -> [[Bool]] {}")
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeArray)
        self.assertEqual(param_type.elem.name, "Int")
        ret = module.decls[0].ret
        self.assertIsInstance(ret, ast.TypeArray)
        self.assertIsInstance(ret.elem, ast.TypeArray)
        self.assertEqual(ret.elem.elem.name, "Bool")

    def test_tuple_type(self):
        module = self.parse_ok("fn f(a: (Int, Str)) -> (Bool, Char) {}")
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeTuple)
        self.assertEqual([item.name for item in param_type.items], ["Int", "Str"])
        self.assertIsInstance(module.decls[0].ret, ast.TypeTuple)

    def test_function_type(self):
        module = self.parse_ok(
            "fn f(cb: fn(Int, Str) -> Bool) -> fn() -> Void {}"
        )
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeFn)
        self.assertEqual([item.name for item in param_type.params], ["Int", "Str"])
        self.assertEqual(param_type.ret.name, "Bool")
        ret = module.decls[0].ret
        self.assertIsInstance(ret, ast.TypeFn)
        self.assertEqual(ret.params, [])
        self.assertEqual(ret.ret.name, "Void")

    def test_optional_type(self):
        module = self.parse_ok("fn f(a: Int?) -> Str? {}")
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeOptional)
        self.assertEqual(param_type.inner.name, "Int")
        self.assertIsInstance(module.decls[0].ret, ast.TypeOptional)

    def test_generic_type_application(self):
        module = self.parse_ok("fn f(p: Pair[Int, Str]) {}")
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeName)
        self.assertEqual(param_type.name, "Pair")
        self.assertEqual([arg.name for arg in param_type.args], ["Int", "Str"])

    def test_qualified_type(self):
        module = self.parse_ok("fn f(a: util::T) {}")
        param_type = module.decls[0].params[0].type
        self.assertIsInstance(param_type, ast.TypeName)
        self.assertEqual(param_type.name, "T")
        self.assertEqual(param_type.qualifier, ["util"])

    def test_nested_generic_and_tuple_type(self):
        module = self.parse_ok("fn f(p: Pair[[Int], (Bool, Str)?]) {}")
        param_type = module.decls[0].params[0].type
        self.assertEqual(param_type.name, "Pair")
        self.assertIsInstance(param_type.args[0], ast.TypeArray)
        self.assertIsInstance(param_type.args[1], ast.TypeOptional)
        self.assertIsInstance(param_type.args[1].inner, ast.TypeTuple)

    def test_let_type_annotation_and_array_literal(self):
        let = function_body("let xs: [Int] = [1, 2, 3]").items[0]
        self.assertIsInstance(let.type, ast.TypeArray)
        self.assertIsInstance(let.init, ast.ArrayLit)
        self.assertEqual(len(let.init.items), 3)

    def test_optional_let_annotation(self):
        let = function_body("let maybe: Int? = nil").items[0]
        self.assertIsInstance(let.type, ast.TypeOptional)
        self.assertIsInstance(let.init, ast.NilLit)


# ---------------------------------------------------------------------------
# `export` as a function name / path member (0.2.4-PreRelease1)
# ---------------------------------------------------------------------------


class ExportNameTests(ParserTestCase):
    """``export`` stays a reserved keyword except in exactly two places:

    * as a function name directly after ``fn`` (``export fn export(...)``);
    * as a path segment after ``::`` in expression position
      (``vas::export(...)``).

    Everywhere else (variables, parameters, plain calls, other keywords) the
    keyword rules still apply.
    """

    def test_exported_function_named_export(self):
        module = self.parse_ok("export fn export(name: Str, f: Any) -> Void {}\n")
        decl = module.decls[0]
        self.assertIsInstance(decl, ast.FnDecl)
        self.assertEqual(decl.name, "export")
        self.assertTrue(decl.exported)
        self.assertEqual([param.name for param in decl.params], ["name", "f"])
        self.assertEqual(decl.ret.name, "Void")
        self.assertIsInstance(decl.body, ast.Block)

    def test_function_named_export_without_export_prefix(self):
        decl = self.first_decl("fn export() {}\n")
        self.assertIsInstance(decl, ast.FnDecl)
        self.assertEqual(decl.name, "export")
        self.assertFalse(decl.exported)

    def test_exported_function_named_export_multiline(self):
        module = self.parse_ok(
            "export fn export(name: Str, function: Any) -> Void {\n"
            "  println(name)\n"
            "}\n"
        )
        decl = module.decls[0]
        self.assertEqual(decl.name, "export")
        self.assertTrue(decl.exported)
        self.assertEqual(
            [param.name for param in decl.params], ["name", "function"]
        )

    def test_generic_function_named_export(self):
        decl = self.first_decl("fn export[T](value: T) -> T { value }\n")
        self.assertEqual(decl.name, "export")
        self.assertEqual(decl.type_params, ["T"])

    def test_qualified_export_call_parses_as_path_and_call(self):
        body = function_body('vas::export("kernel_main", f)')
        call = body.items[0]
        self.assertIsInstance(call, ast.Call)
        self.assertIsInstance(call.callee, ast.Path)
        self.assertEqual(call.callee.segments, ["vas", "export"])
        self.assertEqual(len(call.args), 2)
        self.assertIsInstance(call.args[0], ast.StrLit)
        self.assertEqual(call.args[0].value, "kernel_main")
        self.assertIsInstance(call.args[1], ast.Var)
        self.assertEqual(call.args[1].name, "f")
        self.assertIsNone(call.type_args)

    def test_qualified_export_path_without_call(self):
        let = function_body("let hook = vas::export").items[0]
        self.assertIsInstance(let, ast.LetStmt)
        self.assertIsInstance(let.init, ast.Path)
        self.assertEqual(let.init.segments, ["vas", "export"])

    def test_qualified_export_as_argument(self):
        let = function_body("let x = register(vas::export)").items[0]
        self.assertIsInstance(let.init, ast.Call)
        arg = let.init.args[0]
        self.assertIsInstance(arg, ast.Path)
        self.assertEqual(arg.segments, ["vas", "export"])

    def test_export_still_rejected_as_variable_name(self):
        module, bag = parse("fn main() {\n  let export = 1\n}\n")
        self.assertIn("E1001", codes(bag))

    def test_export_still_rejected_as_plain_call(self):
        module, bag = parse("fn main() {\n  export()\n}\n")
        self.assertIn("E1015", codes(bag))

    def test_export_still_rejected_as_parameter_name(self):
        self.assert_codes("fn f(export: Int) {}\n", "E1015")

    def test_other_keywords_still_rejected_as_function_names(self):
        for keyword in ("class", "match", "let", "struct", "if", "for"):
            with self.subTest(keyword=keyword):
                module, bag = parse(f"fn {keyword}() {{}}\n")
                self.assertIn("E1015", codes(bag))

    def test_other_keywords_still_rejected_after_path_separator(self):
        module, bag = parse("fn main() {\n  vas::fn()\n}\n")
        self.assertIn("E1006", codes(bag))


# ---------------------------------------------------------------------------
# Bracket disambiguation (ARCHITECTURE section 11.1)
# ---------------------------------------------------------------------------


class BracketDisambiguationTests(ParserTestCase):
    def let_init(self, source: str) -> ast.Expr:
        let = function_body("let value = " + source).items[0]
        self.assertIsInstance(let, ast.LetStmt)
        return let.init

    # 1: plain index with an integer literal
    def test_index_literal(self):
        expr = self.let_init("xs[0]")
        self.assertIsInstance(expr, ast.Index)
        self.assertIsInstance(expr.obj, ast.Var)
        self.assertIsInstance(expr.index, ast.IntLit)

    # 2: index with an identifier (identifier is also a valid type name)
    def test_index_identifier(self):
        expr = self.let_init("xs[i]")
        self.assertIsInstance(expr, ast.Index)
        self.assertIsInstance(expr.index, ast.Var)

    # 3: index with arithmetic (not a type list)
    def test_index_arithmetic(self):
        expr = self.let_init("xs[i + 1]")
        self.assertIsInstance(expr, ast.Index)
        self.assertIsInstance(expr.index, ast.Binary)

    # 4: index with a cast
    def test_index_with_cast(self):
        expr = self.let_init("xs[i as Int]")
        self.assertIsInstance(expr, ast.Index)
        self.assertIsInstance(expr.index, ast.Cast)

    # 5: closed slice
    def test_slice(self):
        expr = self.let_init("xs[1..3]")
        self.assertIsInstance(expr, ast.Slice)
        self.assertEqual(expr.start.value, 1)
        self.assertEqual(expr.end.value, 3)

    # 6: open-start slice
    def test_open_start_slice(self):
        expr = self.let_init("xs[..3]")
        self.assertIsInstance(expr, ast.Slice)
        self.assertIsNone(expr.start)
        self.assertIsInstance(expr.end, ast.IntLit)

    # 7: open-end slice
    def test_open_end_slice(self):
        expr = self.let_init("xs[1..]")
        self.assertIsInstance(expr, ast.Slice)
        self.assertIsInstance(expr.start, ast.IntLit)
        self.assertIsNone(expr.end)

    # 8: generic function call
    def test_generic_call(self):
        expr = self.let_init("map[Int, Str](f)")
        self.assertIsInstance(expr, ast.Call)
        self.assertIsInstance(expr.callee, ast.Var)
        self.assertEqual(expr.callee.name, "map")
        self.assertEqual(len(expr.type_args), 2)
        self.assertEqual([arg.name for arg in expr.type_args], ["Int", "Str"])
        self.assertEqual(len(expr.args), 1)

    # 9: generic struct literal
    def test_generic_struct_literal(self):
        expr = self.let_init('Pair[Int, Str]{ first: 1, second: "a" }')
        self.assertIsInstance(expr, ast.StructLit)
        self.assertIsInstance(expr.type_expr, ast.TypeName)
        self.assertEqual(expr.type_expr.name, "Pair")
        self.assertEqual([arg.name for arg in expr.type_expr.args], ["Int", "Str"])
        self.assertEqual([field.name for field in expr.fields], ["first", "second"])

    # 10: generic path (`Color[Int]::Red`)
    def test_generic_path(self):
        expr = self.let_init("Color[Int]::Red")
        self.assertIsInstance(expr, ast.Path)
        self.assertEqual(expr.segments, ["Color", "Red"])
        self.assertEqual(len(getattr(expr, "type_args", [])), 1)
        self.assertEqual(expr.type_args[0].name, "Int")

    # 11: generic call through a qualified path
    def test_generic_qualified_call(self):
        expr = self.let_init("util::map[Int](f)")
        self.assertIsInstance(expr, ast.Call)
        self.assertIsInstance(expr.callee, ast.Path)
        self.assertEqual(expr.callee.segments, ["util", "map"])
        self.assertEqual(len(expr.type_args), 1)

    # 12: index followed by a call is NOT a generic call
    def test_index_then_call_is_not_generic(self):
        expr = self.let_init("arr[0](1)")
        self.assertIsInstance(expr, ast.Call)
        self.assertIsInstance(expr.callee, ast.Index)
        self.assertIsNone(expr.type_args)

    # 13: `[Int]` followed by end of statement stays an index (and errors)
    def test_type_list_without_continuation_falls_back_to_index(self):
        module, bag = parse("fn f() {\nlet value = xs[Int]\n}")
        self.assertIn("E1003", codes(bag))
        let = module.decls[0].body.items[0]
        self.assertIsInstance(let.init, ast.Index)

    # 14: nested type argument
    def test_generic_call_nested_type_argument(self):
        expr = self.let_init("f[[Int]](xs)")
        self.assertIsInstance(expr, ast.Call)
        self.assertEqual(len(expr.type_args), 1)
        self.assertIsInstance(expr.type_args[0], ast.TypeArray)

    # 15: generic call with a qualified type argument
    def test_generic_call_qualified_type_argument(self):
        expr = self.let_init("f[util::T](x)")
        self.assertIsInstance(expr, ast.Call)
        self.assertEqual(expr.type_args[0].qualifier, ["util"])
        self.assertEqual(expr.type_args[0].name, "T")

    # 16: array literal in expression position
    def test_array_literal_expression(self):
        expr = self.let_init("[1, 2, 3]")
        self.assertIsInstance(expr, ast.ArrayLit)
        self.assertEqual(len(expr.items), 3)

    # 17: empty array literal
    def test_empty_array_literal(self):
        expr = self.let_init("[]")
        self.assertIsInstance(expr, ast.ArrayLit)
        self.assertEqual(expr.items, [])

    # 18: array type in type position
    def test_array_type_in_type_position(self):
        let = function_body("let xs: [Int] = []").items[0]
        self.assertIsInstance(let.type, ast.TypeArray)

    # 19: index in a condition is not swallowed as a generic struct literal
    def test_index_in_if_condition(self):
        item = function_body("if xs[0] {\n  1\n}").items[0]
        self.assertIsInstance(item, ast.IfExpr)
        self.assertIsInstance(item.cond, ast.Index)

    # 20: index in a while condition
    def test_index_in_while_condition(self):
        item = function_body("while xs[i] {\n  tick()\n}").items[0]
        self.assertIsInstance(item, ast.WhileExpr)
        self.assertIsInstance(item.cond, ast.Index)

    # 21: struct literal in a condition must be parenthesised but plain
    # identifiers still leave the brace to the control-flow construct.
    def test_identifier_condition_leaves_brace_to_body(self):
        item = function_body("if flag {\n  1\n}").items[0]
        self.assertIsInstance(item.cond, ast.Var)
        self.assertEqual(len(item.then.items), 1)


# ---------------------------------------------------------------------------
# Semicolons and newlines (section 4.7)
# ---------------------------------------------------------------------------


class SemicolonNewlineTests(ParserTestCase):
    def test_newline_separates_statements(self):
        body = function_body("let a = 1\nlet b = 2")
        self.assertEqual(len(body.items), 2)

    def test_semicolon_separates_statements_on_one_line(self):
        body = function_body("let a = 1; let b = 2")
        self.assertEqual(len(body.items), 2)

    def test_extra_semicolons_are_ignored(self):
        body = function_body("let a = 1;;; let b = 2")
        self.assertEqual(len(body.items), 2)

    def test_multiple_statements_on_one_line_need_semicolon(self):
        module, bag = parse(
            "fn main() {\nlet a = 1 let b = 2\n}"
        )
        self.assertIn("E1009", codes(bag))

    def test_two_calls_on_one_line_need_semicolon(self):
        module, bag = parse("fn main() {\nfoo() bar()\n}")
        self.assertIn("E1009", codes(bag))

    def test_continuation_after_binary_operator(self):
        let = function_body("let x = 1 +\n2").items[0]
        self.assertIsInstance(let.init, ast.Binary)
        self.assertEqual(let.init.op, "+")
        self.assertIsInstance(let.init.right, ast.IntLit)

    def test_continuation_after_comma_in_call(self):
        let = function_body("let x = f(1,\n2)").items[0]
        self.assertIsInstance(let.init, ast.Call)
        self.assertEqual(len(let.init.args), 2)

    def test_continuation_after_dot(self):
        let = function_body("let x = value.\nfield").items[0]
        self.assertIsInstance(let.init, ast.FieldAccess)
        self.assertEqual(let.init.name, "field")

    def test_continuation_after_else(self):
        item = function_body(
            "if a {\n  1\n}\nelse {\n  2\n}"
        ).items[0]
        self.assertIsInstance(item, ast.IfExpr)
        self.assertIsInstance(item.else_, ast.Block)

    def test_newlines_inside_parentheses_are_ignored(self):
        let = function_body("let x = f(\n  1,\n  2,\n)").items[0]
        self.assertEqual(len(let.init.args), 2)

    def test_brace_terminates_statement(self):
        body = function_body("let a = 1\nif ready {\n  2\n}\nlet b = 3")
        self.assertEqual(len(body.items), 3)

    def test_eof_terminates_last_statement(self):
        module = self.parse_ok("fn f() { 1 }")
        self.assertEqual(len(module.decls[0].body.items), 1)

    def test_blank_lines_between_statements(self):
        body = function_body("let a = 1\n\n\nlet b = 2")
        self.assertEqual(len(body.items), 2)

    def test_trailing_comma_in_array(self):
        let = function_body("let a = [1, 2,]").items[0]
        self.assertEqual(len(let.init.items), 2)

    def test_trailing_comma_in_call(self):
        let = function_body("let a = f(1, 2,)").items[0]
        self.assertEqual(len(let.init.args), 2)

    def test_multiline_function_signature(self):
        module = self.parse_ok(
            "fn f(\n  a: Int,\n  b: Int,\n) -> Int {\n  a + b\n}\n"
        )
        self.assertEqual(len(module.decls[0].params), 2)


# ---------------------------------------------------------------------------
# Error recovery
# ---------------------------------------------------------------------------


class ErrorRecoveryTests(ParserTestCase):
    def test_let_without_initializer(self):
        module, bag = self.assert_codes(
            "fn f() {\nlet x\n}\n", "E1001"
        )
        self.assertIsInstance(module, ast.Module)
        let = module.decls[0].body.items[0]
        self.assertIsNone(let.init)

    def test_let_with_type_but_no_initializer(self):
        module, bag = self.assert_codes(
            "fn f() {\nlet x: Int\n}\n", "E1001"
        )
        self.assertIsInstance(module.decls[0].body.items[0].type, ast.TypeName)

    def test_mut_without_initializer(self):
        self.assert_codes("fn f() {\nmut x\n}\n", "E1001")

    def test_let_mut_without_initializer(self):
        self.assert_codes("fn f() {\nlet mut x\n}\n", "E1001")

    def test_unclosed_brace(self):
        self.assert_codes("fn f() {\nlet x = 1\n", "E1007")

    def test_unclosed_paren_at_eof(self):
        self.assert_codes("fn f() {\nlet x = g(1\n", "E1007")

    def test_mismatched_closing_delimiter(self):
        self.assert_codes("fn f() {\nlet x = (1]\n}\n", "E1008")

    def test_unexpected_top_level_token(self):
        module, bag = self.assert_codes("garbage\nfn f() {}\n", "E1002")
        self.assertEqual(len(module.decls), 1)
        self.assertEqual(module.decls[0].name, "f")

    def test_keyword_used_as_identifier(self):
        self.assert_codes("fn let() {}\n", "E1015")

    def test_missing_function_body(self):
        self.assert_codes("fn f()\n", "E1011")

    def test_missing_function_body_still_parses_next_declaration(self):
        module, bag = self.assert_codes("fn broken()\nfn good() {}\n", "E1011")
        self.assertEqual(len(module.decls), 2)
        self.assertEqual(module.decls[1].name, "good")

    def test_invalid_generic_parameter_list(self):
        self.assert_codes("struct S[T: Foo] {\n}\n", "E1012")

    def test_stray_else(self):
        self.assert_codes("fn f() {\nelse {\n1\n}\n}\n", "E1016")

    def test_invalid_attribute(self):
        module, bag = self.assert_codes("@\nfn f() {}\n", "E1013")
        self.assertEqual(len(module.decls), 1)

    def test_invalid_directive(self):
        self.assert_codes("#cfg(1)\nfn f() {}\n", "E1014")

    def test_expected_expression_after_equals(self):
        self.assert_codes("fn f() {\nlet x =\n}\n", "E1003")

    def test_missing_arrow_in_match_arm(self):
        self.assert_codes("fn f() {\nmatch n {\n1 2\n}\n}\n", "E1001")

    def test_import_missing_from(self):
        self.assert_codes("import { x } util::m\n", "E1001")

    def test_lexer_errors_are_included(self):
        module, bag = parse('fn f() {\nlet x = "unterminated\n}\n')
        self.assertIn("E0002", codes(bag))
        self.assertIsInstance(module, ast.Module)

    def test_empty_source_has_no_errors(self):
        module, bag = parse("")
        self.assertEqual(codes(bag), [])

    def test_never_crashes_on_malformed_input(self):
        samples = [
            "fn",
            "fn f(",
            "fn f(,",
            "struct {",
            "enum E {",
            "trait T {",
            "impl",
            "match",
            "let",
            "if",
            "while",
            "for i in",
            "@@",
            "#",
            "import",
            "import {",
            "1 +",
            "] ) }",
            ":::",
            "fn f() -> { }",
            "fn f() { match x {",
            "fn f() { let x = [1, ",
            "fn f() { let x = (1, }",
            "pub fn f() {}",
        ]
        for source in samples:
            with self.subTest(source=source):
                bag = DiagnosticBag()
                module = parse_source(source, "<bad>.lk", "main", bag)
                self.assertIsInstance(module, ast.Module)
                self.assertTrue(bag.diagnostics or not source.strip())


class ParseFileTests(unittest.TestCase):
    def test_parse_file_reads_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "main.lk"
            path.write_text("fn main() -> Void {\n}\n", encoding="utf-8")
            bag = DiagnosticBag()
            module = parse_file(path, "main", bag)
            self.assertEqual(codes(bag), [])
            self.assertEqual(len(module.decls), 1)
            self.assertEqual(module.module_path, "main")

    def test_parse_file_missing_file_reports_e5001(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.lk"
            bag = DiagnosticBag()
            module = parse_file(path, "missing", bag)
            self.assertEqual(codes(bag), ["E5001"])
            self.assertIsInstance(module, ast.Module)
            self.assertEqual(module.module_path, "missing")
            self.assertEqual(module.decls, [])


# ---------------------------------------------------------------------------
# AST dump
# ---------------------------------------------------------------------------


class AstDumpTests(ParserTestCase):
    def test_module_json_shape(self):
        module = self.parse_ok("fn main() -> Void {\n}\n")
        data = ast_to_json(module)
        self.assertEqual(data["kind"], "Module")
        self.assertEqual(data["module_path"], "main")
        self.assertIsInstance(data["decls"], list)
        self.assertEqual(len(data["decls"]), 1)
        self.assertIn("span", data)
        span = data["span"]
        self.assertEqual(span["file"], "<test>.lk")
        self.assertEqual(span["start_line"], 1)
        self.assertIn("start_col", span)
        self.assertIn("end_line", span)
        self.assertIn("end_col", span)
        # `doc` is None and therefore omitted.
        self.assertNotIn("doc", data)

    def test_none_fields_are_omitted(self):
        module = self.parse_ok("fn f() {}")
        decl = ast_to_json(module)["decls"][0]
        self.assertEqual(decl["kind"], "FnDecl")
        self.assertNotIn("ret", decl)
        self.assertNotIn("doc", decl)

    def test_literal_values_are_included(self):
        module = self.parse_ok("fn f() { 42 }")
        body = ast_to_json(module)["decls"][0]["body"]
        item = body["items"][0]
        self.assertEqual(item["kind"], "IntLit")
        self.assertEqual(item["value"], 42)

    def test_dump_json_round_trips(self):
        module = self.parse_ok(
            "enum Color { Red, Green }\nfn main() {\n  let x = 1\n}\n"
        )
        text = dump_ast_json(module)
        self.assertIsInstance(text, str)
        parsed = json.loads(text)
        self.assertEqual(parsed, ast_to_json(module))

    def test_directives_are_included(self):
        module = self.parse_ok('#cfg(target: "linux")\nfn f() {}\n')
        decl = ast_to_json(module)["decls"][0]
        self.assertIn("directives", decl)
        directive = decl["directives"][0]
        self.assertEqual(directive["kind"], "Directive")
        self.assertEqual(directive["name"], "cfg")
        target = directive["args"]["target"]
        self.assertEqual(target["kind"], "StrLit")
        self.assertEqual(target["value"], "linux")

    def test_generic_call_type_args_are_included(self):
        module = self.parse_ok(
            "fn f() {\n  let x = map[Int](xs)\n}\n"
        )
        let = ast_to_json(module)["decls"][0]["body"]["items"][0]
        call = let["init"]
        self.assertEqual(call["kind"], "Call")
        self.assertEqual(len(call["type_args"]), 1)
        self.assertEqual(call["type_args"][0]["name"], "Int")

    def test_span_offsets_are_stable(self):
        module = self.parse_ok("fn main() {}\n")
        data = ast_to_json(module)
        self.assertEqual(data["span"]["start_offset"], 0)
        decl = data["decls"][0]
        self.assertEqual(decl["span"]["start_line"], 1)
        self.assertEqual(decl["span"]["start_col"], 1)

    def test_import_kind_is_a_separate_field(self):
        module = self.parse_ok("import { x, y as z } from util::math\n")
        decl = ast_to_json(module)["decls"][0]
        # The node kind is always the class name; the import flavour lives in
        # its own field.
        self.assertEqual(decl["kind"], "ImportDecl")
        self.assertEqual(decl["import_kind"], "names")
        self.assertEqual(decl["path"], ["util", "math"])
        self.assertEqual([name["name"] for name in decl["names"]], ["x", "y"])

    def test_kitchen_sink_program(self):
        source = (
            "/// Module documentation.\n"
            "\n"
            "import util::math\n"
            "import { thing, other as alias } from util::stuff\n"
            "\n"
            "export struct Point {\n"
            "    x: Int,\n"
            "    y: Float,\n"
            "}\n"
            "\n"
            "struct Pair[A, B] {\n"
            "    first: A,\n"
            "    second: B,\n"
            "}\n"
            "\n"
            "enum Option[T] {\n"
            "    Some(T),\n"
            "    None,\n"
            "}\n"
            "\n"
            "trait Shape {\n"
            "    fn area(self) -> Int\n"
            "}\n"
            "\n"
            "impl Shape for Point {\n"
            "    fn area(self) -> Int {\n"
            "        self.x\n"
            "    }\n"
            "}\n"
            "\n"
            "@test\n"
            "fn helper(n: Int) -> Int {\n"
            "    let mut total: Int = 0\n"
            "    for i in 0..n {\n"
            "        total += i\n"
            "    }\n"
            "    if total > 10 {\n"
            "        total = 10\n"
            "    } else {\n"
            "        total\n"
            "    }\n"
            "    total\n"
            "}\n"
            "\n"
            "#cfg(target: \"linux\")\n"
            "fn main() -> Void {\n"
            "    let values: [Int] = [1, 2, 3]\n"
            "    let pair = Pair[Int, Str]{ first: 1, second: \"a\" }\n"
            "    let mapped = map[Int](values)\n"
            "    let found = values[0]\n"
            "    let slice = values[1..2]\n"
            "    let maybe: Int? = nil\n"
            "    match maybe {\n"
            "        nil => println(\"none\"),\n"
            "        1..9 => println(\"digit\"),\n"
            "        _ => println(\"some\"),\n"
            "    }\n"
            "}\n"
        )
        module, bag = parse(source)
        self.assertEqual(codes(bag), [])
        self.assertEqual(module.doc, "Module documentation.")
        data = ast_to_json(module)
        text = dump_ast_json(module)
        self.assertGreater(len(text), 100)
        kinds: set[str] = set()

        def walk(value):
            if isinstance(value, dict):
                kind = value.get("kind")
                if isinstance(kind, str):
                    kinds.add(kind)
                for item in value.values():
                    walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)

        walk(data)
        for expected in (
            "Module",
            "ImportDecl",
            "StructDecl",
            "EnumDecl",
            "TraitDecl",
            "ImplDecl",
            "FnDecl",
            "IfExpr",
            "ForExpr",
            "MatchExpr",
            "RangePat",
            "NilPat",
            "StructLit",
            "Call",
            "Slice",
            "Index",
            "TypeOptional",
            "TypeArray",
            "Directive",
        ):
            self.assertIn(expected, kinds)


if __name__ == "__main__":
    unittest.main()

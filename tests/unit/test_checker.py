"""Unit tests for :mod:`larkin.typesys` and :mod:`larkin.checker`.

The parser is a parallel work item, so these tests construct AST nodes directly
through the small builder DSL below.  That keeps the checker tests independent
from parser progress and lets them target exactly one semantic rule at a time.

Run with::

    python3 -m unittest tests.unit.test_checker -v
"""

from __future__ import annotations

import itertools
import unittest

from larkin import ast, typesys
from larkin.checker import check_module, host_target, qualify
from larkin.diag import DiagnosticBag
from larkin.span import Span

__all__ = ["TypesysTests", "CheckerAnnotationTests"]


# ---------------------------------------------------------------------------
# AST construction helpers
# ---------------------------------------------------------------------------

_span_counter = itertools.count(1)


def sp() -> Span:
    """A fresh synthetic span (unique line per call, so labels stay distinct)."""
    n = next(_span_counter)
    return Span("test.lk", n, 1, n, 2, n * 10, n * 10 + 1)


def btype(name: str) -> ast.TypeName:
    return ast.TypeName(name=name, args=[], qualifier=[], span=sp())


def tn(
    name: str,
    args: list[ast.TypeExpr] | None = None,
    qualifier: list[str] | None = None,
) -> ast.TypeName:
    return ast.TypeName(
        name=name,
        args=list(args or []),
        qualifier=list(qualifier or []),
        span=sp(),
    )


def tarr(elem: ast.TypeExpr) -> ast.TypeArray:
    return ast.TypeArray(elem=elem, span=sp())


def topt(inner: ast.TypeExpr) -> ast.TypeOptional:
    return ast.TypeOptional(inner=inner, span=sp())


def tfn(
    params: list[ast.TypeExpr], ret: ast.TypeExpr | None = None
) -> ast.TypeFn:
    return ast.TypeFn(params=list(params), ret=ret, span=sp())


def ttuple(items: list[ast.TypeExpr]) -> ast.TypeTuple:
    return ast.TypeTuple(items=list(items), span=sp())


def param(name: str, type_: ast.TypeExpr | None = None) -> ast.Param:
    return ast.Param(name=name, type=type_, span=sp())


def attr(name: str, *args: ast.Expr) -> ast.Attr:
    return ast.Attr(name=name, args=list(args), named={}, span=sp())


def directive(name: str, **args: ast.Expr) -> ast.Directive:
    return ast.Directive(name=name, args=dict(args), span=sp())


def fn(
    name: str,
    params: list[ast.Param] | None = None,
    ret: ast.TypeExpr | None = None,
    items: list[ast.Node] | None = None,
    *,
    exported: bool = True,
    type_params: list[str] | None = None,
    attrs: list[ast.Attr] | None = None,
    directives: list[ast.Directive] | None = None,
) -> ast.FnDecl:
    body = ast.Block(items=list(items or []), span=sp())
    node = ast.FnDecl(
        name=name,
        type_params=list(type_params or []),
        params=list(params or []),
        ret=ret,
        body=body,
        attrs=list(attrs or []),
        doc=None,
        exported=exported,
        span=sp(),
    )
    if directives is not None:
        node.directives = list(directives)
    return node


def sigfn(
    name: str,
    params: list[ast.Param] | None = None,
    ret: ast.TypeExpr | None = None,
    type_params: list[str] | None = None,
) -> ast.FnDecl:
    return ast.FnDecl(
        name=name,
        type_params=list(type_params or []),
        params=list(params or []),
        ret=ret,
        body=None,
        attrs=[],
        doc=None,
        exported=True,
        span=sp(),
    )


def struct(
    name: str,
    fields: list[tuple[str, ast.TypeExpr]],
    *,
    type_params: list[str] | None = None,
    exported: bool = True,
) -> ast.StructDecl:
    return ast.StructDecl(
        name=name,
        type_params=list(type_params or []),
        fields=[
            ast.FieldDecl(name=field_name, type=field_type, span=sp())
            for field_name, field_type in fields
        ],
        attrs=[],
        doc=None,
        exported=exported,
        span=sp(),
    )


def enum(
    name: str,
    variants: list[tuple[str, list[ast.TypeExpr]]],
    *,
    type_params: list[str] | None = None,
    exported: bool = True,
) -> ast.EnumDecl:
    return ast.EnumDecl(
        name=name,
        type_params=list(type_params or []),
        variants=[
            ast.VariantDecl(
                name=variant_name, payload=list(payload), span=sp()
            )
            for variant_name, payload in variants
        ],
        attrs=[],
        doc=None,
        exported=exported,
        span=sp(),
    )


def trait(
    name: str,
    methods: list[ast.FnDecl],
    *,
    type_params: list[str] | None = None,
    exported: bool = True,
) -> ast.TraitDecl:
    return ast.TraitDecl(
        name=name,
        type_params=list(type_params or []),
        methods=list(methods),
        attrs=[],
        doc=None,
        exported=exported,
        span=sp(),
    )


def impl(
    type_: ast.TypeExpr,
    methods: list[ast.FnDecl],
    trait_: ast.TypeExpr | None = None,
) -> ast.ImplDecl:
    return ast.ImplDecl(
        trait=trait_,
        type=type_,
        methods=list(methods),
        attrs=[],
        doc=None,
        span=sp(),
    )


def import_path(
    segments: list[str], alias: str | None = None
) -> ast.ImportDecl:
    return ast.ImportDecl(
        kind="path",
        path=list(segments),
        names=None,
        alias=alias,
        span=sp(),
    )


def import_names(
    segments: list[str], names: list[tuple[str, str | None]]
) -> ast.ImportDecl:
    return ast.ImportDecl(
        kind="names",
        path=list(segments),
        names=[
            ast.ImportName(name=name, alias=alias, span=sp())
            for name, alias in names
        ],
        alias=None,
        span=sp(),
    )


def module(*decls: ast.Node, path: str = "main") -> ast.Module:
    return ast.Module(
        module_path=path, decls=list(decls), doc=None, span=sp()
    )


# -- expressions ------------------------------------------------------------


def intlit(value: int = 0) -> ast.IntLit:
    return ast.IntLit(value=value, span=sp())


def floatlit(value: float = 0.0) -> ast.FloatLit:
    return ast.FloatLit(value=value, span=sp())


def boollit(value: bool = True) -> ast.BoolLit:
    return ast.BoolLit(value=value, span=sp())


def charlit(value: str = "a") -> ast.CharLit:
    return ast.CharLit(value=ord(value), span=sp())


def strlit(value: str = "") -> ast.StrLit:
    return ast.StrLit(value=value, span=sp())


def nil() -> ast.NilLit:
    return ast.NilLit(span=sp())


def var(name: str) -> ast.Var:
    return ast.Var(name=name, span=sp())


def path(*segments: str) -> ast.Path:
    return ast.Path(segments=list(segments), span=sp())


def arraylit(*items: ast.Expr) -> ast.ArrayLit:
    return ast.ArrayLit(items=list(items), span=sp())


def tuplelit(*items: ast.Expr) -> ast.TupleLit:
    return ast.TupleLit(items=list(items), span=sp())


def field(name: str, value: ast.Expr) -> ast.FieldInit:
    return ast.FieldInit(name=name, value=value, span=sp())


def structlit(
    type_expr: ast.TypeExpr, *fields: ast.FieldInit
) -> ast.StructLit:
    return ast.StructLit(type_expr=type_expr, fields=list(fields), span=sp())


def call(
    callee: ast.Expr,
    *args: ast.Expr,
    type_args: list[ast.TypeExpr] | None = None,
) -> ast.Call:
    return ast.Call(
        callee=callee,
        args=list(args),
        type_args=list(type_args) if type_args is not None else None,
        span=sp(),
    )


def fa(obj: ast.Expr, name: str) -> ast.FieldAccess:
    return ast.FieldAccess(obj=obj, name=name, span=sp())


def index(obj: ast.Expr, idx: ast.Expr) -> ast.Index:
    return ast.Index(obj=obj, index=idx, span=sp())


def slice_(
    obj: ast.Expr, start: ast.Expr | None = None, end: ast.Expr | None = None
) -> ast.Slice:
    return ast.Slice(obj=obj, start=start, end=end, span=sp())


def binop(op: str, left: ast.Expr, right: ast.Expr) -> ast.Binary:
    return ast.Binary(op=op, left=left, right=right, span=sp())


def unary(op: str, operand: ast.Expr) -> ast.Unary:
    return ast.Unary(op=op, operand=operand, span=sp())


def cast(value: ast.Expr, target: ast.TypeExpr) -> ast.Cast:
    return ast.Cast(value=value, target=target, span=sp())


def unwrap(operand: ast.Expr) -> ast.Unwrap:
    return ast.Unwrap(operand=operand, span=sp())


def range_expr(start: ast.Expr, end: ast.Expr) -> ast.RangeExpr:
    return ast.RangeExpr(start=start, end=end, span=sp())


def block(*items: ast.Node) -> ast.Block:
    return ast.Block(items=list(items), span=sp())


def _block_like(value):
    if value is None:
        return None
    if isinstance(value, ast.Block):
        return value
    if isinstance(value, list):
        return block(*value)
    return value


def let(
    name: str,
    init: ast.Expr,
    type_: ast.TypeExpr | None = None,
    *,
    mutable: bool = False,
) -> ast.LetStmt:
    return ast.LetStmt(
        name=name, type=type_, init=init, mutable=mutable, span=sp()
    )


def assign(target: ast.Expr, value: ast.Expr, op: str = "=") -> ast.Assign:
    return ast.Assign(target=target, op=op, value=value, span=sp())


def ret(value: ast.Expr | None = None) -> ast.ReturnExpr:
    return ast.ReturnExpr(value=value, span=sp())


def if_(
    cond: ast.Expr,
    then: ast.Block | list[ast.Node],
    else_: ast.Block | list[ast.Node] | ast.IfExpr | None = None,
) -> ast.IfExpr:
    return ast.IfExpr(
        cond=cond, then=_block_like(then), else_=_block_like(else_), span=sp()
    )


def while_(cond: ast.Expr, items: list[ast.Node]) -> ast.WhileExpr:
    return ast.WhileExpr(cond=cond, body=_block_like(items), span=sp())


def for_(
    name: str, iterable: ast.Expr, items: list[ast.Node] | None = None
) -> ast.ForExpr:
    return ast.ForExpr(
        name=name, iterable=iterable, body=_block_like(items or []), span=sp()
    )


def loop_(items: list[ast.Node]) -> ast.LoopExpr:
    return ast.LoopExpr(body=_block_like(items), span=sp())


def brk() -> ast.BreakExpr:
    return ast.BreakExpr(span=sp())


def cont() -> ast.ContinueExpr:
    return ast.ContinueExpr(span=sp())


def arm(
    pattern: ast.Pattern, body: ast.Expr, guard: ast.Expr | None = None
) -> ast.MatchArm:
    return ast.MatchArm(pattern=pattern, guard=guard, body=body, span=sp())


def match(subject: ast.Expr, arms: list[ast.MatchArm]) -> ast.MatchExpr:
    return ast.MatchExpr(subject=subject, arms=list(arms), span=sp())


def wild() -> ast.WildcardPat:
    return ast.WildcardPat(span=sp())


def bind(name: str) -> ast.BindingPat:
    return ast.BindingPat(name=name, span=sp())


def litpat(lit: ast.Expr) -> ast.LitPat:
    return ast.LitPat(lit=lit, span=sp())


def rangepat(lo: int, hi: int) -> ast.RangePat:
    return ast.RangePat(lo=lo, hi=hi, span=sp())


def enumpat(
    name: str,
    payload: list[ast.Pattern] | None = None,
    qualifier: str | None = None,
) -> ast.EnumPat:
    return ast.EnumPat(
        name=name,
        qualifier=qualifier,
        payload=list(payload or []),
        span=sp(),
    )


def tuplepat(items: list[ast.Pattern]) -> ast.TuplePat:
    return ast.TuplePat(items=list(items), span=sp())


def nilpat() -> ast.NilPat:
    return ast.NilPat(span=sp())


# ---------------------------------------------------------------------------
# Checker invocation helpers
# ---------------------------------------------------------------------------


def check(
    mod: ast.Module,
    deps: dict[str, typesys.Interface] | None = None,
) -> tuple[typesys.Interface, DiagnosticBag]:
    bag = DiagnosticBag()
    interface = check_module(mod, deps or {}, bag)
    return interface, bag


def errors(bag: DiagnosticBag) -> list:
    return bag.errors


def contents(bag: DiagnosticBag) -> list[str]:
    return [diagnostic.code for diagnostic in bag.diagnostics]


def error_codes(bag: DiagnosticBag) -> list[str]:
    return [diagnostic.code for diagnostic in bag.errors]


def warning_codes(bag: DiagnosticBag) -> list[str]:
    return [diagnostic.code for diagnostic in bag.warnings]


def find_decl(mod: ast.Module, name: str, kind=None):
    for decl in mod.decls:
        if getattr(decl, "name", None) != name:
            continue
        if kind is not None and not isinstance(decl, kind):
            continue
        return decl
    raise AssertionError(f"declaration {name!r} not found")


def find_impl(mod: ast.Module, type_name: str) -> ast.ImplDecl:
    for decl in mod.decls:
        if not isinstance(decl, ast.ImplDecl):
            continue
        type_expr = decl.type
        if isinstance(type_expr, ast.TypeName) and type_expr.name == type_name:
            return decl
    raise AssertionError(f"impl for {type_name!r} not found")


def find_method(impl_decl: ast.ImplDecl, name: str) -> ast.FnDecl:
    for method in impl_decl.methods:
        if method.name == name:
            return method
    raise AssertionError(f"method {name!r} not found")


def returned_value(decl: ast.FnDecl) -> ast.Expr:
    item = decl.body.items[-1]
    assert isinstance(item, ast.ReturnExpr), f"last item is {type(item).__name__}"
    assert item.value is not None
    return item.value


def make_fn_sig(
    name: str,
    params: tuple = (),
    ret=typesys.VOID,
    type_params: tuple = (),
) -> typesys.FnSig:
    return typesys.FnSig(
        name=name,
        type_params=type_params,
        params=params,
        ret=ret,
    )


# ---------------------------------------------------------------------------
# typesys tests
# ---------------------------------------------------------------------------


class TypesysTests(unittest.TestCase):
    def test_primitives_are_singletons(self) -> None:
        self.assertEqual(typesys.INT, typesys.PrimType("Int"))
        self.assertEqual(typesys.type_to_str(typesys.FLOAT), "Float")
        self.assertEqual(typesys.type_to_str(typesys.ANY), "Any")

    def test_type_to_str(self) -> None:
        self.assertEqual(typesys.type_to_str(typesys.INT), "Int")
        self.assertEqual(
            typesys.type_to_str(typesys.ArrayType(typesys.INT)), "[Int]"
        )
        self.assertEqual(
            typesys.type_to_str(
                typesys.TupleType((typesys.INT, typesys.STR))
            ),
            "(Int, Str)",
        )
        self.assertEqual(
            typesys.type_to_str(
                typesys.FnType((typesys.INT,), typesys.BOOL)
            ),
            "fn(Int) -> Bool",
        )
        self.assertEqual(
            typesys.type_to_str(
                typesys.NamedType("Pair", (typesys.INT, typesys.STR))
            ),
            "Pair[Int, Str]",
        )
        self.assertEqual(
            typesys.type_to_str(
                typesys.OptionalType(typesys.INT)
            ),
            "Int?",
        )
        self.assertEqual(
            typesys.type_to_str(typesys.TypeVar("T")), "T"
        )
        self.assertEqual(
            typesys.type_to_str(typesys.ErrorType()), "<error>"
        )

    def test_mangle_type(self) -> None:
        self.assertEqual(typesys.mangle_type(typesys.INT), "Int")
        self.assertEqual(
            typesys.mangle_type(typesys.ArrayType(typesys.INT)), "ArrInt"
        )
        self.assertEqual(
            typesys.mangle_type(
                typesys.NamedType("Pair", (typesys.INT, typesys.STR))
            ),
            "Pair_Int_Str",
        )
        self.assertEqual(
            typesys.mangle_type(typesys.TypeVar("T")), "T"
        )
        for type_ in (
            typesys.ArrayType(typesys.STR),
            typesys.NamedType("util::Pair", (typesys.INT,)),
            typesys.OptionalType(typesys.INT),
        ):
            self.assertNotIn("$", typesys.mangle_type(type_))

    def test_json_roundtrip(self) -> None:
        types_ = [
            typesys.INT,
            typesys.ArrayType(typesys.STR),
            typesys.TupleType((typesys.INT, typesys.BOOL)),
            typesys.FnType((typesys.INT,), typesys.VOID),
            typesys.NamedType("main::Pair", (typesys.INT,)),
            typesys.OptionalType(typesys.INT),
            typesys.TypeVar("T"),
            typesys.RangeType(),
            typesys.NIL,
            typesys.ErrorType(),
        ]
        for type_ in types_:
            encoded = typesys.type_to_json(type_)
            decoded = typesys.type_from_json(encoded)
            self.assertEqual(decoded, type_)

    def test_is_numeric_and_assignable(self) -> None:
        self.assertTrue(typesys.is_numeric(typesys.INT))
        self.assertTrue(typesys.is_numeric(typesys.FLOAT))
        self.assertFalse(typesys.is_numeric(typesys.STR))
        self.assertTrue(
            typesys.is_assignable(typesys.INT, typesys.INT)
        )
        self.assertFalse(
            typesys.is_assignable(typesys.INT, typesys.FLOAT)
        )
        self.assertFalse(
            typesys.is_assignable(typesys.FLOAT, typesys.INT)
        )
        self.assertTrue(
            typesys.is_assignable(typesys.ANY, typesys.FLOAT)
        )
        self.assertFalse(
            typesys.is_assignable(typesys.FLOAT, typesys.ANY)
        )
        self.assertTrue(
            typesys.is_assignable(typesys.ErrorType(), typesys.STR)
        )
        self.assertTrue(
            typesys.is_assignable(
                typesys.OptionalType(typesys.INT), typesys.INT
            )
        )
        self.assertTrue(
            typesys.is_assignable(
                typesys.OptionalType(typesys.INT),
                typesys.OptionalType(typesys.INT),
            )
        )
        self.assertFalse(
            typesys.is_assignable(
                typesys.INT, typesys.OptionalType(typesys.INT)
            )
        )

    def test_nil_type_assignability(self) -> None:
        self.assertEqual(typesys.type_to_str(typesys.NIL), "nil")
        self.assertEqual(typesys.mangle_type(typesys.NIL), "Nil")
        self.assertTrue(
            typesys.is_assignable(
                typesys.OptionalType(typesys.INT), typesys.NIL
            )
        )
        self.assertTrue(typesys.is_assignable(typesys.ANY, typesys.NIL))
        self.assertFalse(typesys.is_assignable(typesys.INT, typesys.NIL))
        self.assertFalse(
            typesys.is_assignable(typesys.NIL, typesys.INT)
        )
        self.assertTrue(typesys.is_assignable(typesys.NIL, typesys.NIL))

    def test_substitute_and_unify(self) -> None:
        variable = typesys.TypeVar("T")
        self.assertEqual(
            typesys.substitute(typesys.ArrayType(variable), {"T": typesys.INT}),
            typesys.ArrayType(typesys.INT),
        )
        mapping: dict[str, typesys.Type] = {}
        self.assertTrue(
            typesys.unify(variable, typesys.INT, mapping)
        )
        self.assertEqual(mapping["T"], typesys.INT)
        mapping = {}
        self.assertTrue(
            typesys.unify(
                typesys.ArrayType(variable),
                typesys.ArrayType(typesys.STR),
                mapping,
            )
        )
        self.assertEqual(mapping["T"], typesys.STR)
        mapping = {}
        self.assertFalse(
            typesys.unify(typesys.INT, typesys.STR, mapping)
        )

    def test_interface_json_and_hash(self) -> None:
        interface = typesys.Interface(module="main")
        interface.functions["add"] = make_fn_sig(
            "add", (typesys.INT, typesys.INT), typesys.INT
        )
        encoded = interface.to_json()
        decoded = typesys.Interface.from_json(encoded)
        self.assertEqual(decoded.to_json(), encoded)
        first = typesys.interface_hash(interface)
        second = typesys.interface_hash(typesys.Interface.from_json(encoded))
        self.assertEqual(first, second)
        self.assertEqual(len(first), 64)
        interface.functions["add"] = make_fn_sig(
            "add", (typesys.INT, typesys.INT), typesys.FLOAT
        )
        self.assertNotEqual(first, typesys.interface_hash(interface))

    def test_interface_private_names_roundtrip_and_hash(self) -> None:
        interface = typesys.Interface(module="main")
        interface.private_names = ("helper", "Hidden")
        encoded = interface.to_json()
        self.assertEqual(encoded["private_names"], ["helper", "Hidden"])
        decoded = typesys.Interface.from_json(encoded)
        self.assertEqual(decoded.private_names, ("helper", "Hidden"))
        before = typesys.interface_hash(interface)
        interface.private_names = ("helper",)
        self.assertNotEqual(before, typesys.interface_hash(interface))

    def test_struct_enum_trait_sig_shapes(self) -> None:
        struct_sig = typesys.StructSig(
            name="main::Pair",
            type_params=(),
            fields=(("a", typesys.INT), ("b", typesys.STR)),
        )
        self.assertEqual(struct_sig.field_names, ("a", "b"))
        self.assertEqual(struct_sig.field_types, (typesys.INT, typesys.STR))
        self.assertEqual(struct_sig.field_map()["b"], typesys.STR)
        enum_sig = typesys.EnumSig(
            name="main::Color",
            variants=(
                typesys.VariantSig("Red", 0),
                typesys.VariantSig("Some", 1, (typesys.INT,)),
            ),
        )
        self.assertEqual(enum_sig.variant_map()["Some"].tag, 1)
        self.assertEqual(
            enum_sig.variant_map()["Some"].payload, (typesys.INT,)
        )
        trait_sig = typesys.TraitSig(
            name="main::Shape",
            methods=(
                typesys.FnSig(
                    name="area",
                    params=(),
                    ret=typesys.INT,
                    is_method=True,
                    receiver_type=typesys.NamedType("main::Shape"),
                ),
            ),
        )
        self.assertIn("area", trait_sig.method_map())

    def test_fn_sig_helper(self) -> None:
        signature = typesys.fn_sig(
            "f", (typesys.INT,), typesys.BOOL, ("T",)
        )
        self.assertEqual(signature.name, "f")
        self.assertEqual(signature.type_params, ("T",))
        self.assertEqual(signature.params, (typesys.INT,))
        self.assertEqual(signature.ret, typesys.BOOL)


# ---------------------------------------------------------------------------
# Checker: annotations and happy paths
# ---------------------------------------------------------------------------


class CheckerAnnotationTests(unittest.TestCase):
    def test_function_annotations(self) -> None:
        mod = module(
            fn(
                "add",
                [param("a", btype("Int")), param("b", btype("Int"))],
                btype("Int"),
                [ret(binop("+", var("a"), var("b")))],
            )
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        decl = find_decl(mod, "add")
        self.assertEqual(decl.qualified_name, "main::add")
        self.assertEqual(decl.param_types, [typesys.INT, typesys.INT])
        self.assertEqual(decl.ret_type, typesys.INT)
        self.assertFalse(decl.generic)
        self.assertFalse(decl.is_method)
        self.assertIsNone(decl.trait_name)
        self.assertIsNone(decl.receiver_type)
        self.assertIn("add", interface.functions)

    def test_literal_types(self) -> None:
        integer = intlit(7)
        floating = floatlit(1.5)
        boolean = boollit(True)
        character = charlit("x")
        string = strlit("hello")
        array = arraylit(intlit(1), intlit(2))
        tuples = tuplelit(intlit(1), strlit("a"))
        mod = module(
            fn(
                "literals",
                [],
                btype("Int"),
                [
                    let("a", integer),
                    let("b", floating),
                    let("c", boolean),
                    let("d", character),
                    let("e", string),
                    let("f", array),
                    let("g", tuples),
                    ret(var("a")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertEqual(integer.type, typesys.INT)
        self.assertEqual(floating.type, typesys.FLOAT)
        self.assertEqual(boolean.type, typesys.BOOL)
        self.assertEqual(character.type, typesys.CHAR)
        self.assertEqual(string.type, typesys.STR)
        self.assertEqual(array.type, typesys.ArrayType(typesys.INT))
        self.assertEqual(
            tuples.type,
            typesys.TupleType((typesys.INT, typesys.STR)),
        )

    def test_let_inference_and_variable_use(self) -> None:
        first_use = var("a")
        second_use = var("b")
        mod = module(
            fn(
                "infer",
                [],
                btype("Float"),
                [
                    let("a", intlit(1)),
                    let("b", floatlit(2.5)),
                    let("c", first_use),
                    let("d", second_use),
                    ret(var("d")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertEqual(first_use.type, typesys.INT)
        self.assertEqual(second_use.type, typesys.FLOAT)

    def test_if_else_join_annotation(self) -> None:
        mod = module(
            fn(
                "choose",
                [param("c", btype("Bool"))],
                btype("Int"),
                [
                    ret(
                        if_(
                            var("c"),
                            [intlit(1)],
                            [binop("+", intlit(1), intlit(2))],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = returned_value(find_decl(mod, "choose"))
        self.assertEqual(value.type, typesys.INT)

    def test_match_annotation_and_subject_type(self) -> None:
        mod = module(
            fn(
                "describe",
                [param("b", btype("Bool"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("b"),
                            [
                                arm(litpat(boollit(True)), intlit(1)),
                                arm(litpat(boollit(False)), intlit(0)),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = returned_value(find_decl(mod, "describe"))
        self.assertEqual(value.type, typesys.INT)
        self.assertEqual(value.subject_type, typesys.BOOL)

    def test_struct_literal_annotations(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int")), ("b", btype("Str"))]),
            fn(
                "make",
                [],
                btype("Pair"),
                [
                    ret(
                        structlit(
                            tn("Pair"),
                            field("a", intlit(1)),
                            field("b", strlit("x")),
                        )
                    )
                ],
            ),
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        literal = returned_value(find_decl(mod, "make"))
        self.assertIsInstance(literal, ast.StructLit)
        self.assertEqual(literal.type_name, "main::Pair")
        self.assertEqual(literal.struct_type, typesys.NamedType("main::Pair"))
        self.assertEqual(literal.field_order, ["a", "b"])
        self.assertEqual(literal.type_expr.resolved_type, literal.struct_type)
        self.assertIn("Pair", interface.structs)
        struct_decl = find_decl(mod, "Pair")
        self.assertEqual(struct_decl.field_names, ["a", "b"])
        self.assertEqual(
            struct_decl.field_types, [typesys.INT, typesys.STR]
        )

    def test_field_access_annotation(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int")), ("b", btype("Str"))]),
            fn(
                "get",
                [param("p", btype("Pair"))],
                btype("Str"),
                [ret(fa(var("p"), "b"))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        access = returned_value(find_decl(mod, "get"))
        self.assertEqual(access.field_index, 1)
        self.assertEqual(access.type, typesys.STR)

    def test_method_call_annotations(self) -> None:
        mod = module(
            struct("Counter", [("value", btype("Int"))]),
            impl(
                tn("Counter"),
                [
                    fn(
                        "get",
                        [param("self")],
                        btype("Int"),
                        [ret(fa(var("self"), "value"))],
                    )
                ],
            ),
            fn(
                "read",
                [param("c", btype("Counter"))],
                btype("Int"),
                [ret(call(fa(var("c"), "get")))],
            ),
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "read"))
        self.assertEqual(call_node.call_kind, "method")
        self.assertTrue(call_node.is_method_call)
        self.assertEqual(call_node.target_name, "main::Counter::get")
        self.assertEqual(call_node.mono_args, [])
        self.assertEqual(call_node.mono_key, "main::Counter::get")
        self.assertEqual(
            call_node.receiver_type, typesys.NamedType("main::Counter")
        )
        access = call_node.callee
        self.assertEqual(access.method_name, "get")
        self.assertEqual(access.resolved_method, "main::Counter::get")
        method = find_method(find_impl(mod, "Counter"), "get")
        self.assertTrue(method.is_method)
        self.assertEqual(method.qualified_name, "main::Counter::get")
        self.assertEqual(
            method.receiver_type, typesys.NamedType("main::Counter")
        )
        self.assertEqual(method.param_types, [])
        self.assertEqual(len(interface.impls), 1)
        self.assertEqual(interface.impls[0].type_name, "main::Counter")

    def test_enum_construction_annotations(self) -> None:
        mod = module(
            enum("Color", [("Red", []), ("Green", [])]),
            fn(
                "red",
                [],
                btype("Color"),
                [ret(call(path("Color", "Red")))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "red"))
        self.assertEqual(call_node.call_kind, "enum_variant")
        self.assertEqual(call_node.target_name, "")
        self.assertEqual(call_node.enum_type_name, "main::Color")
        self.assertEqual(call_node.variant_tag, 0)
        self.assertEqual(call_node.payload_count, 0)
        self.assertEqual(call_node.type, typesys.NamedType("main::Color"))
        self.assertEqual(call_node.callee.binding_kind, "enum_variant")
        self.assertEqual(call_node.callee.variant_tag, 0)
        enum_decl = find_decl(mod, "Color")
        self.assertEqual(enum_decl.variant_names, ["Red", "Green"])
        self.assertEqual(enum_decl.variant_tags, {"Red": 0, "Green": 1})

    def test_enum_payload_construction(self) -> None:
        mod = module(
            enum("Option", [("Some", [btype("Int")]), ("None", [])]),
            fn(
                "some",
                [],
                btype("Option"),
                [ret(call(path("Option", "Some"), intlit(5)))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "some"))
        self.assertEqual(call_node.payload_count, 1)
        self.assertEqual(call_node.variant_tag, 0)

    def test_bare_variant_value(self) -> None:
        mod = module(
            enum("Color", [("Red", [])]),
            fn(
                "red",
                [],
                btype("Color"),
                [ret(path("Color", "Red"))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = returned_value(find_decl(mod, "red"))
        self.assertEqual(value.binding_kind, "enum_variant")
        self.assertEqual(value.enum_type_name, "main::Color")
        self.assertEqual(value.variant_tag, 0)
        self.assertEqual(value.type, typesys.NamedType("main::Color"))

    def test_option_annotations(self) -> None:
        mod = module(
            fn(
                "nothing",
                [],
                topt(btype("Int")),
                [ret(nil())],
            ),
            fn(
                "force",
                [param("value", topt(btype("Int")))],
                btype("Int"),
                [ret(unwrap(var("value")))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        nothing = returned_value(find_decl(mod, "nothing"))
        self.assertEqual(nothing.type, typesys.NIL)
        self.assertTrue(
            typesys.is_assignable(typesys.OptionalType(typesys.INT), nothing.type)
        )
        force = returned_value(find_decl(mod, "force"))
        self.assertEqual(force.type, typesys.INT)

    def test_cast_annotations(self) -> None:
        mod = module(
            fn(
                "to_float",
                [param("x", btype("Int"))],
                btype("Float"),
                [ret(cast(var("x"), btype("Float")))],
            ),
            fn(
                "to_char",
                [param("x", btype("Int"))],
                btype("Char"),
                [ret(cast(var("x"), btype("Char")))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        first = returned_value(find_decl(mod, "to_float"))
        self.assertEqual(first.cast_kind, "int_float")
        self.assertEqual(first.target_type, typesys.FLOAT)
        second = returned_value(find_decl(mod, "to_char"))
        self.assertEqual(second.cast_kind, "int_char")

    def test_for_iteration_kinds(self) -> None:
        mod = module(
            fn(
                "arrays",
                [param("xs", tarr(btype("Int")))],
                None,
                [for_("x", var("xs"))],
            ),
            fn(
                "strings",
                [param("s", btype("Str"))],
                None,
                [for_("c", var("s"))],
            ),
            fn(
                "ranges",
                [],
                None,
                [for_("i", range_expr(intlit(0), intlit(3)))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        arrays = find_decl(mod, "arrays")
        self.assertEqual(arrays.body.items[0].iter_kind, "array")
        strings = find_decl(mod, "strings")
        self.assertEqual(strings.body.items[0].iter_kind, "str")
        ranges = find_decl(mod, "ranges")
        self.assertEqual(ranges.body.items[0].iter_kind, "range")

    def test_string_index_and_slice_types(self) -> None:
        mod = module(
            fn(
                "char_at",
                [param("s", btype("Str")), param("i", btype("Int"))],
                btype("Char"),
                [ret(index(var("s"), var("i")))],
            ),
            fn(
                "cut",
                [param("s", btype("Str"))],
                btype("Str"),
                [ret(slice_(var("s"), intlit(0), intlit(2)))],
            ),
            fn(
                "cut_array",
                [param("xs", tarr(btype("Int")))],
                tarr(btype("Int")),
                [ret(slice_(var("xs"), intlit(0), None))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertEqual(
            returned_value(find_decl(mod, "char_at")).type, typesys.CHAR
        )
        self.assertEqual(
            returned_value(find_decl(mod, "cut")).type, typesys.STR
        )
        self.assertEqual(
            returned_value(find_decl(mod, "cut_array")).type,
            typesys.ArrayType(typesys.INT),
        )

    def test_trait_annotations_and_dispatch(self) -> None:
        mod = module(
            trait(
                "Shape",
                [sigfn("area", [param("self")], btype("Int"))],
            ),
            struct("Square", [("side", btype("Int"))]),
            impl(
                tn("Square"),
                [
                    fn(
                        "area",
                        [param("self")],
                        btype("Int"),
                        [
                            ret(
                                binop(
                                    "*",
                                    fa(var("self"), "side"),
                                    fa(var("self"), "side"),
                                )
                            )
                        ],
                    )
                ],
                trait_=tn("Shape"),
            ),
            fn(
                "measure",
                [param("shape", btype("Square"))],
                btype("Int"),
                [ret(call(fa(var("shape"), "area")))],
            ),
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        trait_decl = find_decl(mod, "Shape")
        self.assertEqual(trait_decl.qualified_name, "main::Shape")
        self.assertIn("area", trait_decl.method_sigs)
        self.assertTrue(trait_decl.method_sigs["area"].is_method)
        self.assertIsNotNone(trait_decl.method_sigs["area"].receiver_type)
        impl_decl = find_impl(mod, "Square")
        self.assertEqual(impl_decl.type_name, "main::Square")
        self.assertEqual(impl_decl.trait_name, "main::Shape")
        call_node = returned_value(find_decl(mod, "measure"))
        self.assertEqual(call_node.target_name, "main::Square::area")
        self.assertIn("Shape", interface.traits)
        self.assertEqual(interface.traits["Shape"].methods[0].name, "area")

    def test_interface_exports_only_exported_items(self) -> None:
        mod = module(
            struct("PublicStruct", [("a", btype("Int"))]),
            struct("PrivateStruct", [("a", btype("Int"))], exported=False),
            fn("public_fn", [], None, []),
            fn("private_fn", [], None, [], exported=False),
            fn(
                "maker",
                [],
                btype("PublicStruct"),
                [
                    ret(
                        structlit(
                            tn("PublicStruct"), field("a", intlit(1))
                        )
                    )
                ],
            ),
        )
        interface, bag = check(mod)
        self.assertEqual(error_codes(bag), [])
        self.assertIn("public_fn", interface.functions)
        self.assertNotIn("private_fn", interface.functions)
        self.assertIn("PublicStruct", interface.structs)
        self.assertNotIn("PrivateStruct", interface.structs)

    def test_always_returns_interface(self) -> None:
        mod = module(fn("broken", [param("x")], btype("Nope"), []))
        interface, bag = check(mod)
        self.assertIsInstance(interface, typesys.Interface)
        self.assertIn("E2003", contents(bag))


# ---------------------------------------------------------------------------
# Checker: scopes, resolution and definitions
# ---------------------------------------------------------------------------


class CheckerResolutionTests(unittest.TestCase):
    def test_undefined_variable(self) -> None:
        mod = module(fn("f", [], btype("Int"), [ret(var("missing"))]))
        _, bag = check(mod)
        self.assertIn("E2001", contents(bag))

    def test_undefined_function(self) -> None:
        mod = module(fn("f", [], None, [call(var("nope"))]))
        _, bag = check(mod)
        self.assertIn("E2002", contents(bag))

    def test_undefined_type(self) -> None:
        mod = module(fn("f", [param("x", btype("Missing"))], None, []))
        _, bag = check(mod)
        self.assertIn("E2003", contents(bag))

    def test_duplicate_definitions(self) -> None:
        mod = module(
            fn("f", [], None, []),
            fn("f", [], None, []),
            struct("T", [("a", btype("Int"))]),
            enum("T", []),
        )
        _, bag = check(mod)
        duplicates = [d for d in bag.diagnostics if d.code == "E2004"]
        self.assertGreaterEqual(len(duplicates), 2)
        self.assertTrue(
            any(
                any(label.key == "previous_definition" for label in diag.labels)
                for diag in duplicates
            )
        )

    def test_duplicate_parameter(self) -> None:
        mod = module(
            fn(
                "f",
                [param("x", btype("Int")), param("x", btype("Int"))],
                None,
                [],
            )
        )
        _, bag = check(mod)
        self.assertIn("E2014", contents(bag))

    def test_assignment_to_immutable_binding(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("x", intlit(1)), assign(var("x"), intlit(2))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E2005", contents(bag))

    def test_assignment_to_mutable_binding(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                btype("Int"),
                [
                    let("x", intlit(1), mutable=True),
                    assign(var("x"), intlit(2)),
                    ret(var("x")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_reassignment_type_mismatch(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [
                    let("x", intlit(1), btype("Int"), mutable=True),
                    assign(var("x"), strlit("a")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3014", contents(bag))

    def test_break_continue_outside_loop(self) -> None:
        mod = module(
            fn("f", [], None, [brk()]),
            fn("g", [], None, [cont()]),
        )
        _, bag = check(mod)
        self.assertIn("E2006", contents(bag))
        self.assertIn("E2007", contents(bag))

    def test_break_continue_inside_loop(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [
                    loop_([if_(boollit(True), [brk()]), cont()]),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

    def test_self_outside_method(self) -> None:
        mod = module(fn("f", [], None, [let("x", var("self"))]))
        _, bag = check(mod)
        self.assertIn("E2017", contents(bag))

    def test_shadowing_warning(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                btype("Int"),
                [let("x", intlit(1)), let("x", intlit(2)), ret(var("x"))],
            )
        )
        _, bag = check(mod)
        self.assertIn("W0005", warning_codes(bag))

    def test_unused_variable_and_underscore(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("unused", intlit(1)), let("_ignored", intlit(2))],
            )
        )
        _, bag = check(mod)
        warnings = warning_codes(bag)
        self.assertIn("W0001", warnings)
        unused_messages = [
            diag
            for diag in bag.warnings
            if diag.code == "W0001" and diag.args.get("name") == "unused"
        ]
        self.assertEqual(len(unused_messages), 1)
        ignored = [
            diag
            for diag in bag.warnings
            if diag.code == "W0001" and diag.args.get("name") == "_ignored"
        ]
        self.assertEqual(ignored, [])

    def test_unused_parameter(self) -> None:
        mod = module(fn("f", [param("value", btype("Int"))], None, []))
        _, bag = check(mod)
        self.assertIn("W0008", warning_codes(bag))

    def test_unnecessary_mut(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("x", intlit(1), mutable=True)],
            )
        )
        _, bag = check(mod)
        self.assertIn("W0004", warning_codes(bag))

    def test_unreachable_code(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                btype("Int"),
                [ret(intlit(1)), let("x", intlit(2))],
            )
        )
        _, bag = check(mod)
        self.assertIn("W0003", warning_codes(bag))

    def test_unused_private_function(self) -> None:
        mod = module(
            fn("private_helper", [], None, [], exported=False),
        )
        _, bag = check(mod)
        self.assertIn("W0007", warning_codes(bag))
    def test_used_private_function_not_warned(self) -> None:
        mod = module(
            fn("private_helper", [], None, [], exported=False),
            fn("main", [], None, [call(var("private_helper"))], exported=False),
        )
        _, bag = check(mod)
        self.assertNotIn("W0007", warning_codes(bag))

    def test_deprecated_item_warning(self) -> None:
        mod = module(
            fn(
                "old_api",
                [],
                None,
                [],
                attrs=[attr("deprecated", strlit("use new_api"))],
            ),
            fn("caller", [], None, [call(var("old_api"))]),
        )
        _, bag = check(mod)
        self.assertIn("W0006", warning_codes(bag))

    def test_unknown_attribute_warning(self) -> None:
        mod = module(
            fn("f", [], None, [], attrs=[attr("mystery")])
        )
        _, bag = check(mod)
        self.assertIn("W0602", warning_codes(bag))

    def test_known_attributes_accepted(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [],
                attrs=[attr("inline"), attr("deprecated")],
            )
        )
        _, bag = check(mod)
        self.assertNotIn("W0602", warning_codes(bag))

    def test_cfg_matching_declaration_kept(self) -> None:
        mod = module(
            fn(
                "kept",
                [],
                None,
                [],
                directives=[directive("cfg", target=strlit(host_target()))],
            )
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertIn("kept", interface.functions)

    def test_cfg_non_matching_declaration_skipped(self) -> None:
        other = "windows" if host_target() != "windows" else "linux"
        mod = module(
            fn(
                "skipped",
                [],
                None,
                [],
                directives=[directive("cfg", target=strlit(other))],
            )
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertNotIn("skipped", interface.functions)
        self.assertFalse(hasattr(find_decl(mod, "skipped"), "qualified_name"))

    def test_unknown_directive_warning(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [],
                directives=[directive("mystery")],
            )
        )
        _, bag = check(mod)
        self.assertIn("W0603", warning_codes(bag))


# ---------------------------------------------------------------------------
# Checker: type errors
# ---------------------------------------------------------------------------


class CheckerTypeTests(unittest.TestCase):
    def test_no_implicit_numeric_conversion(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                btype("Int"),
                [ret(binop("+", intlit(1), floatlit(1.5)))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3002", contents(bag))

    def test_unsupported_operator(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("x", binop("%", strlit("a"), strlit("b")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3003", contents(bag))

    def test_any_operations_rejected(self) -> None:
        mod = module(
            fn(
                "f",
                [param("value", btype("Any"))],
                btype("Int"),
                [ret(binop("+", var("value"), intlit(1)))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3003", contents(bag))

    def test_any_passing_allowed(self) -> None:
        mod = module(
            fn(
                "f",
                [param("value", btype("Any"))],
                None,
                [call(var("print"), var("value"))],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_condition_must_be_bool(self) -> None:
        mod = module(fn("f", [], None, [while_(intlit(1), [])]))
        _, bag = check(mod)
        self.assertIn("E3004", contents(bag))

    def test_if_branch_mismatch(self) -> None:
        mod = module(
            fn(
                "f",
                [param("c", btype("Bool"))],
                btype("Int"),
                [ret(if_(var("c"), [intlit(1)], [strlit("a")]))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3010", contents(bag))

    def test_match_arm_mismatch(self) -> None:
        mod = module(
            fn(
                "f",
                [param("c", btype("Bool"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("c"),
                            [
                                arm(litpat(boollit(True)), intlit(1)),
                                arm(litpat(boollit(False)), strlit("a")),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3011", contents(bag))

    def test_non_exhaustive_bool_match(self) -> None:
        mod = module(
            fn(
                "f",
                [param("c", btype("Bool"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("c"),
                            [arm(litpat(boollit(True)), intlit(1))],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3012", contents(bag))

    def test_non_exhaustive_int_match(self) -> None:
        mod = module(
            fn(
                "f",
                [param("n", btype("Int"))],
                btype("Str"),
                [
                    ret(
                        match(
                            var("n"),
                            [arm(rangepat(0, 9), strlit("digit"))],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3012", contents(bag))

    def test_exhaustive_int_match_with_wildcard(self) -> None:
        mod = module(
            fn(
                "f",
                [param("n", btype("Int"))],
                btype("Str"),
                [
                    ret(
                        match(
                            var("n"),
                            [
                                arm(rangepat(0, 9), strlit("digit")),
                                arm(wild(), strlit("other")),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

    def test_non_exhaustive_enum_match(self) -> None:
        mod = module(
            enum("Color", [("Red", []), ("Green", [])]),
            fn(
                "f",
                [param("c", btype("Color"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("c"),
                            [arm(enumpat("Red"), intlit(1))],
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3012", contents(bag))

    def test_wrong_argument_count(self) -> None:
        mod = module(
            fn(
                "add",
                [param("a", btype("Int")), param("b", btype("Int"))],
                btype("Int"),
                [ret(binop("+", var("a"), var("b")))],
            ),
            fn("f", [], None, [call(var("add"), intlit(1))]),
        )
        _, bag = check(mod)
        self.assertIn("E3005", contents(bag))

    def test_wrong_argument_type(self) -> None:
        mod = module(
            fn(
                "take",
                [param("a", btype("Int"))],
                None,
                [],
            ),
            fn("f", [], None, [call(var("take"), strlit("a"))]),
        )
        _, bag = check(mod)
        self.assertIn("E3006", contents(bag))

    def test_not_callable(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("x", intlit(1)), call(var("x"))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3007", contents(bag))

    def test_not_indexable(self) -> None:
        mod = module(
            fn(
                "f",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(index(var("x"), intlit(0)))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3008", contents(bag))

    def test_index_must_be_int(self) -> None:
        mod = module(
            fn(
                "f",
                [param("xs", tarr(btype("Int")))],
                btype("Int"),
                [ret(index(var("xs"), strlit("a")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3009", contents(bag))

    def test_nil_requires_optional(self) -> None:
        mod = module(
            fn("f", [], btype("Int"), [ret(nil())])
        )
        _, bag = check(mod)
        self.assertIn("E3017", contents(bag))
        diagnostic = next(d for d in bag.diagnostics if d.code == "E3017")
        self.assertEqual(diagnostic.args.get("found"), "Int")

    def test_nil_without_context_found_nil(self) -> None:
        mod = module(fn("f", [], None, [let("x", nil())]))
        _, bag = check(mod)
        self.assertIn("E3017", contents(bag))
        diagnostic = next(d for d in bag.diagnostics if d.code == "E3017")
        self.assertEqual(diagnostic.args.get("found"), "nil")

    def test_nil_in_optional_context(self) -> None:
        mod = module(
            fn("f", [], topt(btype("Int")), [ret(nil())])
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_unwrap_non_optional(self) -> None:
        mod = module(
            fn(
                "f",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(unwrap(var("x")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3018", contents(bag))

    def test_empty_array_needs_annotation(self) -> None:
        mod = module(
            fn("f", [], None, [let("xs", arraylit())])
        )
        _, bag = check(mod)
        self.assertIn("E3023", contents(bag))

    def test_empty_array_with_annotation(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                tarr(btype("Int")),
                [let("xs", arraylit(), tarr(btype("Int"))), ret(var("xs"))],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_invalid_cast(self) -> None:
        mod = module(
            fn(
                "f",
                [param("s", btype("Str"))],
                btype("Int"),
                [ret(cast(var("s"), btype("Int")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3022", contents(bag))

    def test_pattern_type_mismatch(self) -> None:
        mod = module(
            fn(
                "f",
                [param("n", btype("Int"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("n"),
                            [
                                arm(litpat(strlit("a")), intlit(1)),
                                arm(wild(), intlit(0)),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3024", contents(bag))

    def test_return_type_mismatch(self) -> None:
        mod = module(fn("f", [], btype("Int"), [ret(strlit("a"))]))
        _, bag = check(mod)
        self.assertIn("E3015", contents(bag))

    def test_missing_return_value(self) -> None:
        mod = module(fn("f", [], btype("Int"), [ret()]))
        _, bag = check(mod)
        self.assertIn("E3026", contents(bag))

    def test_missing_implicit_return(self) -> None:
        mod = module(fn("f", [], btype("Int"), [let("x", intlit(1))]))
        _, bag = check(mod)
        self.assertIn("E3026", contents(bag))

    def test_missing_parameter_annotation(self) -> None:
        mod = module(fn("f", [param("x")], None, []))
        _, bag = check(mod)
        self.assertIn("E3013", contents(bag))

    def test_trait_used_as_type(self) -> None:
        mod = module(
            trait("Shape", [sigfn("area", [param("self")], btype("Int"))]),
            fn("f", [param("s", btype("Shape"))], None, []),
        )
        _, bag = check(mod)
        self.assertIn("E3020", contents(bag))

    def test_unsupported_unary_operators(self) -> None:
        mod = module(
            fn(
                "f",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(unary("&", var("x")))],
            ),
            fn(
                "g",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(unary("*", var("x")))],
            ),
        )
        _, bag = check(mod)
        # `&x` is now a managed pointer; `*x` on an Int reports E2008.
        self.assertEqual(contents(bag).count("E2008"), 1)


    def test_invalid_assignment_target(self) -> None:
        mod = module(
            fn("f", [], None, [assign(intlit(1), intlit(2))])
        )
        _, bag = check(mod)
        self.assertIn("E1010", contents(bag))

    def test_every_expression_is_annotated(self) -> None:
        range_node = range_expr(intlit(0), intlit(3))
        slice_node = slice_(arraylit(intlit(1)), intlit(0), intlit(1))
        assign_node = assign(var("total"), intlit(1))
        mod = module(
            fn(
                "f",
                [param("flag", btype("Bool")), param("n", btype("Int"))],
                btype("Int"),
                [
                    let("total", intlit(0), mutable=True),
                    while_(var("flag"), [assign_node]),
                    for_("i", range_node, []),
                    loop_([brk()]),
                    if_(
                        var("flag"),
                        [let("first", intlit(1))],
                        [let("extra", slice_node)],
                    ),
                    let(
                        "labels",
                        match(
                            var("n"),
                            [
                                arm(litpat(intlit(0)), strlit("zero")),
                                arm(wild(), strlit("many")),
                            ],
                        ),
                    ),
                    ret(var("n")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

        def walk(node: ast.Node):
            yield node
            for value in vars(node).values():
                if isinstance(value, ast.Node):
                    yield from walk(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, ast.Node):
                            yield from walk(item)

        for node in walk(mod):
            if isinstance(node, ast.Expr):
                self.assertTrue(
                    hasattr(node, "type"),
                    f"{type(node).__name__} has no .type",
                )
            if isinstance(node, ast.TypeExpr):
                self.assertTrue(
                    hasattr(node, "resolved_type"),
                    f"{type(node).__name__} has no .resolved_type",
                )

    def test_identifier_resolution_priority(self) -> None:
        mod = module(
            fn("value", [], btype("Int"), [ret(intlit(1))]),
            fn(
                "f",
                [param("value", btype("Str"))],
                btype("Str"),
                [ret(var("value"))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        returned = returned_value(find_decl(mod, "f"))
        self.assertEqual(returned.type, typesys.STR)
        self.assertEqual(returned.binding_kind, "local")


# ---------------------------------------------------------------------------
# Checker: structs, enums and patterns
# ---------------------------------------------------------------------------


class CheckerStructEnumTests(unittest.TestCase):
    def test_unknown_struct_field(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int"))]),
            fn(
                "f",
                [],
                btype("Pair"),
                [
                    ret(
                        structlit(
                            tn("Pair"),
                            field("a", intlit(1)),
                            field("b", intlit(2)),
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E2009", contents(bag))

    def test_missing_struct_field(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int")), ("b", btype("Str"))]),
            fn(
                "f",
                [],
                btype("Pair"),
                [
                    ret(
                        structlit(
                            tn("Pair"), field("a", intlit(1))
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E2010", contents(bag))

    def test_duplicate_struct_field(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int"))]),
            fn(
                "f",
                [],
                btype("Pair"),
                [
                    ret(
                        structlit(
                            tn("Pair"),
                            field("a", intlit(1)),
                            field("a", intlit(2)),
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E2011", contents(bag))

    def test_struct_field_type_mismatch(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int"))]),
            fn(
                "f",
                [],
                btype("Pair"),
                [
                    ret(
                        structlit(
                            tn("Pair"), field("a", strlit("x"))
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3001", contents(bag))

    def test_struct_literal_of_enum_rejected(self) -> None:
        mod = module(
            enum("Color", [("Red", [])]),
            fn(
                "f",
                [],
                btype("Color"),
                [ret(structlit(tn("Color")))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3021", contents(bag))

    def test_duplicate_struct_declaration_field(self) -> None:
        mod = module(
            struct("Pair", [("a", btype("Int")), ("a", btype("Str"))])
        )
        _, bag = check(mod)
        self.assertIn("E2011", contents(bag))

    def test_unknown_enum_variant(self) -> None:
        mod = module(
            enum("Color", [("Red", [])]),
            fn(
                "f",
                [],
                btype("Color"),
                [ret(call(path("Color", "Purple")))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E2012", contents(bag))

    def test_enum_payload_arity(self) -> None:
        mod = module(
            enum("Option", [("Some", [btype("Int")])]),
            fn(
                "f",
                [],
                btype("Option"),
                [ret(call(path("Option", "Some")))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3005", contents(bag))

    def test_enum_payload_type_mismatch(self) -> None:
        mod = module(
            enum("Option", [("Some", [btype("Int")])]),
            fn(
                "f",
                [],
                btype("Option"),
                [ret(call(path("Option", "Some"), strlit("x")))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3001", contents(bag))

    def test_enum_pattern_tag_and_exhaustiveness(self) -> None:
        mod = module(
            enum("Color", [("Red", []), ("Green", [])]),
            fn(
                "f",
                [param("c", btype("Color"))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("c"),
                            [
                                arm(enumpat("Red"), intlit(1)),
                                arm(enumpat("Green"), intlit(2)),
                            ],
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        match_node = returned_value(find_decl(mod, "f"))
        self.assertEqual(match_node.subject_type, typesys.NamedType("main::Color"))
        self.assertEqual(match_node.arms[0].pattern.tag, 0)
        self.assertEqual(match_node.arms[1].pattern.tag, 1)
        self.assertEqual(
            match_node.arms[0].pattern.enum_type_name, "main::Color"
        )

    def test_tuple_pattern_and_type(self) -> None:
        mod = module(
            fn(
                "f",
                [param("pair", ttuple([btype("Int"), btype("Str")]))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("pair"),
                            [
                                arm(
                                    tuplepat(
                                        [litpat(intlit(1)), bind("s")]
                                    ),
                                    intlit(1),
                                ),
                                arm(wild(), intlit(0)),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_optional_nil_match(self) -> None:
        mod = module(
            fn(
                "f",
                [param("value", topt(btype("Int")))],
                btype("Int"),
                [
                    ret(
                        match(
                            var("value"),
                            [
                                arm(nilpat(), intlit(0)),
                                arm(wild(), intlit(1)),
                            ],
                        )
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_generic_struct_inference_and_layout(self) -> None:
        mod = module(
            struct("Box", [("value", btype("T"))], type_params=["T"]),
            fn(
                "make",
                [],
                tn("Box", [btype("Int")]),
                [
                    ret(
                        structlit(
                            tn("Box", [btype("Int")]),
                            field("value", intlit(1)),
                        )
                    )
                ],
            ),
            fn(
                "make_inferred",
                [],
                tn("Box", [btype("Int")]),
                [
                    ret(
                        structlit(
                            tn("Box"), field("value", intlit(1))
                        )
                    )
                ],
            ),
        )
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        literal = returned_value(find_decl(mod, "make"))
        self.assertEqual(
            literal.struct_type,
            typesys.NamedType("main::Box", (typesys.INT,)),
        )
        inferred = returned_value(find_decl(mod, "make_inferred"))
        self.assertEqual(
            inferred.struct_type,
            typesys.NamedType("main::Box", (typesys.INT,)),
        )
        self.assertIn("Box", interface.structs)
        self.assertEqual(interface.structs["Box"].type_params, ("T",))

    def test_generic_field_access_substituted(self) -> None:
        mod = module(
            struct("Box", [("value", btype("T"))], type_params=["T"]),
            fn(
                "read",
                [param("box", tn("Box", [btype("Int")]))],
                btype("Int"),
                [ret(fa(var("box"), "value"))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        access = returned_value(find_decl(mod, "read"))
        self.assertEqual(access.type, typesys.INT)

    def test_generic_struct_arity_error(self) -> None:
        mod = module(
            struct("Box", [("value", btype("T"))], type_params=["T"]),
            fn(
                "f",
                [],
                None,
                [
                    let(
                        "box",
                        structlit(
                            tn("Box", [btype("Int"), btype("Str")]),
                            field("value", intlit(1)),
                        ),
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3016", contents(bag))

    def test_impl_for_foreign_type(self) -> None:
        dependency = typesys.Interface(module="dep")
        dependency.structs["Ext"] = typesys.StructSig(name="dep::Ext")
        mod = module(
            import_names(["dep"], [("Ext", None)]),
            impl(
                tn("Ext"),
                [fn("get", [param("self")], btype("Int"), [ret(intlit(0))])],
            ),
        )
        _, bag = check(mod, {"dep": dependency})
        self.assertIn("E3025", contents(bag))

    def test_impl_method_missing_for_trait(self) -> None:
        mod = module(
            trait("Shape", [sigfn("area", [param("self")], btype("Int"))]),
            struct("Square", [("side", btype("Int"))]),
            impl(tn("Square"), [], trait_=tn("Shape")),
        )
        _, bag = check(mod)
        self.assertIn("E3019", contents(bag))


# ---------------------------------------------------------------------------
# Checker: generics
# ---------------------------------------------------------------------------


class CheckerGenericTests(unittest.TestCase):
    def _identity_module(self) -> ast.Module:
        return module(
            fn(
                "identity",
                [param("value", btype("T"))],
                btype("T"),
                [ret(var("value"))],
                type_params=["T"],
            )
        )

    def test_generic_function_signature(self) -> None:
        mod = self._identity_module()
        interface, bag = check(mod)
        self.assertEqual(errors(bag), [])
        decl = find_decl(mod, "identity")
        self.assertTrue(decl.generic)
        self.assertEqual(decl.param_types, [typesys.TypeVar("T")])
        self.assertEqual(decl.ret_type, typesys.TypeVar("T"))
        self.assertIn("identity", interface.functions)
        self.assertEqual(interface.functions["identity"].type_params, ("T",))

    def test_generic_call_inference(self) -> None:
        module_decls = self._identity_module()
        module_decls.decls.append(
            fn(
                "use",
                [],
                btype("Int"),
                [ret(call(var("identity"), intlit(5)))],
            )
        )
        _, bag = check(module_decls)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(module_decls, "use"))
        self.assertEqual(call_node.call_kind, "fn")
        self.assertEqual(call_node.target_name, "main::identity")
        self.assertEqual(call_node.mono_args, [typesys.INT])
        self.assertEqual(call_node.mono_key, "main::identity$Int")
        self.assertEqual(call_node.type, typesys.INT)

    def test_generic_call_explicit_type_args(self) -> None:
        module_decls = self._identity_module()
        module_decls.decls.append(
            fn(
                "use",
                [],
                btype("Float"),
                [
                    ret(
                        call(
                            var("identity"),
                            floatlit(1.5),
                            type_args=[btype("Float")],
                        )
                    )
                ],
            )
        )
        _, bag = check(module_decls)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(module_decls, "use"))
        self.assertEqual(call_node.mono_args, [typesys.FLOAT])
        self.assertEqual(call_node.mono_key, "main::identity$Float")

    def test_generic_call_wrong_explicit_arity(self) -> None:
        module_decls = self._identity_module()
        module_decls.decls.append(
            fn(
                "use",
                [],
                btype("Int"),
                [
                    ret(
                        call(
                            var("identity"),
                            intlit(1),
                            type_args=[btype("Int"), btype("Str")],
                        )
                    )
                ],
            )
        )
        _, bag = check(module_decls)
        self.assertIn("E3016", contents(bag))

    def test_generic_function_as_value_rejected(self) -> None:
        module_decls = self._identity_module()
        module_decls.decls.append(
            fn(
                "use",
                [],
                None,
                [let("callback", var("identity"))],
            )
        )
        _, bag = check(module_decls)
        self.assertIn("E3027", contents(bag))

    def test_generic_calling_generic_uses_template(self) -> None:
        mod = module(
            fn(
                "identity",
                [param("value", btype("T"))],
                btype("T"),
                [ret(var("value"))],
                type_params=["T"],
            ),
            fn(
                "wrap",
                [param("value", btype("T"))],
                btype("T"),
                [
                    ret(
                        call(var("identity"), var("value"))
                    )
                ],
                type_params=["T"],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])
        call_node = returned_value(find_decl(mod, "wrap"))
        self.assertIsNone(call_node.mono_key)
        self.assertEqual(call_node.mono_args, [])
        self.assertEqual(call_node.target_name, "main::identity")

    def test_non_generic_call_mono_key_is_qualified_name(self) -> None:
        mod = module(
            fn("helper", [], btype("Int"), [ret(intlit(1))]),
            fn("use", [], btype("Int"), [ret(call(var("helper")))]),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "use"))
        self.assertEqual(call_node.mono_key, "main::helper")
        self.assertEqual(call_node.mono_args, [])

    def test_explicit_type_args_on_non_generic_call(self) -> None:
        mod = module(
            fn("helper", [], btype("Int"), [ret(intlit(1))]),
            fn(
                "use",
                [],
                btype("Int"),
                [
                    ret(
                        call(
                            var("helper"),
                            type_args=[btype("Int")],
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3016", contents(bag))


    def test_generic_enum_contextual_variant_in_call(self) -> None:
        mod = module(
            enum(
                "Option2",
                [("None2", []), ("Some2", [btype("T")])],
                type_params=["T"],
            ),
            fn(
                "unwrap_or",
                [
                    param("o", tn("Option2", [btype("T")])),
                    param("fallback", btype("T")),
                ],
                btype("T"),
                [ret(var("fallback"))],
                type_params=["T"],
            ),
            fn(
                "use",
                [],
                btype("Int"),
                [
                    ret(
                        call(
                            var("unwrap_or"),
                            path("Option2", "None2"),
                            intlit(9),
                            type_args=[btype("Int")],
                        )
                    )
                ],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "use"))
        self.assertEqual(call_node.mono_args, [typesys.INT])
        self.assertEqual(call_node.mono_key, "main::unwrap_or$Int")
        variant = call_node.args[0]
        self.assertEqual(variant.type, typesys.NamedType("main::Option2", (typesys.INT,)))

    def test_generic_enum_contextual_variant_in_let(self) -> None:
        mod = module(
            enum(
                "Option2",
                [("None2", []), ("Some2", [btype("T")])],
                type_params=["T"],
            ),
            fn(
                "f",
                [],
                None,
                [
                    let(
                        "empty",
                        path("Option2", "None2"),
                        tn("Option2", [btype("Int")]),
                    ),
                ],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = find_decl(mod, "f").body.items[0].init
        self.assertEqual(
            value.type, typesys.NamedType("main::Option2", (typesys.INT,))
        )

    def test_generic_enum_explicit_path_type_args(self) -> None:
        variant_path = path("Option2", "None2")
        variant_path.type_args = [btype("Int")]
        mod = module(
            enum(
                "Option2",
                [("None2", []), ("Some2", [btype("T")])],
                type_params=["T"],
            ),
            fn("f", [], None, [let("empty", variant_path)]),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        self.assertEqual(
            variant_path.type, typesys.NamedType("main::Option2", (typesys.INT,))
        )

    def test_generic_enum_payload_inferred_in_context(self) -> None:
        mod = module(
            enum(
                "Option2",
                [("None2", []), ("Some2", [btype("T")])],
                type_params=["T"],
            ),
            fn(
                "f",
                [],
                None,
                [
                    let(
                        "some",
                        call(path("Option2", "Some2"), intlit(7)),
                        tn("Option2", [btype("Int")]),
                    ),
                ],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = find_decl(mod, "f").body.items[0].init
        self.assertEqual(call_node.call_kind, "enum_variant")
        self.assertEqual(
            call_node.type, typesys.NamedType("main::Option2", (typesys.INT,))
        )

    def test_generic_enum_variant_without_context_reports_arity(self) -> None:
        mod = module(
            enum(
                "Option2",
                [("None2", [])],
                type_params=["T"],
            ),
            fn(
                "f",
                [],
                None,
                [let("empty", call(path("Option2", "None2")))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3016", contents(bag))

    def test_uninferable_generic_argument_requires_annotation(self) -> None:
        mod = module(
            fn(
                "make",
                [param("seed", btype("Int"))],
                btype("T"),
                [ret(var("seed"))],
                type_params=["T"],
            ),
            fn(
                "use",
                [],
                None,
                [let("value", call(var("make"), intlit(1)))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("E3013", contents(bag))

    def test_generic_call_return_type_inference_from_context(self) -> None:
        mod = module(
            fn(
                "make",
                [param("value", btype("T"))],
                btype("T"),
                [ret(var("value"))],
                type_params=["T"],
            ),
            fn(
                "use",
                [],
                btype("Int"),
                [ret(call(var("make"), intlit(3)))],
            ),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "use"))
        self.assertEqual(call_node.mono_args, [typesys.INT])
        self.assertEqual(call_node.mono_key, "main::make$Int")


# ---------------------------------------------------------------------------
# Checker: imports
# ---------------------------------------------------------------------------


class CheckerImportTests(unittest.TestCase):
    def _dependency(self) -> dict[str, typesys.Interface]:
        interface = typesys.Interface(module="util::str")
        interface.functions["upper"] = make_fn_sig(
            "upper", (typesys.STR,), typesys.STR
        )
        return {"util::str": interface}

    def test_import_path_binds_item(self) -> None:
        mod = module(
            import_path(["util", "str", "upper"]),
            fn(
                "f",
                [],
                btype("Str"),
                [ret(call(var("upper"), strlit("x")))],
            ),
        )
        _, bag = check(mod, self._dependency())
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "f"))
        self.assertEqual(call_node.target_name, "util::str::upper")

    def test_import_names_with_alias(self) -> None:
        mod = module(
            import_names(["util", "str"], [("upper", "shout")]),
            fn(
                "f",
                [],
                btype("Str"),
                [ret(call(var("shout"), strlit("x")))],
            ),
        )
        _, bag = check(mod, self._dependency())
        self.assertEqual(errors(bag), [])
        self.assertEqual(
            returned_value(find_decl(mod, "f")).target_name,
            "util::str::upper",
        )

    def test_import_module_alias_and_path_call(self) -> None:
        mod = module(
            import_path(["util", "str"], alias="text"),
            fn(
                "f",
                [],
                btype("Str"),
                [ret(call(path("text", "upper"), strlit("x")))],
            ),
        )
        _, bag = check(mod, self._dependency())
        self.assertEqual(errors(bag), [])
        self.assertEqual(
            returned_value(find_decl(mod, "f")).target_name,
            "util::str::upper",
        )

    def test_imported_type_resolution(self) -> None:
        dependency = self._dependency()
        dependency["util::str"].structs["Text"] = typesys.StructSig(
            name="util::str::Text"
        )
        mod = module(
            import_names(["util", "str"], [("Text", None)]),
            fn(
                "f",
                [param("value", tn("Text"))],
                None,
                [],
            ),
        )
        _, bag = check(mod, dependency)
        self.assertEqual(errors(bag), [])
        decl = find_decl(mod, "f")
        self.assertEqual(
            decl.param_types, [typesys.NamedType("util::str::Text")]
        )

    def test_qualified_type_through_module_alias(self) -> None:
        dependency = self._dependency()
        dependency["util::str"].structs["Text"] = typesys.StructSig(
            name="util::str::Text"
        )
        mod = module(
            import_path(["util", "str"], alias="text"),
            fn(
                "f",
                [param("value", tn("Text", qualifier=["text"]))],
                None,
                [],
            ),
        )
        _, bag = check(mod, dependency)
        self.assertEqual(errors(bag), [])
        self.assertEqual(
            find_decl(mod, "f").param_types,
            [typesys.NamedType("util::str::Text")],
        )

    def test_missing_imported_name(self) -> None:
        mod = module(import_path(["util", "str", "nope"]))
        _, bag = check(mod, self._dependency())
        self.assertIn("E0503", contents(bag))

    def test_missing_module(self) -> None:
        mod = module(import_path(["nope", "mod", "item"]))
        _, bag = check(mod)
        self.assertIn("E0502", contents(bag))

    def test_duplicate_import_name(self) -> None:
        mod = module(
            import_names(["util", "str"], [("upper", None)]),
            import_names(["util", "str"], [("upper", None)]),
        )
        _, bag = check(mod, self._dependency())
        self.assertIn("E0504", contents(bag))

    def test_private_cross_module_item(self) -> None:
        dependency = typesys.Interface(
            module="util::str", private_names=("secret",)
        )
        mod = module(import_names(["util", "str"], [("secret", None)]))
        _, bag = check(mod, {"util::str": dependency})
        self.assertIn("E0503", contents(bag))
        diagnostic = next(d for d in bag.diagnostics if d.code == "E0503")
        self.assertEqual(diagnostic.args.get("name"), "secret")

    def test_unexported_module_items_recorded_as_private(self) -> None:
        mod = module(
            fn("hidden", [], None, [], exported=False),
            struct("HiddenStruct", [("a", btype("Int"))], exported=False),
            enum("HiddenEnum", [("A", [])], exported=False),
            trait("HiddenTrait", [], exported=False),
        )
        interface, _ = check(mod)
        self.assertEqual(
            set(interface.private_names),
            {"hidden", "HiddenStruct", "HiddenEnum", "HiddenTrait"},
        )

    def test_unused_import_warning(self) -> None:
        mod = module(
            import_names(["util", "str"], [("upper", None)]),
            fn("f", [], None, []),
        )
        _, bag = check(mod, self._dependency())
        self.assertIn("W0002", warning_codes(bag))
        diagnostic = next(
            d for d in bag.warnings if d.code == "W0002"
        )
        self.assertEqual(diagnostic.args.get("name"), "upper")

    def test_used_import_does_not_warn(self) -> None:
        mod = module(
            import_names(["util", "str"], [("upper", None)]),
            fn(
                "f",
                [],
                btype("Str"),
                [ret(call(var("upper"), strlit("x")))],
            ),
        )
        _, bag = check(mod, self._dependency())
        self.assertNotIn("W0002", warning_codes(bag))


# ---------------------------------------------------------------------------
# Checker: control flow details
# ---------------------------------------------------------------------------


class CheckerControlFlowTests(unittest.TestCase):
    def test_while_condition_and_body(self) -> None:
        mod = module(
            fn(
                "f",
                [param("c", btype("Bool"))],
                None,
                [while_(var("c"), [let("x", intlit(1))])],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

    def test_loop_and_nested_break(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                btype("Int"),
                [
                    let("total", intlit(0), mutable=True),
                    loop_(
                        [
                            if_(boollit(True), [brk()]),
                        ]
                    ),
                    ret(var("total")),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

    def test_range_only_in_for(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("r", range_expr(intlit(0), intlit(3)))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3003", contents(bag))

    def test_non_iterable_for(self) -> None:
        mod = module(
            fn(
                "f",
                [param("value", btype("Int"))],
                None,
                [for_("item", var("value"))],
            )
        )
        _, bag = check(mod)
        self.assertIn("E3003", contents(bag))

    def test_builtin_push_requires_mutable(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [
                    let("items", arraylit(intlit(1))),
                    call(var("push"), var("items"), intlit(2)),
                ],
            )
        )
        _, bag = check(mod)
        self.assertIn("E2005", contents(bag))

    def test_builtin_push_on_mutable_array(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [
                    let("items", arraylit(intlit(1)), mutable=True),
                    call(var("push"), var("items"), intlit(2)),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(error_codes(bag), [])

    def test_builtin_int_rejects_string(self) -> None:
        mod = module(
            fn("f", [], btype("Int"), [ret(call(var("int"), strlit("1")))])
        )
        _, bag = check(mod)
        self.assertIn("E3006", contents(bag))

    def test_builtin_len_rejects_int(self) -> None:
        mod = module(
            fn("f", [], btype("Int"), [ret(call(var("len"), intlit(1)))])
        )
        _, bag = check(mod)
        self.assertIn("E3006", contents(bag))

    def test_builtin_annotations(self) -> None:
        mod = module(
            fn("f", [], None, [call(var("print"), strlit("x"))]),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        call_node = find_decl(mod, "f").body.items[0]
        self.assertEqual(call_node.call_kind, "builtin")
        self.assertEqual(call_node.target_name, "print")
        self.assertEqual(call_node.type, typesys.VOID)
        self.assertEqual(call_node.callee.binding_kind, "builtin")


# ---------------------------------------------------------------------------
# Checker: contextual `nil` typing
# ---------------------------------------------------------------------------


class CheckerContextualNilTests(unittest.TestCase):
    def test_nil_joins_to_optional_in_if_expression(self) -> None:
        mod = module(
            fn(
                "maybe",
                [param("n", btype("Int"))],
                topt(btype("Int")),
                [
                    if_(
                        binop(">", var("n"), intlit(0)),
                        [var("n")],
                        [nil()],
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = find_decl(mod, "maybe").body.items[0]
        self.assertEqual(value.type, typesys.OptionalType(typesys.INT))

    def test_nil_joins_to_optional_in_match_expression(self) -> None:
        mod = module(
            fn(
                "maybe",
                [param("flag", btype("Bool"))],
                topt(btype("Int")),
                [
                    match(
                        var("flag"),
                        [
                            arm(litpat(boollit(True)), intlit(1)),
                            arm(litpat(boollit(False)), nil()),
                        ],
                    )
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])
        value = find_decl(mod, "maybe").body.items[0]
        self.assertEqual(value.type, typesys.OptionalType(typesys.INT))

    def test_nil_in_annotated_let(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [
                    let("value", nil(), topt(btype("Int"))),
                ],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_nil_inside_optional_call_argument(self) -> None:
        mod = module(
            fn(
                "take",
                [param("value", topt(btype("Int")))],
                None,
                [],
            ),
            fn("f", [], None, [call(var("take"), nil())]),
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_nil_return_optional(self) -> None:
        mod = module(fn("f", [], topt(btype("Str")), [ret(nil())]))
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])

    def test_nil_in_both_branches(self) -> None:
        mod = module(
            fn(
                "f",
                [param("flag", btype("Bool"))],
                topt(btype("Int")),
                [if_(var("flag"), [nil()], [nil()])],
            )
        )
        _, bag = check(mod)
        self.assertEqual(errors(bag), [])


# ---------------------------------------------------------------------------
# Checker: diagnostic argument contract (must match messages/en.yml)
# ---------------------------------------------------------------------------


class CheckerDiagnosticArgsTests(unittest.TestCase):
    def _diagnostic(self, bag: DiagnosticBag, code: str):
        for diagnostic in bag.diagnostics:
            if diagnostic.code == code:
                return diagnostic
        raise AssertionError(f"diagnostic {code} not produced")

    def test_type_mismatch_args(self) -> None:
        mod = module(fn("f", [], btype("Int"), [ret(strlit("a"))]))
        _, bag = check(mod)
        diagnostic = self._diagnostic(bag, "E3015")
        self.assertIn("expected", diagnostic.args)
        self.assertIn("found", diagnostic.args)

    def test_condition_arg(self) -> None:
        mod = module(fn("f", [], None, [while_(intlit(1), [])]))
        _, bag = check(mod)
        diagnostic = self._diagnostic(bag, "E3004")
        self.assertIn("found", diagnostic.args)

    def test_index_args(self) -> None:
        mod = module(
            fn(
                "f",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(index(var("x"), intlit(0)))],
            )
        )
        _, bag = check(mod)
        self.assertIn("found", self._diagnostic(bag, "E3008").args)

    def test_unwrap_arg(self) -> None:
        mod = module(
            fn(
                "g",
                [param("x", btype("Int"))],
                btype("Int"),
                [ret(unwrap(var("x")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("found", self._diagnostic(bag, "E3018").args)

    def test_generic_arity_arg(self) -> None:
        mod = module(
            fn("helper", [], btype("Int"), [ret(intlit(1))]),
            fn(
                "use",
                [],
                btype("Int"),
                [ret(call(var("helper"), type_args=[btype("Int")]))],
            ),
        )
        _, bag = check(mod)
        self.assertIn("n", self._diagnostic(bag, "E3016").args)

    def test_call_arity_arg(self) -> None:
        mod = module(
            fn(
                "add",
                [param("a", btype("Int")), param("b", btype("Int"))],
                btype("Int"),
                [ret(binop("+", var("a"), var("b")))],
            ),
            fn("f", [], None, [call(var("add"), intlit(1))]),
        )
        _, bag = check(mod)
        self.assertIn("n", self._diagnostic(bag, "E3005").args)

    def test_trait_impl_args(self) -> None:
        mod = module(
            trait("Shape", [sigfn("area", [param("self")], btype("Int"))]),
            struct("Square", [("side", btype("Int"))]),
            impl(tn("Square"), [], trait_=tn("Shape")),
        )
        _, bag = check(mod)
        self.assertIn("name", self._diagnostic(bag, "E3019").args)

    def test_foreign_impl_arg(self) -> None:
        dependency = typesys.Interface(module="dep")
        dependency.structs["Ext"] = typesys.StructSig(name="dep::Ext")
        mod = module(
            import_names(["dep"], [("Ext", None)]),
            impl(tn("Ext"), []),
        )
        _, bag = check(mod, {"dep": dependency})
        self.assertIn("name", self._diagnostic(bag, "E3025").args)

    def test_missing_return_arg(self) -> None:
        mod = module(fn("f", [], btype("Int"), [ret()]))
        _, bag = check(mod)
        self.assertIn("expected", self._diagnostic(bag, "E3026").args)

    def test_operator_arg(self) -> None:
        mod = module(
            fn(
                "f",
                [],
                None,
                [let("x", binop("%", strlit("a"), strlit("b")))],
            )
        )
        _, bag = check(mod)
        self.assertIn("op", self._diagnostic(bag, "E3003").args)

    def test_import_alias_target_uses_original_name(self) -> None:
        interface = typesys.Interface(module="util::str")
        interface.functions["upper"] = make_fn_sig(
            "upper", (typesys.STR,), typesys.STR
        )
        mod = module(
            import_names(["util", "str"], [("upper", "shout")]),
            fn(
                "f",
                [],
                btype("Str"),
                [ret(call(var("shout"), strlit("x")))],
            ),
        )
        _, bag = check(mod, {"util::str": interface})
        self.assertEqual(errors(bag), [])
        call_node = returned_value(find_decl(mod, "f"))
        self.assertEqual(call_node.target_name, "util::str::upper")
        self.assertEqual(call_node.mono_key, "util::str::upper")


if __name__ == "__main__":
    unittest.main()

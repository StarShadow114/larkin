"""Concrete syntax tree for Larkin.

Everything is an expression except declarations, and every node carries a
precise :class:`~larkin.span.Span`.  Nodes are regular (non-slotted) dataclasses
so later phases may attach semantic annotations (``expr.type``,
``call.target_name`` …) without changing the tree shape.  The exact annotation
contract shared by the type checker and the bytecode compiler is documented in
``docs/ARCHITECTURE.md``.

Constructor order: value fields first, ``span`` last.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .span import Span

__all__ = [
    "Node", "Decl", "Expr", "Stmt", "Pattern", "TypeExpr",
    "Program", "Module", "FnDecl", "Param", "TypeBound", "StructDecl", "FieldDecl",
    "EnumDecl", "VariantDecl", "TraitDecl", "ImplDecl", "ImportDecl",
    "ImportName", "Attr", "Directive",
    "Block", "LetStmt", "DestructureStmt", "Assign", "WhileExpr", "ContractAssert",
    "DoWhileExpr", "ForExpr", "LoopExpr", "GuardStmt", "DeferStmt",
    "BreakExpr", "ContinueExpr", "ReturnExpr", "IfExpr", "MatchExpr",
    "MatchArm", "IntLit", "FloatLit", "BoolLit", "CharLit", "StrLit",
    "NilLit", "Var", "Path", "ArrayLit", "TupleLit", "StructLit",
    "FieldInit", "Call", "FieldAccess", "Index", "Slice", "Unary",
    "Binary", "Cast", "TypeTest", "Unwrap", "RangeExpr",
    "TogetherExpr", "ShareExpr",
    "WildcardPat", "BindingPat", "LitPat", "RangePat", "EnumPat",
    "TuplePat", "NilPat", "StructPat", "StructPatField",
    "TypeName", "TypeArray", "TypeTuple", "TypeFn", "TypeOptional",
]


class Node:
    """Base marker class for every syntax-tree node."""

    span: Span

    def children(self) -> list["Node"]:
        """Direct child nodes (used by generic traversals in tests)."""
        result: list[Node] = []
        for value in vars(self).values():
            if isinstance(value, Node):
                result.append(value)
            elif isinstance(value, list):
                result.extend(item for item in value if isinstance(item, Node))
        result.sort(key=lambda node: node.span.start_offset)
        return result


class Decl(Node):
    """Base class for top-level declarations."""


class Expr(Node):
    """Base class for expressions (including control flow, which has a value)."""


class Stmt(Node):
    """Base class for statements that produce no value (``let``)."""


class Pattern(Node):
    """Base class for match patterns."""


class TypeExpr(Node):
    """Base class for syntactic types."""


# ---------------------------------------------------------------------------
# Program / modules
# ---------------------------------------------------------------------------


@dataclass
class Module(Node):
    """One source file."""

    module_path: str
    decls: list[Decl]
    doc: str | None
    span: Span


@dataclass
class Program(Node):
    """All modules of a compilation, with the entry module first."""

    modules: list[Module]
    entry: str
    span: Span

    def module_map(self) -> dict[str, Module]:
        return {module.module_path: module for module in self.modules}


# ---------------------------------------------------------------------------
# Declarations
# ---------------------------------------------------------------------------


@dataclass
class Attr(Node):
    """``@name`` / ``@name(args)`` attribute."""

    name: str
    args: list[Expr]
    named: dict[str, Expr]
    span: Span


@dataclass
class Directive(Node):
    """``#name(key: value, ...)`` compiler directive."""

    name: str
    args: dict[str, Expr]
    span: Span


@dataclass
class Param(Node):
    """Function parameter. ``name == "self"`` marks a method receiver.

    ``default`` is the v0.2.5-PreRelease1 optional-parameter value;  a
    parameter without a default must come before every one with a default.
    """

    name: str
    type: TypeExpr | None
    span: Span
    default: Expr | None = None


@dataclass
class TypeBound(Node):
    """``T: Show + Eq`` in a type-parameter list or a ``where`` clause."""

    param: str
    traits: list[TypeExpr]
    span: Span


@dataclass
class FnDecl(Decl):
    """``fn name[T](params) -> Ret { body }``; also trait method signatures
    (``body is None``)."""

    name: str
    type_params: list[str]
    params: list[Param]
    ret: TypeExpr | None
    body: Block | None
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span
    #: v0.2.5-PreRelease1 trait bounds from ``[T: Show]`` and ``where``.
    bounds: list[TypeBound] = field(default_factory=list)
    #: v0.2.5-PreRelease2 declarative contracts.  ``pre`` conditions are
    #: checked on entry, ``post`` on every exit (``result`` is an implicit
    #: binding to the return value).
    pre: list[Expr] = field(default_factory=list)
    post: list[Expr] = field(default_factory=list)


@dataclass
class GlobalDecl(Decl):
    """A module-level ``let``/``mut`` binding (optionally ``lazy``).

    Globals are initialized once, before the entry function runs.  A ``lazy``
    global is initialized on first read instead, exactly once.
    """

    name: str
    mutable: bool
    type: TypeExpr | None
    init: Expr | None
    attrs: list[Attr]
    doc: str | None
    exported: bool
    lazy: bool
    span: Span
    #: ``"const"`` / ``"static"`` for v0.2.5-PreRelease1 storage kinds.
    storage: str | None = None


@dataclass
class FieldDecl(Node):
    name: str
    type: TypeExpr
    span: Span


@dataclass
class StructDecl(Decl):
    name: str
    type_params: list[str]
    fields: list[FieldDecl]
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span


@dataclass
class VariantDecl(Node):
    name: str
    payload: list[TypeExpr]
    span: Span


@dataclass
class EnumDecl(Decl):
    name: str
    type_params: list[str]
    variants: list[VariantDecl]
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span


@dataclass
class TraitDecl(Decl):
    name: str
    type_params: list[str]
    methods: list[FnDecl]
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span


@dataclass
class ImplDecl(Decl):
    """``impl Type { ... }`` or ``impl Trait for Type { ... }``."""

    trait: TypeExpr | None
    type: TypeExpr
    methods: list[FnDecl]
    attrs: list[Attr]
    doc: str | None
    span: Span


@dataclass
class ClassField(Node):
    """A field inside a class body: ``let name: T`` or ``mut name: T``."""

    name: str
    type: TypeExpr
    mutable: bool
    default: Expr | None
    span: Span


@dataclass
class ClassDecl(Decl):
    """``class Name[(Base)] { fields... methods... }``.

    Classes use reference semantics; a single base class is allowed.  Methods
    are ordinary :class:`FnDecl` values whose first parameter is ``self``.

    A ``team Name { fn ... }`` namespace is represented by the same node with
    ``is_team=True``: it has no base and no fields, and its functions are
    static members callable as ``Name::fn(...)``.
    """

    name: str
    base: TypeExpr | None
    traits: list[TypeExpr]
    fields: list[ClassField]
    methods: list[FnDecl]
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span
    is_team: bool = False


@dataclass
class TypeAliasDecl(Decl):
    """``type Name[T] = Target`` (alias) or ``newtype Name = Target``."""

    name: str
    type_params: list[str]
    target: TypeExpr
    newtype: bool
    attrs: list[Attr]
    doc: str | None
    exported: bool
    span: Span


@dataclass
class ImportName(Node):
    name: str
    alias: str | None
    span: Span


@dataclass
class ImportDecl(Decl):
    """Import declaration.

    ``kind == "path"``: ``import a::b::item [as alias]`` — the last segment is
    either a module file or an item inside the parent module.
    ``kind == "names"``: ``import { x, y as z } from a::b``.
    """

    kind: str
    path: list[str]
    names: list[ImportName] | None
    alias: str | None
    span: Span


# ---------------------------------------------------------------------------
# Statements and control flow
# ---------------------------------------------------------------------------


@dataclass
class Block(Expr):
    """A brace-delimited block.  Its value is the value of the last item when
    that item is an expression, otherwise ``Void``."""

    items: list[Node]
    span: Span


@dataclass
class LetStmt(Stmt):
    name: str
    type: TypeExpr | None
    init: Expr | None
    mutable: bool
    span: Span


@dataclass
class DestructureStmt(Stmt):
    """``let (a, b) = pair`` / ``let Point { x, y } = p`` destructuring.

    ``pattern`` is a tuple or struct pattern (``TuplePat``,
    ``StructPat``, ``BindingPat`` or ``WildcardPat``); at code-generation
    time the initializer is evaluated once and each binding receives the
    corresponding element/field.
    """

    pattern: Pattern
    type: TypeExpr | None
    init: Expr | None
    mutable: bool
    span: Span


@dataclass
class Assign(Expr):
    """``target = value`` and compound assignments (``op`` is ``=`` or ``+=``…)."""

    target: Expr
    op: str
    value: Expr
    span: Span


@dataclass
class WhileExpr(Expr):
    cond: Expr
    body: Block
    span: Span


@dataclass
class ForExpr(Expr):
    """``for name in iterable { body }`` (or a destructuring pattern)."""

    name: str
    iterable: Expr
    body: Block
    span: Span
    pattern: Pattern | None = None
    #: v0.2.5-PreRelease2: ``for mut name in ...`` binds a mutable loop var.
    mutable: bool = False


@dataclass
class DoWhileExpr(Expr):
    """``do { body } while cond`` / ``do { body } until cond``.

    The body runs once before the condition is tested.  ``until`` negates the
    condition: the loop repeats while it is false.
    """

    body: Block
    cond: Expr
    until: bool
    span: Span


@dataclass
class ContractAssert(Expr):
    """``contract_assert cond`` (v0.2.5-PreRelease2).

    Desugared into the bytecode ``ASSERT`` primitive.  ``label`` identifies
    the assertion in runtime diagnostics (``contract_assert`` or
    ``pre:<fn>`` / ``post:<fn>`` for declarative contracts).
    """

    cond: Expr
    label: str
    span: Span


@dataclass
class GuardStmt(Stmt):
    """``guard cond else { ... }``: exit the scope when ``cond`` is false."""

    cond: Expr
    else_: Block
    span: Span


@dataclass
class DeferStmt(Stmt):
    """``defer { ... }`` / ``defer expr``: run at block exit (LIFO)."""

    body: Block
    span: Span


@dataclass
class LoopExpr(Expr):
    body: Block
    span: Span


@dataclass
class BreakExpr(Expr):
    span: Span


@dataclass
class ContinueExpr(Expr):
    span: Span


@dataclass
class ReturnExpr(Expr):
    value: Expr | None
    span: Span


@dataclass
class ErrorKindLit(Expr):
    """The ``E``/``W``/``R`` kind marker accepted by ``CustomError``."""

    kind: str
    span: Span


@dataclass
class RaiseExpr(Expr):
    """``raise error_value``."""

    error: Expr
    span: Span


@dataclass
class ErrorPattern(Node):
    """An ``except`` pattern.

    ``kind`` is ``E``/``W``/``R`` or ``None`` for a catch-all; ``code`` is a
    literal expression or ``None`` for a wildcard.  ``name`` binds the caught
    error value when present.
    """

    kind: str | None
    code: Expr | None
    name: str | None
    span: Span


@dataclass
class ExceptHandler(Node):
    pattern: ErrorPattern
    body: Block
    span: Span


@dataclass
class TryExpr(Expr):
    """``try { } except ... { } finally { }``.

    Its value is the value of the body block (or of the taken handler block).
    """

    body: Block
    handlers: list[ExceptHandler]
    finally_body: Block | None
    span: Span


@dataclass
class WithBinding(Node):
    manager: Expr
    name: str | None
    span: Span


@dataclass
class WithExpr(Expr):
    managers: list[WithBinding]
    body: Block
    span: Span


@dataclass
class Belief(Node):
    """One ``lhs = rhs`` belief inside a ``believe`` block."""

    lhs: Expr
    rhs: Expr
    span: Span


@dataclass
class BelieveExpr(Expr):
    """``believe { expr = expr ... }``.

    The block makes the compiler treat the left-hand expression as equal to the
    right-hand expression for the rest of the enclosing function.  It produces
    no runtime value.
    """

    beliefs: list[Belief]
    span: Span


@dataclass
class IfExpr(Expr):
    cond: Expr
    then: Block
    else_: Block | IfExpr | None
    span: Span


@dataclass
class MatchArm(Node):
    pattern: Pattern
    guard: Expr | None
    body: Expr
    span: Span


@dataclass
class MatchExpr(Expr):
    subject: Expr
    arms: list[MatchArm]
    span: Span


# ---------------------------------------------------------------------------
# Literals and primary expressions
# ---------------------------------------------------------------------------


@dataclass
class IntLit(Expr):
    value: int
    span: Span


@dataclass
class LongLit(Expr):
    value: int
    span: Span


@dataclass
class FloatLit(Expr):
    value: float
    span: Span


@dataclass
class BoolLit(Expr):
    value: bool
    span: Span


@dataclass
class CharLit(Expr):
    value: int
    span: Span


@dataclass
class StrLit(Expr):
    value: str
    span: Span


@dataclass
class NilLit(Expr):
    span: Span


@dataclass
class Var(Expr):
    name: str
    span: Span


@dataclass
class SuperExpr(Expr):
    """The ``super`` receiver used for ``super.method(...)`` calls."""

    span: Span


@dataclass
class Path(Expr):
    """A ``::``-qualified path used in expression position (e.g. ``m::f``)."""

    segments: list[str]
    span: Span


@dataclass
class ArrayLit(Expr):
    items: list[Expr]
    span: Span


@dataclass
class TupleLit(Expr):
    items: list[Expr]
    span: Span


@dataclass
class FieldInit(Node):
    name: str
    value: Expr
    span: Span


@dataclass
class StructLit(Expr):
    """``Name[Args]{ field: value, ... }``.

    The syntactic type is kept in ``type_expr`` so that the semantic
    annotation ``.type`` (present on every expression after checking) does not
    collide with it.
    """

    type_expr: TypeExpr
    fields: list[FieldInit]
    span: Span


@dataclass
class LambdaExpr(Expr):
    """An anonymous ``fn(params) -> Ret { body }`` expression.

    The checker annotates ``name`` (synthetic lifted function), ``captured``
    (ordered outer locals captured by value), ``param_types`` and ``ret_type``.
    """

    params: list[Param]
    ret: TypeExpr | None
    body: Block
    span: Span


@dataclass
class MoveExpr(Expr):
    """``move expr``: an explicit ownership transfer (static rule only)."""

    operand: Expr
    span: Span


@dataclass
class AsyncExpr(Expr):
    """``async expr``: admit ``expr`` (a call) as a task, yielding a handle."""

    operand: Expr
    span: Span


@dataclass
class AwaitExpr(Expr):
    """``await expr``: wait for a task handle and yield its result (``Any``)."""

    operand: Expr
    span: Span


@dataclass
class Call(Expr):
    callee: Expr
    args: list[Expr]
    type_args: list[TypeExpr] | None
    span: Span


@dataclass
class FieldAccess(Expr):
    obj: Expr
    name: str
    span: Span


@dataclass
class Index(Expr):
    obj: Expr
    index: Expr
    span: Span


@dataclass
class Slice(Expr):
    """``obj[start..end]``; ``start``/``end`` may be ``None`` (open side)."""

    obj: Expr
    start: Expr | None
    end: Expr | None
    span: Span


@dataclass
class Unary(Expr):
    op: str
    operand: Expr
    span: Span


@dataclass
class Binary(Expr):
    op: str
    left: Expr
    right: Expr
    span: Span


@dataclass
class Cast(Expr):
    value: Expr
    target: TypeExpr
    span: Span
    safe: bool = False


@dataclass
class TypeTest(Expr):
    """``value is Type`` / ``value is not Type`` / ``value not is Type``."""

    value: Expr
    target: TypeExpr
    negated: bool
    span: Span


@dataclass
class Unwrap(Expr):
    """Postfix ``!`` optional unwrap."""

    operand: Expr
    span: Span


@dataclass
class RangeExpr(Expr):
    """``start..end`` range (half-open; used by ``for`` loops)."""

    start: Expr
    end: Expr
    span: Span


@dataclass
class ShareExpr(Expr):
    """``share value`` — one value contributed to a ``together`` block.

    Only meaningful as a direct item of :class:`TogetherExpr`; in ordinary
    expression position the checker reports E2023.
    """

    value: Expr
    span: Span


@dataclass
class TogetherExpr(Expr):
    """``together { share a; share b; ... }`` — evaluate left to right and
    produce the values as a tuple."""

    shares: list[Expr]
    span: Span


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------


@dataclass
class WildcardPat(Pattern):
    span: Span


@dataclass
class BindingPat(Pattern):
    name: str
    span: Span


@dataclass
class LitPat(Pattern):
    """A literal pattern; ``lit`` is the corresponding literal expression."""

    lit: Expr
    span: Span


@dataclass
class RangePat(Pattern):
    """Inclusive range pattern ``lo..hi`` (see docs/brackets.md for the
    deliberate difference from half-open slice ranges)."""

    lo: int
    hi: int
    span: Span


@dataclass
class EnumPat(Pattern):
    """``Variant``, ``Variant(p, ...)`` or ``Enum::Variant(p, ...)``."""

    name: str
    qualifier: str | None
    payload: list[Pattern]
    span: Span


@dataclass
class TuplePat(Pattern):
    items: list[Pattern]
    span: Span


@dataclass
class NilPat(Pattern):
    span: Span


@dataclass
class StructPatField(Node):
    """One ``field`` or ``field: pattern`` entry of a struct destructuring."""

    name: str
    pattern: Pattern
    span: Span


@dataclass
class StructPat(Pattern):
    """``Point { x, y }`` / ``mod::Point { x, y }`` destructuring.

    ``type_name`` is the spelling written in the pattern; the checker resolves
    the subject type's field layout and annotates each field's index.
    """

    type_name: str
    fields: list[StructPatField]
    span: Span


# ---------------------------------------------------------------------------
# Type expressions
# ---------------------------------------------------------------------------


@dataclass
class TypeName(TypeExpr):
    """Named type with optional generic arguments and module qualifier."""

    name: str
    args: list[TypeExpr]
    qualifier: list[str]
    span: Span


@dataclass
class TypeArray(TypeExpr):
    elem: TypeExpr
    span: Span


@dataclass
class TypeTuple(TypeExpr):
    items: list[TypeExpr]
    span: Span


@dataclass
class TypeFn(TypeExpr):
    params: list[TypeExpr]
    ret: TypeExpr | None
    span: Span


@dataclass
class TypePtr(TypeExpr):
    """A safe managed pointer type ``&T``."""

    inner: TypeExpr
    span: Span


@dataclass
class TypeOptional(TypeExpr):
    inner: TypeExpr
    span: Span

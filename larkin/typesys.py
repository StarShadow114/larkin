"""Type model, public signatures and serialisation for the Larkin compiler.

The model is exactly the one fixed by ``docs/ARCHITECTURE.md`` section 4: a
small closed hierarchy of frozen, hashable dataclasses.  Every type supports a
human readable rendering (:func:`type_to_str`), a compact mangling used in
monomorphised function names (:func:`mangle_type`) and a JSON representation
used by the incremental cache (:func:`type_to_json`,
:func:`type_from_json`).

Module interfaces (:class:`Interface`) describe only the *public* surface of a
module; they are serialised into cache objects and hashed for dependency
invalidation.  :func:`interface_hash` returns the canonical SHA-256 digest.

This module has no dependency on the parser, the checker or the diagnostics
subsystem, so it can be imported from anywhere.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

__all__ = [
    "Type",
    "PrimType",
    "ArrayType",
    "TupleType",
    "FnType",
    "NamedType",
    "OptionalType",
    "TypeVar",
    "RangeType",
    "PtrType",
    "SubType",
    "base_type",
    "is_primitive",
    "ErrorType",
    "NilType",
    "NIL",
    "INT",
    "FLOAT",
    "BOOL",
    "CHAR",
    "STR",
    "LONG",
    "VOID",
    "ANY",
    "ERROR",
    "type_to_str",
    "mangle_type",
    "type_to_json",
    "type_from_json",
    "is_numeric",
    "is_assignable",
    "is_concrete",
    "contains_type_var",
    "substitute",
    "unify",
    "FnSig",
    "VariantSig",
    "StructSig",
    "ClassSig",
    "EnumSig",
    "TraitSig",
    "ImplSig",
    "Interface",
    "fn_sig",
    "interface_hash",
]


# ---------------------------------------------------------------------------
# The type hierarchy
# ---------------------------------------------------------------------------


class Type:
    """Base class of every Larkin type.

    Instances are immutable value objects: two structurally equal types compare
    equal and hash equal.  The class itself carries no data.
    """

    __slots__ = ()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return type_to_str(self)


@dataclass(frozen=True, slots=True)
class PrimType(Type):
    """A builtin primitive type; ``name`` is one of ``Int Float Bool Char Str
    Void Any`` (the internal ``Range`` spelling is accepted for robustness)."""

    name: str


@dataclass(frozen=True, slots=True)
class ArrayType(Type):
    """A homogeneous array ``[elem]``."""

    elem: Type


@dataclass(frozen=True, slots=True)
class TupleType(Type):
    """A fixed-size tuple ``(items...)``."""

    items: tuple[Type, ...]


@dataclass(frozen=True, slots=True)
class FnType(Type):
    """A first-class function value ``fn(params...) -> ret``."""

    params: tuple[Type, ...]
    ret: Type


@dataclass(frozen=True, slots=True)
class NamedType(Type):
    """A user-declared (possibly generic) type ``name[args...]``.

    ``name`` is a fully qualified module path such as ``"util::Pair"``.
    """

    name: str
    args: tuple[Type, ...] = ()


@dataclass(frozen=True, slots=True)
class SubType(Type):
    """A type subcategory such as ``Int::Signed`` or ``Foo::Bar``.

    Subcategories carry no runtime representation: a value of a subcategory is
    stored and manipulated exactly like a value of its base type.  They mainly
    affect assignability, casts, diagnostics and generic monomorphisation.
    """

    base: Type
    path: tuple[str, ...]


def base_type(t: Type) -> Type:
    """Strip nested subcategories and return the underlying base type."""
    while isinstance(t, SubType):
        t = t.base
    return t


def is_primitive(t: Type, name: str) -> bool:
    """True when ``t`` is the builtin ``name`` or a subcategory of it."""
    base = base_type(t)
    return isinstance(base, PrimType) and base.name == name


@dataclass(frozen=True, slots=True)
class PtrType(Type):
    """A safe managed pointer ``&T``.

    Pointers reference heap cells; they are never integers and cannot be
    fabricated from or converted to ``Int``.
    """

    inner: Type


@dataclass(frozen=True, slots=True)
class OptionalType(Type):
    """An optional value ``inner?`` (``nil`` is representable)."""

    inner: Type


@dataclass(frozen=True, slots=True)
class TypeVar(Type):
    """A generic type parameter inside a generic declaration's body."""

    name: str


@dataclass(frozen=True, slots=True)
class RangeType(Type):
    """The internal type of ``start..end``; only valid as a ``for`` iterable."""


@dataclass(frozen=True, slots=True)
class ErrorType(Type):
    """Poison type produced after a diagnostic; suppresses cascading errors."""


@dataclass(frozen=True, slots=True)
class NilType(Type):
    """Internal type of the ``nil`` literal.

    ``nil`` is *contextually* typed: it is assignable to every ``T?`` and to
    ``Any``, but not to a concrete non-optional type.  The checker keeps this
    distinct type so it can widen branch joins such as
    ``if c { 1 } else { nil }`` to ``Int?``.
    """


NIL: NilType = NilType()


INT: PrimType = PrimType("Int")
FLOAT: PrimType = PrimType("Float")
BOOL: PrimType = PrimType("Bool")
CHAR: PrimType = PrimType("Char")
STR: PrimType = PrimType("Str")
VOID: PrimType = PrimType("Void")
ANY: PrimType = PrimType("Any")

_RANGE_PRIM = PrimType("Range")
LONG = PrimType("Long")
ERROR = PrimType("Error")


# ---------------------------------------------------------------------------
# Rendering and mangling
# ---------------------------------------------------------------------------


def type_to_str(t: Type) -> str:
    """Render ``t`` in source-like Larkin syntax (used in diagnostics)."""
    if isinstance(t, PrimType):
        return t.name
    if isinstance(t, SubType):
        return type_to_str(t.base) + "::" + "::".join(t.path)
    if isinstance(t, ArrayType):
        return "[" + type_to_str(t.elem) + "]"
    if isinstance(t, TupleType):
        return "(" + ", ".join(type_to_str(item) for item in t.items) + ")"
    if isinstance(t, FnType):
        params = ", ".join(type_to_str(param) for param in t.params)
        return f"fn({params}) -> {type_to_str(t.ret)}"
    if isinstance(t, NamedType):
        if t.args:
            args = ", ".join(type_to_str(arg) for arg in t.args)
            return f"{t.name}[{args}]"
        return t.name
    if isinstance(t, PtrType):
        return "&" + type_to_str(t.inner)
    if isinstance(t, OptionalType):
        return type_to_str(t.inner) + "?"
    if isinstance(t, TypeVar):
        return t.name
    if isinstance(t, RangeType):
        return "Range"
    if isinstance(t, NilType):
        return "nil"
    if isinstance(t, ErrorType):
        return "<error>"
    return "<unknown>"


def _sanitize_mangle(text: str) -> str:
    """Make a qualified name safe inside a monomorphised symbol.

    ``::`` becomes ``_`` and ``$`` never appears in a mangled type because
    ``$`` is the separator used by ``Call.mono_key``.
    """
    return text.replace("$", "_").replace("::", "_")


def mangle_type(t: Type) -> str:
    """Compact deterministic spelling of ``t`` used in specialized names.

    Examples: ``Int`` -> ``Int``, ``[Int]`` -> ``ArrInt``,
    ``Pair[Int, Str]`` -> ``Pair_Int_Str``, ``T`` -> ``T``.
    """
    if isinstance(t, PrimType):
        return _sanitize_mangle(t.name)
    if isinstance(t, ArrayType):
        return "Arr" + mangle_type(t.elem)
    if isinstance(t, TupleType):
        return "Tup_" + "_".join(mangle_type(item) for item in t.items)
    if isinstance(t, FnType):
        parts = [mangle_type(param) for param in t.params]
        parts.append("Ret" + mangle_type(t.ret))
        return "Fn_" + "_".join(parts)
    if isinstance(t, NamedType):
        base = _sanitize_mangle(t.name)
        if not t.args:
            return base
        return base + "_" + "_".join(mangle_type(arg) for arg in t.args)
    if isinstance(t, PtrType):
        return "Ptr" + mangle_type(t.inner)
    if isinstance(t, OptionalType):
        return "Opt" + mangle_type(t.inner)
    if isinstance(t, TypeVar):
        return _sanitize_mangle(t.name)
    if isinstance(t, RangeType):
        return "Range"
    if isinstance(t, NilType):
        return "Nil"
    if isinstance(t, ErrorType):
        return "Err"
    return "Unknown"


# ---------------------------------------------------------------------------
# JSON encoding
# ---------------------------------------------------------------------------


def type_to_json(t: Type) -> dict[str, Any]:
    """Encode ``t`` as a JSON-compatible dictionary."""
    if isinstance(t, PrimType):
        return {"kind": "prim", "name": t.name}
    if isinstance(t, ArrayType):
        return {"kind": "array", "elem": type_to_json(t.elem)}
    if isinstance(t, TupleType):
        return {"kind": "tuple", "items": [type_to_json(item) for item in t.items]}
    if isinstance(t, FnType):
        return {
            "kind": "fn",
            "params": [type_to_json(param) for param in t.params],
            "ret": type_to_json(t.ret),
        }
    if isinstance(t, NamedType):
        return {
            "kind": "named",
            "name": t.name,
            "args": [type_to_json(arg) for arg in t.args],
        }
    if isinstance(t, PtrType):
        return {"kind": "ptr", "inner": type_to_json(t.inner)}
    if isinstance(t, OptionalType):
        return {"kind": "optional", "inner": type_to_json(t.inner)}
    if isinstance(t, TypeVar):
        return {"kind": "var", "name": t.name}
    if isinstance(t, RangeType):
        return {"kind": "range"}
    if isinstance(t, NilType):
        return {"kind": "nil"}
    if isinstance(t, ErrorType):
        return {"kind": "error"}
    return {"kind": "error"}


def type_from_json(obj: Any) -> Type:
    """Decode a type previously produced by :func:`type_to_json`.

    Malformed input degrades to :class:`ErrorType` instead of raising: the
    incremental cache treats this as a miss and recompiles.
    """
    if not isinstance(obj, dict):
        return ErrorType()
    kind = obj.get("kind")
    if kind == "prim":
        name = obj.get("name")
        if not isinstance(name, str):
            return ErrorType()
        primitives = {
            "Int": INT,
            "Float": FLOAT,
            "Bool": BOOL,
            "Char": CHAR,
            "Str": STR,
            "Long": LONG,
            "Void": VOID,
            "Any": ANY,
            "Error": ERROR,
        }
        if name in primitives:
            return primitives[name]
        if name == "Range":
            return RangeType()
        return PrimType(name)
    if kind == "array":
        return ArrayType(type_from_json(obj.get("elem")))
    if kind == "tuple":
        items = obj.get("items")
        if not isinstance(items, list):
            return ErrorType()
        return TupleType(tuple(type_from_json(item) for item in items))
    if kind == "fn":
        params = obj.get("params")
        if not isinstance(params, list):
            return ErrorType()
        return FnType(
            tuple(type_from_json(param) for param in params),
            type_from_json(obj.get("ret")),
        )
    if kind == "named":
        name = obj.get("name")
        if not isinstance(name, str):
            return ErrorType()
        args = obj.get("args")
        if not isinstance(args, list):
            args = []
        return NamedType(name, tuple(type_from_json(arg) for arg in args))
    if kind == "ptr":
        return PtrType(type_from_json(obj.get("inner")))
    if kind == "optional":
        return OptionalType(type_from_json(obj.get("inner")))
    if kind == "var":
        name = obj.get("name")
        if not isinstance(name, str):
            return ErrorType()
        return TypeVar(name)
    if kind == "range":
        return RangeType()
    if kind == "nil":
        return NIL
    return ErrorType()


# ---------------------------------------------------------------------------
# Predicates, assignability and substitution
# ---------------------------------------------------------------------------


def is_numeric(t: Type) -> bool:
    """True for ``Int`` and ``Float`` and their subcategories."""
    return base_type(t) in (INT, FLOAT, LONG)


def is_assignable(dst: Type, src: Type) -> bool:
    """Can a value of type ``src`` be stored where ``dst`` is expected?

    Rules (ARCHITECTURE section 4):

    * structural equality, recursively;
    * :class:`ErrorType` on either side accepts everything (poison);
    * ``Any`` accepts every value (needed for builtins such as ``print``);
    * ``T?`` accepts a ``T`` value (``nil`` is handled by the checker, which
      has the expression available);
    * there is **no** implicit ``Int`` <-> ``Float`` conversion.
    """
    if isinstance(dst, ErrorType) or isinstance(src, ErrorType):
        return True
    if isinstance(dst, NilType):
        return isinstance(src, NilType)
    if isinstance(src, NilType):
        return isinstance(dst, OptionalType) or dst == ANY
    if dst == ANY:
        return True
    if isinstance(src, SubType):
        # Upcast: a subcategory is usable wherever its base type is expected;
        # nested subcategories upcast to any declared prefix.
        if isinstance(dst, SubType):
            if base_type(dst) != base_type(src):
                return False
            return (
                len(dst.path) <= len(src.path)
                and src.path[: len(dst.path)] == dst.path
            )
        return is_assignable(dst, src.base)
    if isinstance(dst, SubType):
        # Downcast requires an explicit `as` conversion.
        return False
    if isinstance(dst, OptionalType):
        if isinstance(src, OptionalType):
            return is_assignable(dst.inner, src.inner)
        return is_assignable(dst.inner, src)
    if isinstance(dst, PtrType) and isinstance(src, PtrType):
        return is_assignable(dst.inner, src.inner)
    if isinstance(dst, ArrayType) and isinstance(src, ArrayType):
        return is_assignable(dst.elem, src.elem)
    if isinstance(dst, TupleType) and isinstance(src, TupleType):
        if len(dst.items) != len(src.items):
            return False
        return all(is_assignable(a, b) for a, b in zip(dst.items, src.items))
    if isinstance(dst, FnType) and isinstance(src, FnType):
        if len(dst.params) != len(src.params):
            return False
        # Parameters are contravariant: a function that accepts `Any` can be
        # used where a function accepting a concrete type is expected.
        if not all(
            is_assignable(src_param, dst_param)
            for dst_param, src_param in zip(dst.params, src.params)
        ):
            return False
        return is_assignable(dst.ret, src.ret)
    if isinstance(dst, NamedType) and isinstance(src, NamedType):
        if dst.name != src.name or len(dst.args) != len(src.args):
            return False
        return all(
            is_assignable(a, b) for a, b in zip(dst.args, src.args)
        )
    if isinstance(dst, TypeVar) and isinstance(src, TypeVar):
        return dst.name == src.name
    if isinstance(dst, RangeType) and isinstance(src, RangeType):
        return True
    return dst == src


def contains_type_var(t: Type) -> bool:
    """True when ``t`` mentions at least one :class:`TypeVar`."""
    if isinstance(t, TypeVar):
        return True
    if isinstance(t, ArrayType):
        return contains_type_var(t.elem)
    if isinstance(t, TupleType):
        return any(contains_type_var(item) for item in t.items)
    if isinstance(t, FnType):
        return any(contains_type_var(p) for p in t.params) or contains_type_var(t.ret)
    if isinstance(t, NamedType):
        return any(contains_type_var(arg) for arg in t.args)
    if isinstance(t, SubType):
        return contains_type_var(t.base)
    if isinstance(t, OptionalType):
        return contains_type_var(t.inner)
    return False


def is_concrete(t: Type) -> bool:
    """True when ``t`` is fully concrete (no :class:`TypeVar` anywhere)."""
    return not contains_type_var(t)


def substitute(t: Type, mapping: Mapping[str, Type]) -> Type:
    """Replace every :class:`TypeVar` bound in ``mapping`` inside ``t``."""
    if not mapping:
        return t
    if isinstance(t, TypeVar):
        return _resolve_var(t, mapping)
    if isinstance(t, ArrayType):
        return ArrayType(substitute(t.elem, mapping))
    if isinstance(t, TupleType):
        return TupleType(tuple(substitute(item, mapping) for item in t.items))
    if isinstance(t, FnType):
        return FnType(
            tuple(substitute(param, mapping) for param in t.params),
            substitute(t.ret, mapping),
        )
    if isinstance(t, NamedType):
        if not t.args:
            return t
        return NamedType(
            t.name, tuple(substitute(arg, mapping) for arg in t.args)
        )
    if isinstance(t, SubType):
        return SubType(substitute(t.base, mapping), t.path)
    if isinstance(t, OptionalType):
        return OptionalType(substitute(t.inner, mapping))
    return t


def _resolve_var(t: TypeVar, mapping: Mapping[str, Type]) -> Type:
    """Follow chained ``TypeVar`` bindings with a loop guard."""
    seen = {t.name}
    current: Type = t
    while isinstance(current, TypeVar):
        if current.name not in mapping:
            return current
        nxt = mapping[current.name]
        if nxt == current:
            return current
        if isinstance(nxt, TypeVar):
            if nxt.name in seen:
                return current
            seen.add(nxt.name)
        current = nxt
    return current


def _compatible(a: Type, b: Type) -> bool:
    """Loose compatibility used while unifying (accepts either direction)."""
    return a == b or is_assignable(a, b) or is_assignable(b, a)


def unify(pattern: Type, actual: Type, mapping: dict[str, Type]) -> bool:
    """Unify a declared parameter type with an actual argument type.

    Binds :class:`TypeVar` occurrences of ``pattern`` in ``mapping``.  Returns
    ``False`` when the structures cannot match; the caller reports E3006.
    Error types unify with anything so one mistake does not cascade.
    """
    if isinstance(pattern, ErrorType) or isinstance(actual, ErrorType):
        return True
    if isinstance(pattern, TypeVar):
        if pattern.name in mapping:
            return _compatible(_resolve_var(pattern, mapping), actual)
        mapping[pattern.name] = actual
        return True
    if isinstance(actual, TypeVar):
        # A generic body may call another generic function with its own type
        # parameters; the concrete binding happens later during cloning.
        return True
    if isinstance(pattern, SubType) and isinstance(actual, SubType):
        if pattern.path != actual.path:
            return False
        return unify(pattern.base, actual.base, mapping)
    if isinstance(pattern, ArrayType) and isinstance(actual, ArrayType):
        return unify(pattern.elem, actual.elem, mapping)
    if isinstance(pattern, OptionalType) and isinstance(actual, OptionalType):
        return unify(pattern.inner, actual.inner, mapping)
    if isinstance(pattern, OptionalType):
        return unify(pattern.inner, actual, mapping)
    if isinstance(pattern, TupleType) and isinstance(actual, TupleType):
        if len(pattern.items) != len(actual.items):
            return False
        return all(unify(p, a, mapping) for p, a in zip(pattern.items, actual.items))
    if isinstance(pattern, FnType) and isinstance(actual, FnType):
        if len(pattern.params) != len(actual.params):
            return False
        if not all(unify(p, a, mapping) for p, a in zip(pattern.params, actual.params)):
            return False
        return unify(pattern.ret, actual.ret, mapping)
    if isinstance(pattern, NamedType) and isinstance(actual, NamedType):
        if pattern.name != actual.name or len(pattern.args) != len(actual.args):
            return False
        return all(
            unify(p, a, mapping) for p, a in zip(pattern.args, actual.args)
        )
    return _compatible(pattern, actual)


# ---------------------------------------------------------------------------
# Signature records
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class FnSig:
    """Public signature of a function or method."""

    name: str
    type_params: tuple[str, ...] = ()
    params: tuple[Type, ...] = ()
    ret: Type = VOID
    is_method: bool = False
    receiver_type: Type | None = None
    trait_name: str | None = None
    #: True for class/team methods callable as ``Class::fn(...)`` (their body
    #: does not use ``self``/``super`` and they are not ``init``).
    static: bool = False
    #: 0.2.5-PreRelease1 default argument values, aligned with ``params``.
    #: Only compile-time constants are stored (JSON scalars or ``None`` for
    #: "no default"), so interfaces need no expression serialisation.
    defaults: tuple[Any, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type_params": list(self.type_params),
            "params": [type_to_json(param) for param in self.params],
            "ret": type_to_json(self.ret),
            "is_method": self.is_method,
            "receiver_type": (
                None if self.receiver_type is None
                else type_to_json(self.receiver_type)
            ),
            "trait_name": self.trait_name,
            "static": self.static,
            "defaults": list(self.defaults),
        }

    @classmethod
    def from_json(cls, obj: Any) -> "FnSig":
        if not isinstance(obj, dict):
            return cls("", ret=ErrorType())
        receiver: Type | None = None
        raw_receiver = obj.get("receiver_type")
        if raw_receiver is not None:
            receiver = type_from_json(raw_receiver)
        type_params = obj.get("type_params")
        params = obj.get("params")
        return cls(
            name=str(obj.get("name", "")),
            type_params=tuple(
                str(item) for item in type_params
            ) if isinstance(type_params, list) else (),
            params=tuple(
                type_from_json(item) for item in params
            ) if isinstance(params, list) else (),
            ret=type_from_json(obj.get("ret")),
            is_method=bool(obj.get("is_method", False)),
            receiver_type=receiver,
            trait_name=obj.get("trait_name")
            if isinstance(obj.get("trait_name"), str) else None,
            static=bool(obj.get("static", False)),
            defaults=tuple(obj.get("defaults", ()))
            if isinstance(obj.get("defaults"), list) else (),
        )


@dataclass(frozen=True, slots=True)
class VariantSig:
    """One variant of an enum: name, numeric tag and payload types."""

    name: str
    tag: int
    payload: tuple[Type, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "tag": self.tag,
            "payload": [type_to_json(item) for item in self.payload],
        }

    @classmethod
    def from_json(cls, obj: Any) -> "VariantSig":
        if not isinstance(obj, dict):
            return cls("", 0)
        payload = obj.get("payload")
        return cls(
            name=str(obj.get("name", "")),
            tag=int(obj.get("tag", 0)),
            payload=tuple(
                type_from_json(item) for item in payload
            ) if isinstance(payload, list) else (),
        )


@dataclass(frozen=True, slots=True)
class StructSig:
    """Public layout of a struct: ordered ``(field_name, type)`` pairs."""

    name: str
    type_params: tuple[str, ...] = ()
    fields: tuple[tuple[str, Type], ...] = ()

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.fields)

    @property
    def field_types(self) -> tuple[Type, ...]:
        return tuple(field_type for _, field_type in self.fields)

    def field_map(self) -> dict[str, Type]:
        return {name: field_type for name, field_type in self.fields}

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type_params": list(self.type_params),
            "fields": [
                {"name": name, "type": type_to_json(field_type)}
                for name, field_type in self.fields
            ],
        }

    @classmethod
    def from_json(cls, obj: Any) -> "StructSig":
        if not isinstance(obj, dict):
            return cls("")
        raw_fields = obj.get("fields")
        fields: list[tuple[str, Type]] = []
        if isinstance(raw_fields, list):
            for entry in raw_fields:
                if not isinstance(entry, dict):
                    continue
                fields.append(
                    (str(entry.get("name", "")), type_from_json(entry.get("type")))
                )
        type_params = obj.get("type_params")
        return cls(
            name=str(obj.get("name", "")),
            type_params=tuple(
                str(item) for item in type_params
            ) if isinstance(type_params, list) else (),
            fields=tuple(fields),
        )


@dataclass(frozen=True, slots=True)
class ClassSig:
    """Public layout and method signatures of a user class.

    ``base`` is the qualified name of the base class (or ``None``).  ``fields``
    include inherited fields (base fields first) and ``methods`` include
    inherited methods, so importers can plan field indices and dispatch
    without re-reading the defining module.
    """

    name: str
    base: str | None = None
    fields: tuple[tuple[str, Type], ...] = ()
    methods: tuple[FnSig, ...] = ()
    #: True when the declaration is a ``team`` namespace rather than a class.
    is_team: bool = False

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(name for name, _ in self.fields)

    def field_map(self) -> dict[str, Type]:
        return {name: field_type for name, field_type in self.fields}

    def method_map(self) -> dict[str, FnSig]:
        result: dict[str, FnSig] = {}
        for method in self.methods:
            result.setdefault(method.name, method)
        return result

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "base": self.base,
            "fields": [
                {"name": name, "type": type_to_json(field_type)}
                for name, field_type in self.fields
            ],
            "methods": [method.to_json() for method in self.methods],
            "is_team": self.is_team,
        }

    @classmethod
    def from_json(cls, obj: Any) -> "ClassSig":
        if not isinstance(obj, dict):
            return cls("")
        raw_fields = obj.get("fields")
        fields: list[tuple[str, Type]] = []
        if isinstance(raw_fields, list):
            for entry in raw_fields:
                if isinstance(entry, dict):
                    fields.append(
                        (
                            str(entry.get("name", "")),
                            type_from_json(entry.get("type")),
                        )
                    )
        raw_methods = obj.get("methods")
        methods = tuple(
            FnSig.from_json(entry) for entry in raw_methods
        ) if isinstance(raw_methods, list) else ()
        raw_base = obj.get("base")
        return cls(
            name=str(obj.get("name", "")),
            base=raw_base if isinstance(raw_base, str) else None,
            fields=tuple(fields),
            methods=methods,
            is_team=bool(obj.get("is_team", False)),
        )


@dataclass(frozen=True, slots=True)
class EnumSig:
    """Public declaration of an enum: ordered variants with their payloads."""

    name: str
    type_params: tuple[str, ...] = ()
    variants: tuple[VariantSig, ...] = ()

    def variant_map(self) -> dict[str, VariantSig]:
        return {variant.name: variant for variant in self.variants}

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type_params": list(self.type_params),
            "variants": [variant.to_json() for variant in self.variants],
        }

    @classmethod
    def from_json(cls, obj: Any) -> "EnumSig":
        if not isinstance(obj, dict):
            return cls("")
        raw_variants = obj.get("variants")
        variants = tuple(
            VariantSig.from_json(entry) for entry in raw_variants
        ) if isinstance(raw_variants, list) else ()
        type_params = obj.get("type_params")
        return cls(
            name=str(obj.get("name", "")),
            type_params=tuple(
                str(item) for item in type_params
            ) if isinstance(type_params, list) else (),
            variants=variants,
        )


@dataclass(frozen=True, slots=True)
class TraitSig:
    """Public declaration of a trait: method signatures to be implemented."""

    name: str
    type_params: tuple[str, ...] = ()
    methods: tuple[FnSig, ...] = ()

    def method_map(self) -> dict[str, FnSig]:
        return {method.name: method for method in self.methods}

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type_params": list(self.type_params),
            "methods": [method.to_json() for method in self.methods],
        }

    @classmethod
    def from_json(cls, obj: Any) -> "TraitSig":
        if not isinstance(obj, dict):
            return cls("")
        raw_methods = obj.get("methods")
        methods = tuple(
            FnSig.from_json(entry) for entry in raw_methods
        ) if isinstance(raw_methods, list) else ()
        type_params = obj.get("type_params")
        return cls(
            name=str(obj.get("name", "")),
            type_params=tuple(
                str(item) for item in type_params
            ) if isinstance(type_params, list) else (),
            methods=methods,
        )


@dataclass(frozen=True, slots=True)
class ImplSig:
    """Signature-level description of one ``impl`` block.

    ``type_params`` holds the generic parameters introduced by a generic impl
    (``impl Box[T]``); call sites substitute them with the receiver's type
    arguments.
    """

    type_name: str
    type_args: tuple[Type, ...] = ()
    trait_name: str | None = None
    methods: tuple[FnSig, ...] = ()
    type_params: tuple[str, ...] = ()

    def method_map(self) -> dict[str, FnSig]:
        return {method.name: method for method in self.methods}

    def to_json(self) -> dict[str, Any]:
        return {
            "type_name": self.type_name,
            "type_args": [type_to_json(arg) for arg in self.type_args],
            "trait_name": self.trait_name,
            "type_params": list(self.type_params),
            "methods": [method.to_json() for method in self.methods],
        }

    @classmethod
    def from_json(cls, obj: Any) -> "ImplSig":
        if not isinstance(obj, dict):
            return cls("")
        raw_args = obj.get("type_args")
        raw_methods = obj.get("methods")
        raw_type_params = obj.get("type_params")
        return cls(
            type_name=str(obj.get("type_name", "")),
            type_args=tuple(
                type_from_json(item) for item in raw_args
            ) if isinstance(raw_args, list) else (),
            trait_name=obj.get("trait_name")
            if isinstance(obj.get("trait_name"), str) else None,
            methods=tuple(
                FnSig.from_json(entry) for entry in raw_methods
            ) if isinstance(raw_methods, list) else (),
            type_params=tuple(
                str(item) for item in raw_type_params
            ) if isinstance(raw_type_params, list) else (),
        )


# ---------------------------------------------------------------------------
# Module interface
# ---------------------------------------------------------------------------


@dataclass
class Interface:
    """The public surface of one module, cached and hashed for incrementality."""

    module: str
    functions: dict[str, FnSig] = field(default_factory=dict)
    structs: dict[str, StructSig] = field(default_factory=dict)
    enums: dict[str, EnumSig] = field(default_factory=dict)
    classes: dict[str, ClassSig] = field(default_factory=dict)
    traits: dict[str, TraitSig] = field(default_factory=dict)
    impls: list[ImplSig] = field(default_factory=list)
    #: Top-level declarations that exist but are *not* exported.  Importing one
    #: of these is E2013 rather than E5002.  Part of the public interface hash.
    private_names: tuple[str, ...] = ()

    # -- serialisation --------------------------------------------------
    def to_json(self) -> dict[str, Any]:
        """Canonical JSON-compatible representation (stable key order)."""
        return {
            "module": self.module,
            "functions": {
                name: self.functions[name].to_json()
                for name in sorted(self.functions)
            },
            "structs": {
                name: self.structs[name].to_json()
                for name in sorted(self.structs)
            },
            "enums": {
                name: self.enums[name].to_json()
                for name in sorted(self.enums)
            },
            "classes": {
                name: self.classes[name].to_json()
                for name in sorted(self.classes)
            },
            "traits": {
                name: self.traits[name].to_json()
                for name in sorted(self.traits)
            },
            "impls": [impl.to_json() for impl in self.impls],
            "private_names": list(self.private_names),
        }

    @classmethod
    def from_json(cls, obj: Any) -> "Interface":
        if not isinstance(obj, dict):
            return cls("")
        interface = cls(module=str(obj.get("module", "")))
        raw_functions = obj.get("functions")
        if isinstance(raw_functions, dict):
            for name, entry in raw_functions.items():
                interface.functions[str(name)] = FnSig.from_json(entry)
        raw_structs = obj.get("structs")
        if isinstance(raw_structs, dict):
            for name, entry in raw_structs.items():
                interface.structs[str(name)] = StructSig.from_json(entry)
        raw_enums = obj.get("enums")
        if isinstance(raw_enums, dict):
            for name, entry in raw_enums.items():
                interface.enums[str(name)] = EnumSig.from_json(entry)
        raw_classes = obj.get("classes")
        if isinstance(raw_classes, dict):
            for name, entry in raw_classes.items():
                interface.classes[str(name)] = ClassSig.from_json(entry)
        raw_traits = obj.get("traits")
        if isinstance(raw_traits, dict):
            for name, entry in raw_traits.items():
                interface.traits[str(name)] = TraitSig.from_json(entry)
        raw_impls = obj.get("impls")
        if isinstance(raw_impls, list):
            interface.impls = [ImplSig.from_json(entry) for entry in raw_impls]
        raw_private = obj.get("private_names")
        if isinstance(raw_private, list):
            interface.private_names = tuple(str(item) for item in raw_private)
        return interface

    # -- convenience ----------------------------------------------------
    def is_empty(self) -> bool:
        """True when the module exports nothing."""
        return not (
            self.functions
            or self.structs
            or self.enums
            or self.classes
            or self.traits
            or self.impls
        )


def fn_sig(
    name: str,
    params: Iterable[Type],
    ret: Type,
    type_params: Iterable[str] = (),
    *,
    is_method: bool = False,
    receiver_type: Type | None = None,
    trait_name: str | None = None,
    defaults: Iterable[Any] = (),
) -> FnSig:
    """Convenience constructor mirroring the source declaration order."""
    return FnSig(
        name=name,
        type_params=tuple(type_params),
        params=tuple(params),
        ret=ret,
        is_method=is_method,
        receiver_type=receiver_type,
        trait_name=trait_name,
        defaults=tuple(defaults),
    )


def interface_hash(interface: Interface) -> str:
    """SHA-256 (hex) of the canonical JSON of ``interface``."""
    payload = json.dumps(
        interface.to_json(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

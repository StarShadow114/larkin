"""Stack virtual machine for Larkin bytecode (ARCHITECTURE section 5).

Value model
-----------
``NIL`` is a singleton; ``Bool`` is a real ``bool``; ``Int`` and ``Char`` are
plain Python ``int`` values (Larkin has no integer/char tag at runtime, so a
``Char`` produced by string indexing prints as its code point); ``Float`` is
``float``; ``Str`` is ``str``; arrays are ``list``; tuples are ``tuple``.
Structs, enums, ranges, iterators and first-class functions use the small
classes below.

A program exits with status ``0`` whenever it terminates normally (``HALT``,
falling off the entry function's ``RETURN``), even when ``main`` returns a
non-nil value; runtime failures raise :class:`LarkinRuntimeError` and the CLI
maps them to exit status ``1``.  ``run()`` therefore always returns ``0``.

Ranges are half-open (``0..5`` iterates 0,1,2,3,4).  Integer arithmetic wraps
at 64 bits (two's complement); ``Int`` division by zero raises ``R0003`` while
``Float`` division follows IEEE-754 (``inf``/``nan``).
"""

from __future__ import annotations

import base64 as _base64
import builtins as _py_builtins
import importlib as _importlib
import json as _json
import math
import os as _os
import threading
import sys
import urllib.request as _urllib_request
import zipfile as _zipfile
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .bytecode import (
    BUILTIN_ARITIES,
    BUILTIN_PREFIX,
    OP_ADDR_FIELD,
    OP_ADDR_GLOBAL,
    OP_ADDR_LOCAL,
    OP_ADD,
    OP_BITAND,
    OP_BITNOT,
    OP_BITOR,
    OP_BITXOR,
    OP_ASSERT,
    OP_CALL,
    OP_CALL_METHOD,
    OP_CALL_VALUE,
    OP_CAST,
    OP_SAFE_CAST,
    OP_TYPE_IS,
    OP_CONST,
    OP_DIV,
    OP_DUP,
    OP_ENUM_GET,
    OP_ERROR_CODE,
    OP_ERROR_FIELD,
    OP_ERROR_KIND,
    OP_ENUM_TAG,
    OP_EQ,
    OP_FIELD_GET,
    OP_FIELD_SET,
    OP_GE,
    OP_GT,
    OP_HALT,
    OP_INDEX,
    OP_INDEX_SET,
    OP_ITER_NEW,
    OP_ITER_NEXT,
    OP_JUMP,
    OP_JUMP_IF_FALSE,
    OP_JUMP_IF_NOT_NIL,
    OP_GLOBAL_GET,
    OP_GLOBAL_SET,
    OP_LAZY_GET,
    OP_LADD,
    OP_LBITAND,
    OP_LBITNOT,
    OP_LBITOR,
    OP_LBITXOR,
    OP_LDIV,
    OP_LMOD,
    OP_LMUL,
    OP_LNEG,
    OP_LPOW,
    OP_LSHL,
    OP_LSHR,
    OP_LSUB,
    OP_JUMP_IF_TRUE,
    OP_LE,
    OP_LOAD_LOCAL,
    OP_LOAD_PTR,
    OP_LT,
    OP_MAKE_ARRAY,
    OP_MAKE_CLOSURE,
    OP_MAKE_ENUM,
    OP_MAKE_RANGE,
    OP_MAKE_STRUCT,
    OP_MAKE_TUPLE,
    OP_MOD,
    OP_MUL,
    OP_NE,
    OP_NEG,
    OP_NEW_CLASS,
    OP_NIL,
    OP_NOT,
    OP_POP,
    OP_POW,
    OP_RAISE,
    OP_RETURN,
    OP_SHL,
    OP_SHR,
    OP_SLICE,
    OP_STORE_LOCAL,
    OP_STORE_PTR,
    OP_SUB,
    OP_SWAP,
    OP_TUPLE_GET,
    OP_UNWRAP,
    BytecodeError,
    Function,
    validate_bundle,
)
from .diag import Renderer, RuntimeTraceFrame
from .span import Span

#: Maximum number of simultaneous call frames (ARCHITECTURE section 9, R0004).
MAX_CALL_DEPTH = 10000

_MASK64 = (1 << 64) - 1
_SIGN64 = 1 << 63
MIN_I64 = -_SIGN64
MAX_I64 = _SIGN64 - 1


class _Nil:
    """The single ``nil`` sentinel (falsy, compares equal only to itself)."""

    __slots__ = ()

    _instance: "_Nil | None" = None

    def __new__(cls) -> "_Nil":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self) -> str:
        return "nil"

    def __bool__(self) -> bool:
        return False

    def __eq__(self, other: object) -> bool:
        return other is self

    def __ne__(self, other: object) -> bool:
        return other is not self

    def __hash__(self) -> int:
        return 0x6E696C


NIL = _Nil()


@dataclass
class StructVal:
    """A struct instance: qualified type name plus fields in layout order."""

    type_name: str
    fields: list[Any]


@dataclass
class EnumVal:
    """An enum value: qualified type name, variant tag and payload fields."""

    type_name: str
    tag: int
    payload: list[Any]


@dataclass
class ClosureVal:
    """A first-class function value with captured variables.

    ``captured`` is prepended to the call arguments by ``CALL_VALUE`` so the
    lifted lambda's synthetic function sees its captures as leading locals.
    """

    name: str
    captured: list[Any]


@dataclass
class RangeVal:
    """A half-open integer range ``start..end`` (``start`` inclusive)."""

    start: int
    end: int


@dataclass
class IteratorVal:
    """Iterator state; ``kind`` is ``array``, ``str`` or ``range``."""

    kind: str
    seq: Any
    index: int


@dataclass
class ClassVal:
    """A heap-allocated class instance (reference semantics).

    ``fields`` follows the class layout (base fields first); ``type_name`` is
    the concrete runtime class, which drives virtual method dispatch.
    """

    type_name: str
    fields: list[Any]


@dataclass
class PtrVal:
    """A safe managed pointer.

    ``kind`` is ``local``, ``global``, ``field`` or ``block``.  Memory-block
    pointers own a byte array; ``freed`` tracks explicit ``mem_free`` calls.
    """

    kind: str  # "local" | "global" | "field" | "block"
    owner: Any
    key: Any
    block: Any = None
    freed: bool = False


@dataclass
class ErrorVal:
    """A first-class error value produced by ``CustomError``.

    ``kind`` is ``E``/``W``/``R``; ``code`` is either an integer supplied by
    the program or a string (runtime errors use ``"R0001"`` style codes).
    """

    kind: str
    code: Any
    message: str

    def display_code(self) -> str:
        if type(self.code) is int:
            return f"{self.kind}{self.code}"
        return str(self.code)


class LarkinThrown(Exception):
    """Internal Python exception carrying a raised :class:`ErrorVal`."""

    def __init__(self, error: ErrorVal, span: Span | None = None) -> None:
        super().__init__(error.display_code() + ": " + error.message)
        self.error = error
        self.span = span
        self.trace: list[RuntimeTraceFrame] = []


@dataclass
class PyVal:
    """Opaque handle to an arbitrary Python object crossing the bridge."""

    value: Any
    label: str = "python"


@dataclass
class FnVal:
    """A first-class function value wrapping a qualified function/builtin name."""

    name: str


class LarkinRuntimeError(Exception):
    """A Larkin runtime panic (``R0xxx``) with span and stack trace.

    Attributes:
        code: diagnostic code such as ``R0001``.
        args: message-table placeholder values (always a dict).
        span: the faulting instruction's source span, when known.
        trace: :class:`larkin.diag.RuntimeTraceFrame` list, innermost first.
    """

    def __init__(
        self,
        code: str,
        args: Mapping[str, Any] | None = None,
        span: Span | None = None,
        trace: Sequence[RuntimeTraceFrame] | None = None,
        message: str | None = None,
    ) -> None:
        error_args = dict(args or {})
        summary = self._summarise(code, error_args, message)
        super().__init__(summary)
        self.code = code
        self._args = error_args
        self.span = span
        self.trace = list(trace or [])
        self.message = message

    @property
    def args(self) -> dict[str, Any]:
        """Message-table placeholder values (kept separate from ``BaseException.args``)."""
        return self._args

    @args.setter
    def args(self, value: Mapping[str, Any]) -> None:
        self._args = dict(value)

    @staticmethod
    def _summarise(
        code: str, args: Mapping[str, Any], message: str | None
    ) -> str:
        parts = [str(code)]
        if message:
            parts.append(message)
        if args:
            rendered = ", ".join(f"{key}={value!r}" for key, value in args.items())
            parts.append(rendered)
        return ": ".join(parts)

    def __str__(self) -> str:
        return self._summarise(self.code, self._args, self.message)

    def render(self, renderer: Renderer) -> str:
        """Render the panic and its stack trace with a :class:`diag.Renderer`."""
        return renderer.render_runtime_error(
            self.code, self.span, self.trace, **self.args
        )


# ---------------------------------------------------------------------------
# Type/label helpers
# ---------------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    return type(value) is int


def _type_name(value: Any) -> str:
    """Human-readable runtime type name used in ``R0008`` messages."""
    if value is NIL:
        return "nil"
    kind = type(value)
    if kind is bool:
        return "Bool"
    if kind is int:
        return "Int"
    if kind is float:
        return "Float"
    if kind is str:
        return "Str"
    if kind is ClassVal:
        return f"Class({value.type_name})"
    if kind is list:
        return "Array"
    if kind is tuple:
        return "Tuple"
    if kind is StructVal:
        return f"Struct({value.type_name})"
    if kind is EnumVal:
        return f"Enum({value.type_name})"
    if kind is ErrorVal:
        return f"Error({value.display_code()})"
    if kind is PtrVal:
        return "Ptr"
    if kind is PyVal:
        return f"Python({value.label})"
    return kind.__name__


def _format_float(value: float) -> str:
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


def _display(value: Any, nested: bool = False) -> str:
    """Printable representation of a Larkin value (used by ``str``/print)."""
    if value is NIL:
        return "nil"
    kind = type(value)
    if kind is bool:
        return "true" if value else "false"
    if kind is int:
        return str(value)
    if kind is float:
        return _format_float(value)
    if kind is str:
        return _quote_string(value) if nested else value
    if kind is ClassVal:
        fields = ", ".join(_display(item, True) for item in value.fields)
        return f"{value.type_name}({fields})"
    if kind is list:
        return "[" + ", ".join(_display(item, True) for item in value) + "]"
    if kind is tuple:
        if len(value) == 1:
            return "(" + _display(value[0], True) + ",)"
        return "(" + ", ".join(_display(item, True) for item in value) + ")"
    if kind is ErrorVal:
        return f"Error({value.display_code()})"
    if kind is PtrVal:
        return f"&<{value.key}>"
    if kind is StructVal:
        rendered = ", ".join(_display(item, True) for item in value.fields)
        return f"{value.type_name}({rendered})"
    if kind is EnumVal:
        rendered = "".join(f"({_display(item, True)})" for item in value.payload)
        return f"{value.type_name}::{value.tag}{rendered}"
    if kind is RangeVal:
        return f"{value.start}..{value.end}"
    if kind is IteratorVal:
        return f"<iterator {value.kind}>"
    if kind is FnVal:
        return f"<fn {value.name}>"
    if kind is ClosureVal:
        return f"<closure {value.name}>"
    if kind is PyVal:
        return f"<python {value.label}: {value.value!r}>"
    return str(value)


def _quote_string(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def format_value(value: Any) -> str:
    """Public wrapper around the VM's printing rules (``str``/``print``)."""
    return _display(value)


def _data_type_error(op: str, *values: Any) -> LarkinRuntimeError:
    types = ", ".join(_type_name(value) for value in values)
    return LarkinRuntimeError(
        "R0008",
        {
            "op": op,
            "types": types,
            "msg": f"`{op}` does not accept {types}",
        },
    )


def _type_error_args(op: str, types: str, message: str) -> dict[str, Any]:
    """R0008 argument set matching the message-table placeholders."""
    return {"op": op, "types": types, "msg": message}


def _bounds_error(index: int, length: int) -> LarkinRuntimeError:
    """R0002 with the ``{index}``/``{len}`` placeholders used by messages/*.yml."""
    return LarkinRuntimeError("R0002", {"index": index, "len": length})


def _slice_bounds_error(start: int, end: int, length: int) -> LarkinRuntimeError:
    """R0007 with the ``{start}``/``{end}``/``{len}`` placeholders."""
    return LarkinRuntimeError(
        "R0007", {"start": start, "end": end, "len": length}
    )


def _py_to_larkin(value: Any) -> Any:
    """Convert a Python value into the closest Larkin runtime value."""
    if isinstance(value, PyVal):
        return value.value
    if value is None:
        return NIL
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float or type(value) is str:
        return value
    if isinstance(value, (list, tuple)):
        return [_py_to_larkin(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _py_to_larkin(item) for key, item in value.items()}
    return PyVal(value, type(value).__name__)


def _larkin_to_py(value: Any) -> Any:
    """Convert a Larkin value into a Python object for the bridge."""
    if isinstance(value, PyVal):
        return value.value
    if value is NIL:
        return None
    if type(value) in (bool, int, float, str):
        return value
    if isinstance(value, (list, tuple)):
        return [_larkin_to_py(item) for item in value]
    if isinstance(value, dict):
        return {key: _larkin_to_py(item) for key, item in value.items()}
    raise LarkinRuntimeError(
        "R0016",
        {
            "msg": f"cannot pass {_type_name(value)} to Python; convert it first",
        },
    )


def _py_error(operation: str, error: BaseException) -> LarkinRuntimeError:
    return LarkinRuntimeError(
        "R0016", {"msg": f"{operation}: {type(error).__name__}: {error}"}
    )


def _equals(left: Any, right: Any) -> bool:
    """Structural equality for ``EQ``/``NE``."""
    if left is NIL or right is NIL:
        return left is right
    kind = type(left)
    if kind is not type(right):
        return False
    if kind is bool or kind is int or kind is float or kind is str:
        return bool(left == right)
    if kind is ClassVal:
        return left is right
    if kind is list:
        if len(left) != len(right):
            return False
        return all(_equals(a, b) for a, b in zip(left, right))
    if kind is tuple:
        if len(left) != len(right):
            return False
        return all(_equals(a, b) for a, b in zip(left, right))
    if kind is StructVal:
        if left.type_name != right.type_name:
            return False
        if len(left.fields) != len(right.fields):
            return False
        return all(_equals(a, b) for a, b in zip(left.fields, right.fields))
    if kind is EnumVal:
        if left.type_name != right.type_name or left.tag != right.tag:
            return False
        if len(left.payload) != len(right.payload):
            return False
        return all(_equals(a, b) for a, b in zip(left.payload, right.payload))
    if kind is RangeVal:
        return left.start == right.start and left.end == right.end
    if kind is IteratorVal:
        return (
            left.kind == right.kind
            and left.index == right.index
            and _equals(left.seq, right.seq)
        )
    if kind is FnVal:
        return left.name == right.name
    return bool(left == right)


def _compare(left: Any, right: Any, symbol: str) -> int:
    """Three-way comparison for ordered operators; raises on unsupported types."""
    if type(left) is int and type(right) is int:
        return (left > right) - (left < right)
    if type(left) is float and type(right) is float:
        return (left > right) - (left < right)
    if type(left) is str and type(right) is str:
        return (left > right) - (left < right)
    if type(left) is bool and type(right) is bool:
        return (int(left) > int(right)) - (int(left) < int(right))
    raise _data_type_error(symbol, left, right)


def _add(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left + right)
    if type(left) is float and type(right) is float:
        return left + right
    if type(left) is str and type(right) is str:
        return left + right
    raise _data_type_error("+", left, right)


def _sub(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left - right)
    if type(left) is float and type(right) is float:
        return left - right
    raise _data_type_error("-", left, right)


def _mul(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left * right)
    if type(left) is float and type(right) is float:
        return left * right
    raise _data_type_error("*", left, right)


def _int_div(left: int, right: int) -> int:
    if right == 0:
        raise LarkinRuntimeError("R0003", {"op": "division"})
    quotient = abs(left) // abs(right)
    if (left < 0) != (right < 0):
        quotient = -quotient
    return _wrap_int(quotient)


def _float_div(left: float, right: float) -> float:
    if right == 0.0:
        if left == 0.0 or math.isnan(left):
            return float("nan")
        sign = math.copysign(1.0, left) * math.copysign(1.0, right)
        return math.copysign(math.inf, sign)
    return left / right


def _div(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _int_div(left, right)
    if type(left) is float and type(right) is float:
        return _float_div(left, right)
    raise _data_type_error("/", left, right)


def _mod(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        quotient = _int_div(left, right)
        return _wrap_int(left - right * quotient)
    if type(left) is float and type(right) is float:
        if right == 0.0:
            return float("nan")
        return math.fmod(left, right)
    raise _data_type_error("%", left, right)


def _pow(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        if right < 0:
            raise LarkinRuntimeError(
                "R0008",
                _type_error_args("**", "Int, Int", "negative exponent for `**`"),
            )
        return _wrap_int(pow(left, right, 1 << 64))
    if type(left) is float and type(right) is float:
        try:
            return math.pow(left, right)
        except OverflowError:
            return math.inf
        except ValueError:
            return float("nan")
    raise _data_type_error("**", left, right)


def _neg(value: Any) -> Any:
    if type(value) is int:
        return _wrap_int(-value)
    if type(value) is float:
        return -value
    raise _data_type_error("-", value)


def _not(value: Any) -> bool:
    if type(value) is not bool:
        raise _data_type_error("!", value)
    return not value


def _bitnot(value: Any) -> int:
    if type(value) is not int:
        raise _data_type_error("~", value)
    return _wrap_int(~value)


def _bit_binary(op: str, left: Any, right: Any) -> int:
    if type(left) is not int or type(right) is not int:
        raise _data_type_error(op, left, right)
    if op == "&":
        return _wrap_int((left & _MASK64) & (right & _MASK64))
    if op == "|":
        return _wrap_int((left & _MASK64) | (right & _MASK64))
    return _wrap_int((left & _MASK64) ^ (right & _MASK64))


def _shift(op: str, left: Any, right: Any) -> int:
    if type(left) is not int or type(right) is not int:
        raise _data_type_error(op, left, right)
    count = right & 63
    if op == "<<":
        return _wrap_int((left & _MASK64) << count)
    return _wrap_int(left >> count)


def _cast(kind: int, value: Any) -> Any:
    if kind in (6, 12):  # subcategory / newtype: no runtime representation
        return value
    if kind == 7:  # Long -> Int (range-checked)
        if type(value) is int:
            if not MIN_I64 <= value <= MAX_I64:
                raise LarkinRuntimeError("R0009", {"value": value})
            return value
    elif kind == 8:  # Int/Char -> Long
        if type(value) is int:
            return value
    elif kind == 9:  # Long -> Long
        if type(value) is int:
            return value
    elif kind == 10:  # Float -> Long
        if type(value) is float:
            if math.isnan(value) or math.isinf(value):
                raise LarkinRuntimeError("R0008", {"msg": "cannot cast a non-finite Float to Long"})
            return int(value)
    elif kind == 11:  # Long -> Float
        if type(value) is int:
            return float(value)
    if kind == 0:  # int -> float
        if type(value) is int:
            return float(value)
    elif kind == 1:  # float -> int (truncate toward zero)
        if type(value) is float:
            if math.isnan(value) or math.isinf(value):
                raise LarkinRuntimeError(
                    "R0008",
                    _type_error_args(
                        "cast Float -> Int",
                        "Float",
                        "cannot cast a non-finite Float to Int",
                    ),
                )
            return _wrap_int(int(value))
    elif kind == 2:  # int -> char
        if type(value) is int:
            if not 0 <= value <= 0x10FFFF:
                raise LarkinRuntimeError(
                    "R0008",
                    _type_error_args(
                        "cast Int -> Char",
                        "Int",
                        "Char code point is outside the Unicode range",
                    ),
                )
            return value
    elif kind == 3:  # char -> int
        if type(value) is int:
            return value
    elif kind == 4:  # int -> int
        if type(value) is int:
            return _wrap_int(value)
    elif kind == 5:  # float -> float
        if type(value) is float:
            return value
    else:
        raise BytecodeError(f"invalid CAST kind {kind}")
    raise LarkinRuntimeError(
        "R0008",
        _type_error_args(
            f"cast {kind}", _type_name(value), f"cannot cast {_type_name(value)}"
        ),
    )


def _index(obj: Any, index_value: Any) -> Any:
    if type(index_value) is not int:
        raise _data_type_error("index", obj, index_value)
    if isinstance(obj, str):
        if not 0 <= index_value < len(obj):
            raise _bounds_error(index_value, len(obj))
        return ord(obj[index_value])
    if isinstance(obj, (list, tuple)):
        if not 0 <= index_value < len(obj):
            raise _bounds_error(index_value, len(obj))
        return obj[index_value]
    raise _data_type_error("index", obj)


def _index_set(obj: Any, index_value: Any, value: Any) -> None:
    if not isinstance(obj, list):
        raise _data_type_error("index assignment", obj, value)
    if type(index_value) is not int:
        raise _data_type_error("index assignment", obj, index_value)
    if not 0 <= index_value < len(obj):
        raise _bounds_error(index_value, len(obj))
    obj[index_value] = value


def _slice(obj: Any, start: Any, end: Any) -> Any:
    if isinstance(obj, str):
        length = len(obj)
    elif isinstance(obj, (list, tuple)):
        length = len(obj)
    else:
        raise _data_type_error("slice", obj)
    begin = 0 if start is None else start
    finish = length if end is None else end
    if type(begin) is not int or type(finish) is not int:
        raise _data_type_error("slice", obj)
    if not 0 <= begin <= finish <= length:
        raise _slice_bounds_error(begin, finish, length)
    if isinstance(obj, str):
        return obj[begin:finish]
    if isinstance(obj, list):
        return list(obj[begin:finish])
    return tuple(obj[begin:finish])


def _iter_new(obj: Any) -> IteratorVal:
    if isinstance(obj, list):
        return IteratorVal("array", obj, 0)
    if isinstance(obj, str):
        return IteratorVal("str", obj, 0)
    if isinstance(obj, RangeVal):
        return IteratorVal("range", obj, obj.start)
    raise _data_type_error("iterate", obj)


def _wrap_int(value: int) -> int:
    """Wrap an integer to signed 64-bit two's complement."""
    value &= _MASK64
    if value >= _SIGN64:
        value -= 1 << 64
    return value


def _py_to_larkin(value: Any) -> Any:
    """Convert a Python value into the closest Larkin runtime value."""
    if isinstance(value, PyVal):
        return value.value
    if value is None:
        return NIL
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float or type(value) is str:
        return value
    if isinstance(value, (list, tuple)):
        return [_py_to_larkin(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _py_to_larkin(item) for key, item in value.items()}
    return PyVal(value, type(value).__name__)


def _larkin_to_py(value: Any) -> Any:
    """Convert a Larkin value into a Python object for the bridge."""
    if isinstance(value, PyVal):
        return value.value
    if value is NIL:
        return None
    if type(value) in (bool, int, float, str):
        return value
    if isinstance(value, (list, tuple)):
        return [_larkin_to_py(item) for item in value]
    if isinstance(value, dict):
        return {key: _larkin_to_py(item) for key, item in value.items()}
    raise LarkinRuntimeError(
        "R0016",
        {
            "msg": f"cannot pass {_type_name(value)} to Python; convert it first",
        },
    )


def _py_error(operation: str, error: BaseException) -> LarkinRuntimeError:
    return LarkinRuntimeError(
        "R0016", {"msg": f"{operation}: {type(error).__name__}: {error}"}
    )


def _equals(left: Any, right: Any) -> bool:
    """Structural equality for ``EQ``/``NE``."""
    if left is NIL or right is NIL:
        return left is right
    kind = type(left)
    if kind is not type(right):
        return False
    if kind is bool or kind is int or kind is float or kind is str:
        return bool(left == right)
    if kind is list:
        if len(left) != len(right):
            return False
        return all(_equals(a, b) for a, b in zip(left, right))
    if kind is tuple:
        if len(left) != len(right):
            return False
        return all(_equals(a, b) for a, b in zip(left, right))
    if kind is StructVal:
        if left.type_name != right.type_name:
            return False
        if len(left.fields) != len(right.fields):
            return False
        return all(_equals(a, b) for a, b in zip(left.fields, right.fields))
    if kind is EnumVal:
        if left.type_name != right.type_name or left.tag != right.tag:
            return False
        if len(left.payload) != len(right.payload):
            return False
        return all(_equals(a, b) for a, b in zip(left.payload, right.payload))
    if kind is RangeVal:
        return left.start == right.start and left.end == right.end
    if kind is IteratorVal:
        return (
            left.kind == right.kind
            and left.index == right.index
            and _equals(left.seq, right.seq)
        )
    if kind is FnVal:
        return left.name == right.name
    return bool(left == right)


def _compare(left: Any, right: Any, symbol: str) -> int:
    """Three-way comparison for ordered operators; raises on unsupported types."""
    if type(left) is int and type(right) is int:
        return (left > right) - (left < right)
    if type(left) is float and type(right) is float:
        return (left > right) - (left < right)
    if type(left) is str and type(right) is str:
        return (left > right) - (left < right)
    if type(left) is bool and type(right) is bool:
        return (int(left) > int(right)) - (int(left) < int(right))
    raise _data_type_error(symbol, left, right)


def _add(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left + right)
    if type(left) is float and type(right) is float:
        return left + right
    if type(left) is str and type(right) is str:
        return left + right
    raise _data_type_error("+", left, right)


def _sub(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left - right)
    if type(left) is float and type(right) is float:
        return left - right
    raise _data_type_error("-", left, right)


def _mul(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _wrap_int(left * right)
    if type(left) is float and type(right) is float:
        return left * right
    raise _data_type_error("*", left, right)


def _int_div(left: int, right: int) -> int:
    if right == 0:
        raise LarkinRuntimeError("R0003", {"op": "division"})
    quotient = abs(left) // abs(right)
    if (left < 0) != (right < 0):
        quotient = -quotient
    return _wrap_int(quotient)


def _float_div(left: float, right: float) -> float:
    if right == 0.0:
        if left == 0.0 or math.isnan(left):
            return float("nan")
        sign = math.copysign(1.0, left) * math.copysign(1.0, right)
        return math.copysign(math.inf, sign)
    return left / right


def _div(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        return _int_div(left, right)
    if type(left) is float and type(right) is float:
        return _float_div(left, right)
    raise _data_type_error("/", left, right)


def _mod(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        quotient = _int_div(left, right)
        return _wrap_int(left - right * quotient)
    if type(left) is float and type(right) is float:
        if right == 0.0:
            return float("nan")
        return math.fmod(left, right)
    raise _data_type_error("%", left, right)


def _pow(left: Any, right: Any) -> Any:
    if type(left) is int and type(right) is int:
        if right < 0:
            raise LarkinRuntimeError(
                "R0008",
                _type_error_args("**", "Int, Int", "negative exponent for `**`"),
            )
        return _wrap_int(pow(left, right, 1 << 64))
    if type(left) is float and type(right) is float:
        try:
            return math.pow(left, right)
        except OverflowError:
            return math.inf
        except ValueError:
            return float("nan")
    raise _data_type_error("**", left, right)


def _neg(value: Any) -> Any:
    if type(value) is int:
        return _wrap_int(-value)
    if type(value) is float:
        return -value
    raise _data_type_error("-", value)


def _not(value: Any) -> bool:
    if type(value) is not bool:
        raise _data_type_error("!", value)
    return not value


def _bitnot(value: Any) -> int:
    if type(value) is not int:
        raise _data_type_error("~", value)
    return _wrap_int(~value)


def _bit_binary(op: str, left: Any, right: Any) -> int:
    if type(left) is not int or type(right) is not int:
        raise _data_type_error(op, left, right)
    if op == "&":
        return _wrap_int((left & _MASK64) & (right & _MASK64))
    if op == "|":
        return _wrap_int((left & _MASK64) | (right & _MASK64))
    return _wrap_int((left & _MASK64) ^ (right & _MASK64))


def _shift(op: str, left: Any, right: Any) -> int:
    if type(left) is not int or type(right) is not int:
        raise _data_type_error(op, left, right)
    count = right & 63
    if op == "<<":
        return _wrap_int((left & _MASK64) << count)
    return _wrap_int(left >> count)


def _cast(kind: int, value: Any) -> Any:
    if kind in (6, 12):  # subcategory / newtype: no runtime representation
        return value
    if kind == 7:  # Long -> Int (range-checked)
        if type(value) is int:
            if not MIN_I64 <= value <= MAX_I64:
                raise LarkinRuntimeError("R0009", {"value": value})
            return value
    elif kind == 8:  # Int/Char -> Long
        if type(value) is int:
            return value
    elif kind == 9:  # Long -> Long
        if type(value) is int:
            return value
    elif kind == 10:  # Float -> Long
        if type(value) is float:
            if math.isnan(value) or math.isinf(value):
                raise LarkinRuntimeError("R0008", {"msg": "cannot cast a non-finite Float to Long"})
            return int(value)
    elif kind == 11:  # Long -> Float
        if type(value) is int:
            return float(value)
    if kind == 0:  # int -> float
        if type(value) is int:
            return float(value)
    elif kind == 1:  # float -> int (truncate toward zero)
        if type(value) is float:
            if math.isnan(value) or math.isinf(value):
                raise LarkinRuntimeError(
                    "R0008",
                    _type_error_args(
                        "cast Float -> Int",
                        "Float",
                        "cannot cast a non-finite Float to Int",
                    ),
                )
            return _wrap_int(int(value))
    elif kind == 2:  # int -> char
        if type(value) is int:
            if not 0 <= value <= 0x10FFFF:
                raise LarkinRuntimeError(
                    "R0008",
                    _type_error_args(
                        "cast Int -> Char",
                        "Int",
                        "Char code point is outside the Unicode range",
                    ),
                )
            return value
    elif kind == 3:  # char -> int
        if type(value) is int:
            return value
    elif kind == 4:  # int -> int
        if type(value) is int:
            return _wrap_int(value)
    elif kind == 5:  # float -> float
        if type(value) is float:
            return value
    else:
        raise BytecodeError(f"invalid CAST kind {kind}")
    raise LarkinRuntimeError(
        "R0008",
        _type_error_args(
            f"cast {kind}", _type_name(value), f"cannot cast {_type_name(value)}"
        ),
    )


def _index(obj: Any, index_value: Any) -> Any:
    if type(index_value) is not int:
        raise _data_type_error("index", obj, index_value)
    if isinstance(obj, str):
        if not 0 <= index_value < len(obj):
            raise _bounds_error(index_value, len(obj))
        return ord(obj[index_value])
    if isinstance(obj, (list, tuple)):
        if not 0 <= index_value < len(obj):
            raise _bounds_error(index_value, len(obj))
        return obj[index_value]
    raise _data_type_error("index", obj)


def _index_set(obj: Any, index_value: Any, value: Any) -> None:
    if not isinstance(obj, list):
        raise _data_type_error("index assignment", obj, value)
    if type(index_value) is not int:
        raise _data_type_error("index assignment", obj, index_value)
    if not 0 <= index_value < len(obj):
        raise _bounds_error(index_value, len(obj))
    obj[index_value] = value


def _slice(obj: Any, start: Any, end: Any) -> Any:
    if isinstance(obj, str):
        length = len(obj)
    elif isinstance(obj, (list, tuple)):
        length = len(obj)
    else:
        raise _data_type_error("slice", obj)
    begin = 0 if start is None else start
    finish = length if end is None else end
    if type(begin) is not int or type(finish) is not int:
        raise _data_type_error("slice", obj)
    if not 0 <= begin <= finish <= length:
        raise _slice_bounds_error(begin, finish, length)
    if isinstance(obj, str):
        return obj[begin:finish]
    if isinstance(obj, list):
        return list(obj[begin:finish])
    return tuple(obj[begin:finish])


def _decode_const(const: Mapping[str, Any]) -> Any:
    tag = const["t"]
    if tag == "nil":
        return NIL
    value = const["v"]
    if tag == "fn":
        return FnVal(value)
    if tag == "float":
        return float(value)
    if tag == "long":
        return int(value)
    return value


class _Frame:
    """One call frame."""

    __slots__ = ("function", "code", "consts", "locals", "stack", "ip", "last_ip")

    def __init__(
        self,
        function: Function,
        consts: list[Any],
        locals_slots: list[Any],
    ) -> None:
        self.function = function
        self.code = function.code
        self.consts = consts
        self.locals = locals_slots
        self.stack: list[Any] = []
        self.ip = 0
        self.last_ip = 0


class _LazyCell:
    """One-shot lazy initialization cell (Uninit / Initializing / Ready)."""

    __slots__ = ("lock", "event", "state", "value", "owner")

    UNINIT = 0
    INITIALIZING = 1
    READY = 2

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.event = threading.Event()
        self.state = _LazyCell.UNINIT
        self.value: Any = NIL
        self.owner: int | None = None


class VM:
    """Execute a Larkin program bundle.

    Args:
        bundle: dict produced by :func:`larkin.bytecode.program_bundle`.
        stdout: stream used by ``print``/``println`` (defaults to ``sys.stdout``).
        stderr: stream used by ``eprintln`` (defaults to ``sys.stderr``).

    ``max_call_depth`` may be lowered after construction (tests use this to
    exercise ``R0004`` cheaply).
    """

    MAX_CALL_DEPTH = MAX_CALL_DEPTH

    def __init__(
        self,
        bundle: Mapping[str, Any],
        *,
        stdout: Any = None,
        stderr: Any = None,
        argv: Sequence[str] | None = None,
        stdin: Any = None,
        debugger: Any = None,
        contract_mode: str | None = None,
    ) -> None:
        self.bundle = bundle
        entry = bundle.get("entry") if isinstance(bundle, Mapping) else None
        self.entry = entry if isinstance(entry, str) else ""
        entry_function = (
            bundle.get("entry_function") if isinstance(bundle, Mapping) else None
        )
        self.entry_function = (
            entry_function if isinstance(entry_function, str) and entry_function
            else "main"
        )
        self.functions: dict[str, Function] = validate_bundle(bundle)
        raw_globals = bundle.get("globals") if isinstance(bundle, Mapping) else None
        self._global_meta: list[dict[str, Any]] = [
            dict(entry) for entry in (raw_globals or []) if isinstance(entry, Mapping)
        ]
        raw_classes = bundle.get("classes") if isinstance(bundle, Mapping) else None
        self.classes: dict[str, dict[str, Any]] = {
            str(name): dict(layout)
            for name, layout in (raw_classes or {}).items()
            if isinstance(layout, Mapping)
        }
        self.globals: dict[str, Any] = {}
        self._lazy_cells: dict[str, _LazyCell] = {}
        self._globals_ready = False
        self._init_lock = threading.Lock()
        self._tls = threading.local()
        self.max_call_depth = self.MAX_CALL_DEPTH
        self._stdout = stdout if stdout is not None else sys.stdout
        self._stderr = stderr if stderr is not None else sys.stderr
        self._stdin = stdin if stdin is not None else sys.stdin
        self.argv: list[str] = [str(item) for item in (argv or [])]
        self.debugger = debugger
        self._files: dict[int, Any] = {}
        self._next_file = 1
        self._network_backend: Any = None
        self._network_lock = threading.Lock()
        self._threads_backend: Any = None
        # Re-entrant: the async runtime initialises the scheduler while
        # holding this lock.
        self._threads_lock = threading.RLock()
        self._scheduler_backend: Any = None
        self._async_backend: Any = None
        self._builtins: dict[str, Any] = {
            BUILTIN_PREFIX + name: getattr(self, "_builtin_" + name)
            for name in BUILTIN_ARITIES
        }
        from .contracts import LEVELS, contract_level

        self.contract_mode = (
            contract_mode if contract_mode in LEVELS else contract_level()
        )
        #: ``(label, span)`` for every violation seen in observe mode.
        self.contract_violations: list[tuple[str, Any]] = []

    # -- public API ----------------------------------------------------
    @property
    def stdout(self) -> Any:
        """Stream receiving ``print``/``println`` output."""
        return self._stdout

    @property
    def stderr(self) -> Any:
        """Stream receiving ``eprintln`` output."""
        return self._stderr

    def run(self) -> int:
        """Run the bundle's entry function; returns ``0`` on success."""
        name = f"{self.entry}::{self.entry_function}"
        function = self.functions.get(name)
        if function is None:
            raise BytecodeError(
                f"program entry function {name!r} is missing from the bundle"
            )
        self._ensure_globals()
        args: list[Any] = []
        if function.params == 1:
            args = [list(self.argv)]
        elif function.params != 0:
            raise BytecodeError(
                f"entry function {name!r} must take no arguments or one [Str]"
            )
        try:
            self._execute(function, args)
        finally:
            if self._network_backend is not None:
                self._network_backend.close_all()
        return 0

    def run_function(self, name: str, args: list[Any]) -> Any:
        """Run one function by qualified name (used by ``@test``/benchmarks)."""
        function = self.functions.get(name)
        if function is None:
            raise BytecodeError(f"unknown function {name!r} in program bundle")
        if len(args) != function.params:
            raise ValueError(
                f"function {name!r} takes {function.params} argument(s), "
                f"got {len(args)}"
            )
        self._ensure_globals()
        return self._execute(function, list(args))

    # -- globals / lazy initialization ---------------------------------
    def _ensure_globals(self) -> None:
        """Evaluate every non-lazy module-level global exactly once."""
        if self._globals_ready:
            return
        with self._init_lock:
            if self._globals_ready:
                return
            for entry in self._global_meta:
                if entry.get("lazy"):
                    continue
                name = entry.get("name")
                thunk = entry.get("thunk")
                if not isinstance(name, str) or not isinstance(thunk, str):
                    continue
                function = self.functions.get(thunk)
                if function is None:
                    raise BytecodeError(
                        f"global {name!r} has no init function {thunk!r}"
                    )
                self.globals[name] = self._execute(function, [])
            self._globals_ready = True

    def _lazy_stack(self) -> list[str]:
        stack = getattr(self._tls, "lazy_stack", None)
        if stack is None:
            stack = []
            self._tls.lazy_stack = stack
        return stack

    def _lazy_get(self, name: str, thunk: str) -> Any:
        """First access wins; concurrent first accesses run the thunk once."""
        cell = self._lazy_cells.get(name)
        if cell is None:
            cell = self._lazy_cells[name] = _LazyCell()
        while True:
            with cell.lock:
                if cell.state == _LazyCell.READY:
                    return cell.value
                if cell.state == _LazyCell.UNINIT:
                    cell.state = _LazyCell.INITIALIZING
                    cell.owner = threading.get_ident()
                    break
                if cell.owner == threading.get_ident():
                    chain = " -> ".join(self._lazy_stack() + [name])
                    raise LarkinRuntimeError("E0801", {"chain": chain})
                event = cell.event
            event.wait()
        stack = self._lazy_stack()
        stack.append(name)
        try:
            function = self.functions.get(thunk)
            if function is None:
                raise BytecodeError(
                    f"lazy global {name!r} has no thunk function {thunk!r}"
                )
            value = self._execute(function, [])
        except BaseException:
            with cell.lock:
                cell.state = _LazyCell.UNINIT
                cell.owner = None
                cell.event = threading.Event()
            raise
        finally:
            if stack and stack[-1] == name:
                stack.pop()
        with cell.lock:
            cell.value = value
            cell.state = _LazyCell.READY
            cell.owner = None
            cell.event.set()
        return value

    # -- execution -----------------------------------------------------
    def _make_frame(self, function: Function, args: list[Any]) -> _Frame:
        if len(args) != function.params:
            raise BytecodeError(
                f"function {function.name!r} takes {function.params} argument(s), "
                f"got {len(args)}"
            )
        slots = list(args)
        if len(slots) < function.locals:
            slots.extend([NIL] * (function.locals - len(slots)))
        consts = [_decode_const(const) for const in function.consts]
        return _Frame(function, consts, slots)

    def _pop(self, frame: _Frame) -> Any:
        stack = frame.stack
        if not stack:
            raise BytecodeError(
                f"function {frame.function.name!r}: operand stack underflow"
            )
        return stack.pop()

    def _pop_n(self, frame: _Frame, count: int) -> list[Any]:
        if count < 0:
            raise BytecodeError(f"negative operand count {count}")
        if count == 0:
            return []
        stack = frame.stack
        if len(stack) < count:
            raise BytecodeError(
                f"function {frame.function.name!r}: operand stack underflow"
            )
        values = stack[-count:]
        del stack[-count:]
        return values

    def _attach_trace(
        self, error: LarkinRuntimeError, call_stack: list[_Frame], ip: int
    ) -> None:
        if error.trace:
            return
        caller = call_stack[-1]
        error.span = caller.function.span_at(ip)
        error.trace = [
            RuntimeTraceFrame(frame.function.name, frame.function.span_at(frame.last_ip))
            for frame in reversed(call_stack)
        ]

    def _push_frame(
        self, call_stack: list[_Frame], function: Function, args: list[Any]
    ) -> None:
        if len(call_stack) >= self.max_call_depth:
            raise LarkinRuntimeError("R0004", {"limit": self.max_call_depth})
        call_stack.append(self._make_frame(function, args))

    def _call_named(
        self, call_stack: list[_Frame], target: str, argc: int
    ) -> None:
        frame = call_stack[-1]
        args = self._pop_n(frame, argc)
        builtin = self._builtins.get(target)
        if builtin is not None:
            self._check_builtin_arity(target, len(args))
            frame.stack.append(builtin(args))
            return
        function = self.functions.get(target)
        if function is None:
            raise BytecodeError(
                f"function {frame.function.name!r}: call to unknown function {target!r}"
            )
        if function.params != len(args):
            raise BytecodeError(
                f"function {frame.function.name!r}: {target!r} takes "
                f"{function.params} argument(s), got {len(args)}"
            )
        self._push_frame(call_stack, function, args)

    def _make_closure(self, frame: _Frame, name: str, count: int) -> None:
        """Build a FnVal/ClosureVal from ``count`` captured values on the stack."""
        captured = self._pop_n(frame, count)
        frame.stack.append(FnVal(name) if count == 0 else ClosureVal(name, captured))

    def _call_value(self, call_stack: list[_Frame], argc: int) -> None:
        frame = call_stack[-1]
        args = self._pop_n(frame, argc)
        callee = self._pop(frame)
        if isinstance(callee, ClosureVal):
            args = list(callee.captured) + args
            name = callee.name
        elif isinstance(callee, FnVal):
            name = callee.name
        else:
            raise _data_type_error("call", callee)
        builtin = self._builtins.get(name)
        if builtin is not None:
            self._check_builtin_arity(callee.name, len(args))
            frame.stack.append(builtin(args))
            return
        function = self.functions.get(name)
        if function is None:
            raise BytecodeError(
                f"function {frame.function.name!r}: call to unknown function "
                f"{name!r}"
            )
        if function.params != len(args):
            raise BytecodeError(
                f"function {frame.function.name!r}: {name!r} takes "
                f"{function.params} argument(s), got {len(args)}"
            )
        self._push_frame(call_stack, function, args)

    def _check_builtin_arity(self, target: str, argc: int) -> None:
        short = target[len(BUILTIN_PREFIX):]
        arity = BUILTIN_ARITIES.get(short)
        if arity is None:
            raise BytecodeError(f"unknown builtin {target!r}")
        low, high = arity
        if not low <= argc <= high:
            raise BytecodeError(
                f"builtin {target!r} takes {low}..{high} argument(s), got {argc}"
            )

    def _iter_next(self, frame: _Frame, target: int) -> None:
        stack = frame.stack
        if not stack:
            raise BytecodeError(
                f"function {frame.function.name!r}: operand stack underflow"
            )
        iterator = stack[-1]
        if not isinstance(iterator, IteratorVal):
            raise _data_type_error("iterate", iterator)
        if iterator.kind == "range":
            range_value = iterator.seq
            if iterator.index < range_value.end:
                stack.append(iterator.index)
                iterator.index += 1
            else:
                stack.pop()
                frame.ip = target
            return
        sequence = iterator.seq
        if iterator.index < len(sequence):
            element = sequence[iterator.index]
            iterator.index += 1
            if iterator.kind == "str":
                element = ord(element)
            stack.append(element)
            return
        stack.pop()
        frame.ip = target

    def _dispatch_exception(self, frame: _Frame, error: BaseException) -> bool:
        """Deliver ``error`` to the innermost handler covering the last ip.

        Returns ``True`` when a handler was entered (the frame ip and stack are
        updated); ``False`` when the exception must propagate to the caller.
        """
        if isinstance(error, LarkinThrown):
            value: Any = error.error
        else:
            assert isinstance(error, LarkinRuntimeError)
            value = ErrorVal(
                "R",
                error.code,
                error.message or str(error),
            )
        handlers = getattr(frame.function, "handlers", None) or []
        ip = frame.last_ip
        for start, end, target, depth in handlers:
            if start <= ip < end:
                del frame.stack[depth:]
                frame.stack.append(value)
                frame.ip = target
                return True
        return False

    def _matches_type(self, value: Any, descriptor: Any) -> bool:
        """Runtime type test used by ``is`` / ``as?`` (v0.2.3)."""
        if not isinstance(descriptor, list) or not descriptor:
            raise BytecodeError(f"invalid type descriptor {descriptor!r}")
        kind = descriptor[0]
        if kind == "any":
            return True
        if kind == "int":
            # Int, Char and Long share the Python-int runtime representation.
            return type(value) is int
        if kind == "float":
            return type(value) is float
        if kind == "bool":
            return type(value) is bool
        if kind == "str":
            return type(value) is str
        if kind == "error":
            return isinstance(value, ErrorVal)
        if kind == "optional":
            if value is NIL:
                return True
            inner = descriptor[1] if len(descriptor) > 1 else ["any"]
            return self._matches_type(value, inner)
        if kind == "array":
            if type(value) is not list:
                return False
            inner = descriptor[1] if len(descriptor) > 1 else ["any"]
            return all(self._matches_type(item, inner) for item in value)
        if kind == "tuple":
            if type(value) is not tuple:
                return False
            items = descriptor[1] if len(descriptor) > 1 else []
            if len(value) != len(items):
                return False
            return all(
                self._matches_type(item, desc)
                for item, desc in zip(value, items)
            )
        if kind in ("class", "struct", "enum"):
            target = descriptor[1] if len(descriptor) > 1 else ""
            if not isinstance(target, str) or not target:
                raise BytecodeError(f"invalid type descriptor {descriptor!r}")
            if kind == "class":
                if type(value) is not ClassVal:
                    return False
                current = value.type_name
                seen: set[str] = set()
                while current and current not in seen:
                    if current == target:
                        return True
                    seen.add(current)
                    layout = self.classes.get(current)
                    if not layout:
                        break
                    current = layout.get("base") or ""
                return False
            if kind == "struct":
                return type(value) is StructVal and value.type_name == target
            return type(value) is EnumVal and value.type_name == target
        raise BytecodeError(f"invalid type descriptor {descriptor!r}")

    def _execute(self, function: Function, args: list[Any]) -> Any:
        call_stack = [self._make_frame(function, args)]
        while True:
            frame = call_stack[-1]
            code = frame.code
            ip = frame.ip
            if ip < 0 or ip >= len(code):
                raise BytecodeError(
                    f"function {function.name!r} ran past the end of its code"
                )
            instruction = code[ip]
            op = instruction[0]
            frame.last_ip = ip
            frame.ip = ip + 1
            if self.debugger is not None and not getattr(
                self._tls, "worker_thread", False
            ):
                self.debugger.tick(self, call_stack, frame, ip)
            stack = frame.stack
            try:
                if op == OP_CONST:
                    stack.append(frame.consts[instruction[1]])
                elif op == OP_NIL:
                    stack.append(NIL)
                elif op == OP_POP:
                    self._pop(frame)
                elif op == OP_DUP:
                    if not stack:
                        raise BytecodeError(
                            f"function {frame.function.name!r}: "
                            "DUP on an empty operand stack"
                        )
                    stack.append(stack[-1])
                elif op == OP_SWAP:
                    if len(stack) < 2:
                        raise BytecodeError(
                            f"function {frame.function.name!r}: "
                            "SWAP needs two operands"
                        )
                    stack[-1], stack[-2] = stack[-2], stack[-1]
                elif op == OP_LOAD_LOCAL:
                    stack.append(frame.locals[instruction[1]])
                elif op == OP_STORE_LOCAL:
                    frame.locals[instruction[1]] = self._pop(frame)
                elif op == OP_MAKE_ARRAY:
                    stack.append(self._pop_n(frame, instruction[1]))
                elif op == OP_INDEX:
                    index_value = self._pop(frame)
                    obj = self._pop(frame)
                    stack.append(_index(obj, index_value))
                elif op == OP_INDEX_SET:
                    value = self._pop(frame)
                    index_value = self._pop(frame)
                    obj = self._pop(frame)
                    _index_set(obj, index_value, value)
                elif op == OP_SLICE:
                    flags = instruction[1]
                    end = self._pop(frame) if flags & 2 else None
                    start = self._pop(frame) if flags & 1 else None
                    obj = self._pop(frame)
                    stack.append(_slice(obj, start, end))
                elif op == OP_MAKE_TUPLE:
                    stack.append(tuple(self._pop_n(frame, instruction[1])))
                elif op == OP_TUPLE_GET:
                    obj = self._pop(frame)
                    index_value = instruction[1]
                    if not isinstance(obj, tuple):
                        raise _data_type_error("tuple index", obj)
                    if not 0 <= index_value < len(obj):
                        raise _bounds_error(index_value, len(obj))
                    stack.append(obj[index_value])
                elif op == OP_MAKE_STRUCT:
                    fields = self._pop_n(frame, instruction[2])
                    stack.append(StructVal(instruction[1], fields))
                elif op == OP_FIELD_GET:
                    obj = self._pop(frame)
                    if not isinstance(obj, (StructVal, ClassVal)):
                        raise _data_type_error("field access", obj)
                    index_value = instruction[1]
                    if not 0 <= index_value < len(obj.fields):
                        raise _bounds_error(index_value, len(obj.fields))
                    stack.append(obj.fields[index_value])
                elif op == OP_FIELD_SET:
                    value = self._pop(frame)
                    obj = self._pop(frame)
                    if not isinstance(obj, (StructVal, ClassVal)):
                        raise _data_type_error("field assignment", obj, value)
                    index_value = instruction[1]
                    if not 0 <= index_value < len(obj.fields):
                        raise _bounds_error(index_value, len(obj.fields))
                    obj.fields[index_value] = value
                elif op == OP_GLOBAL_GET:
                    stack.append(self.globals.get(instruction[1], NIL))
                elif op == OP_GLOBAL_SET:
                    value = self._pop(frame)
                    self.globals[instruction[1]] = value
                elif op == OP_LAZY_GET:
                    stack.append(self._lazy_get(instruction[1], instruction[2]))
                elif op == OP_MAKE_ENUM:
                    payload = self._pop_n(frame, instruction[3])
                    stack.append(EnumVal(instruction[1], instruction[2], payload))
                elif op == OP_ENUM_TAG:
                    obj = self._pop(frame)
                    if not isinstance(obj, EnumVal):
                        raise _data_type_error("enum tag", obj)
                    stack.append(obj.tag)
                elif op == OP_ENUM_GET:
                    obj = self._pop(frame)
                    if not isinstance(obj, EnumVal):
                        raise _data_type_error("enum payload", obj)
                    index_value = instruction[1]
                    if not 0 <= index_value < len(obj.payload):
                        raise _bounds_error(index_value, len(obj.payload))
                    stack.append(obj.payload[index_value])
                elif op == OP_CALL:
                    self._call_named(call_stack, instruction[1], instruction[2])
                elif op == OP_CALL_VALUE:
                    self._call_value(call_stack, instruction[1])
                elif op == OP_MAKE_CLOSURE:
                    self._make_closure(frame, instruction[1], instruction[2])
                elif op == OP_RETURN:
                    value = self._pop(frame)
                    call_stack.pop()
                    if not call_stack:
                        return value
                    call_stack[-1].stack.append(value)
                elif op == OP_HALT:
                    return NIL
                elif op == OP_JUMP:
                    frame.ip = instruction[1]
                elif op == OP_JUMP_IF_FALSE:
                    value = self._pop(frame)
                    if type(value) is not bool:
                        raise _data_type_error("condition", value)
                    if not value:
                        frame.ip = instruction[1]
                elif op == OP_JUMP_IF_TRUE:
                    value = self._pop(frame)
                    if type(value) is not bool:
                        raise _data_type_error("condition", value)
                    if value:
                        frame.ip = instruction[1]
                elif op == OP_ADD:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_add(left, right))
                elif op == OP_SUB:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_sub(left, right))
                elif op == OP_MUL:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_mul(left, right))
                elif op == OP_DIV:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_div(left, right))
                elif op == OP_MOD:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_mod(left, right))
                elif op == OP_POW:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_pow(left, right))
                elif op == OP_NEG:
                    stack.append(_neg(self._pop(frame)))
                elif op == OP_NOT:
                    stack.append(_not(self._pop(frame)))
                elif op == OP_BITNOT:
                    stack.append(_bitnot(self._pop(frame)))
                elif op == OP_EQ:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_equals(left, right))
                elif op == OP_NE:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(not _equals(left, right))
                elif op == OP_LT:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_compare(left, right, "<") < 0)
                elif op == OP_LE:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_compare(left, right, "<=") <= 0)
                elif op == OP_GT:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_compare(left, right, ">") > 0)
                elif op == OP_GE:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_compare(left, right, ">=") >= 0)
                elif op == OP_BITAND:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_bit_binary("&", left, right))
                elif op == OP_BITOR:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_bit_binary("|", left, right))
                elif op == OP_BITXOR:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_bit_binary("^", left, right))
                elif op == OP_SHL:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_shift("<<", left, right))
                elif op == OP_SHR:
                    right = self._pop(frame)
                    left = self._pop(frame)
                    stack.append(_shift(">>", left, right))
                elif op == OP_CAST:
                    stack.append(_cast(instruction[1], self._pop(frame)))
                elif op == OP_TYPE_IS:
                    stack.append(
                        self._matches_type(self._pop(frame), instruction[1])
                    )
                elif op == OP_SAFE_CAST:
                    value = self._pop(frame)
                    stack.append(
                        value
                        if self._matches_type(value, instruction[1])
                        else NIL
                    )
                elif op == OP_UNWRAP:
                    value = self._pop(frame)
                    if value is NIL:
                        raise LarkinRuntimeError("R0001")
                    stack.append(value)
                elif op == OP_ITER_NEW:
                    stack.append(_iter_new(self._pop(frame)))
                elif op == OP_ITER_NEXT:
                    self._iter_next(frame, instruction[1])
                elif op == OP_MAKE_RANGE:
                    end = self._pop(frame)
                    start = self._pop(frame)
                    if type(start) is not int or type(end) is not int:
                        raise _data_type_error("make range", start, end)
                    stack.append(RangeVal(start, end))
                elif op == OP_JUMP_IF_NOT_NIL:
                    value = self._pop(frame)
                    if value is NIL:
                        frame.ip = instruction[1]
                elif op == OP_ADDR_LOCAL:
                    stack.append(PtrVal("local", frame, instruction[1]))
                elif op == OP_ADDR_GLOBAL:
                    stack.append(PtrVal("global", self.globals, instruction[1]))
                elif op == OP_ADDR_FIELD:
                    obj = self._pop(frame)
                    if not isinstance(obj, (ClassVal, StructVal)):
                        raise _data_type_error("address of field", obj)
                    index_value = instruction[1]
                    if not 0 <= index_value < len(obj.fields):
                        raise _bounds_error(index_value, len(obj.fields))
                    stack.append(PtrVal("field", obj, index_value))
                elif op == OP_LOAD_PTR:
                    pointer = self._pop(frame)
                    if not isinstance(pointer, PtrVal):
                        raise _data_type_error("dereference", pointer)
                    if pointer.kind == "local":
                        stack.append(pointer.owner.locals[pointer.key])
                    elif pointer.kind == "global":
                        stack.append(pointer.owner.get(pointer.key, NIL))
                    elif pointer.kind == "field":
                        stack.append(pointer.owner.fields[pointer.key])
                    else:
                        block = self._memory_block(pointer)
                        if not block:
                            raise LarkinRuntimeError(
                                "R0011", {"msg": "dereference of an empty block"}
                            )
                        stack.append(block[0])
                elif op == OP_STORE_PTR:
                    value = self._pop(frame)
                    pointer = self._pop(frame)
                    if not isinstance(pointer, PtrVal):
                        raise _data_type_error("dereference assignment", pointer, value)
                    if pointer.kind == "local":
                        pointer.owner.locals[pointer.key] = value
                    elif pointer.kind == "global":
                        pointer.owner[pointer.key] = value
                    elif pointer.kind == "field":
                        pointer.owner.fields[pointer.key] = value
                    else:
                        block = self._memory_block(pointer)
                        if not block:
                            raise LarkinRuntimeError(
                                "R0011", {"msg": "write to an empty block"}
                            )
                        if type(value) is not int or not 0 <= value <= 255:
                            raise LarkinRuntimeError(
                                "R0008", {"msg": "memory values must be bytes"}
                            )
                        block[0] = value
                elif op == OP_NEW_CLASS:
                    class_name = instruction[1]
                    layout = self.classes.get(class_name)
                    if layout is None:
                        raise BytecodeError(f"unknown class {class_name!r}")
                    fields = [NIL] * len(layout.get("fields") or [])
                    stack.append(ClassVal(class_name, fields))
                elif op == OP_CALL_METHOD:
                    args = self._pop_n(frame, instruction[2])
                    receiver = self._pop(frame)
                    if not isinstance(receiver, ClassVal):
                        raise _data_type_error("method call", receiver)
                    target = self._resolve_method(receiver, instruction[1])
                    function = self.functions.get(target)
                    if function is None:
                        raise BytecodeError(
                            f"method {receiver.type_name}::{instruction[1]} "
                            f"resolves to missing function {target!r}"
                        )
                    if function.params != len(args) + 1:
                        raise BytecodeError(
                            f"method {target!r} takes {function.params} argument(s), "
                            f"got {len(args) + 1}"
                        )
                    self._push_frame(call_stack, function, [receiver, *args])
                elif op in (
                    OP_LADD, OP_LSUB, OP_LMUL, OP_LDIV, OP_LMOD, OP_LPOW,
                    OP_LBITAND, OP_LBITOR, OP_LBITXOR, OP_LSHL, OP_LSHR,
                ):
                    right = self._pop(frame)
                    left = self._pop(frame)
                    if type(left) is not int or type(right) is not int:
                        raise _data_type_error(bytecode.OPCODE_NAMES[op], left, right)
                    if op == OP_LADD:
                        stack.append(left + right)
                    elif op == OP_LSUB:
                        stack.append(left - right)
                    elif op == OP_LMUL:
                        stack.append(left * right)
                    elif op == OP_LDIV:
                        if right == 0:
                            raise LarkinRuntimeError("R0003", {"op": "division"})
                        quotient = abs(left) // abs(right)
                        if (left < 0) != (right < 0):
                            quotient = -quotient
                        stack.append(quotient)
                    elif op == OP_LMOD:
                        if right == 0:
                            raise LarkinRuntimeError("R0003", {"op": "modulo"})
                        quotient = abs(left) // abs(right)
                        if (left < 0) != (right < 0):
                            quotient = -quotient
                        stack.append(left - right * quotient)
                    elif op == OP_LPOW:
                        if right < 0:
                            raise LarkinRuntimeError("R0008", {"msg": "negative exponent"})
                        if right > 1_000_000:
                            raise LarkinRuntimeError("R0008", {"msg": "exponent too large"})
                        stack.append(left ** right)
                    elif op == OP_LBITAND:
                        stack.append(left & right)
                    elif op == OP_LBITOR:
                        stack.append(left | right)
                    elif op == OP_LBITXOR:
                        stack.append(left ^ right)
                    elif op == OP_LSHL:
                        if right < 0 or right > 1_000_000:
                            raise LarkinRuntimeError("R0008", {"msg": "invalid shift count"})
                        stack.append(left << right)
                    elif op == OP_LSHR:
                        if right < 0 or right > 1_000_000:
                            raise LarkinRuntimeError("R0008", {"msg": "invalid shift count"})
                        stack.append(left >> right)
                elif op == OP_LNEG:
                    value = self._pop(frame)
                    if type(value) is not int:
                        raise _data_type_error("negative long", value)
                    stack.append(-value)
                elif op == OP_LBITNOT:
                    value = self._pop(frame)
                    if type(value) is not int:
                        raise _data_type_error("bitwise not", value)
                    stack.append(~value)
                elif op == OP_ASSERT:
                    value = self._pop(frame)
                    label = str(instruction[1])
                    if type(value) is not bool:
                        raise _data_type_error("assert", value)
                    if not value:
                        if self.contract_mode == "observe":
                            self.contract_violations.append(
                                (label, frame.function.span_at(ip))
                            )
                        elif self.contract_mode == "enforce":
                            raise LarkinRuntimeError(
                                "R0018",
                                {"kind": label.split(":", 1)[0], "label": label},
                                span=frame.function.span_at(ip),
                            )
                elif op == OP_RAISE:
                    value = self._pop(frame)
                    if not isinstance(value, ErrorVal):
                        raise _data_type_error("raise", value)
                    raise LarkinThrown(value, frame.function.span_at(ip))
                elif op == OP_ERROR_KIND:
                    value = self._pop(frame)
                    if not isinstance(value, ErrorVal):
                        raise _data_type_error("error kind", value)
                    stack.append(value.kind)
                elif op == OP_ERROR_CODE:
                    value = self._pop(frame)
                    if not isinstance(value, ErrorVal):
                        raise _data_type_error("error code", value)
                    stack.append(value.code)
                elif op == OP_ERROR_FIELD:
                    value = self._pop(frame)
                    if not isinstance(value, ErrorVal):
                        raise _data_type_error("error field", value)
                    name = instruction[1]
                    if name == "kind":
                        stack.append(value.kind)
                    elif name == "code":
                        stack.append(value.code)
                    elif name == "message":
                        stack.append(value.message)
                    else:  # pragma: no cover - codegen only emits valid names
                        raise BytecodeError(f"unknown error field {name!r}")
                else:  # pragma: no cover - validation rejects unknown opcodes
                    raise BytecodeError(f"unhandled opcode {op!r}")
            except (LarkinRuntimeError, LarkinThrown) as error:
                frames = list(call_stack)
                caught = False
                while True:
                    if self._dispatch_exception(frame, error):
                        caught = True
                        break
                    if len(call_stack) > 1:
                        call_stack.pop()
                        frame = call_stack[-1]
                        continue
                    break
                if caught:
                    continue
                if isinstance(error, LarkinRuntimeError):
                    self._attach_trace(error, frames, ip)
                else:
                    error.trace = [
                        RuntimeTraceFrame(
                            item.function.name,
                            item.function.span_at(item.last_ip),
                        )
                        for item in reversed(frames)
                    ]
                    error.span = error.span or frames[-1].function.span_at(
                        frames[-1].last_ip
                    )
                raise

    # -- builtins ------------------------------------------------------
    def _write(self, stream: Any, value: Any, newline: bool) -> None:
        stream.write(_display(value))
        if newline:
            stream.write("\n")
        flush = getattr(stream, "flush", None)
        if flush is not None:
            flush()

    def _builtin_print(self, args: list[Any]) -> Any:
        self._write(self._stdout, args[0], newline=False)
        return NIL

    def _builtin_println(self, args: list[Any]) -> Any:
        self._write(self._stdout, args[0], newline=True)
        return NIL

    def _builtin_eprintln(self, args: list[Any]) -> Any:
        self._write(self._stderr, args[0], newline=True)
        return NIL

    def _builtin_input(self, args: list[Any]) -> Any:
        if args:
            prompt = args[0]
            if type(prompt) is not str:
                raise _data_type_error("input", prompt)
            self._stdout.write(prompt)
            flush = getattr(self._stdout, "flush", None)
            if flush is not None:
                flush()
        line = self._stdin.readline()
        if line == "":
            return ""
        return line.rstrip("\r\n")

    def _builtin__py_import(self, args: list[Any]) -> Any:
        name = args[0]
        if type(name) is not str:
            raise _data_type_error("_py_import", name)
        try:
            module = _importlib.import_module(name)
        except Exception as error:  # noqa: BLE001 - bridge boundary
            raise _py_error(f"import {name!r}", error) from None
        return PyVal(module, name)

    def _builtin__py_call(self, args: list[Any]) -> Any:
        target, name, arguments = args
        if type(name) is not str:
            raise _data_type_error("_py_call", name)
        if not isinstance(arguments, list):
            raise _data_type_error("_py_call", arguments)
        module = _larkin_to_py(target)
        try:
            function = getattr(module, name)
            result = function(*[_larkin_to_py(item) for item in arguments])
        except Exception as error:  # noqa: BLE001 - bridge boundary
            raise _py_error(f"call {name!r}", error) from None
        return _py_to_larkin(result)

    def _builtin__py_call_value(self, args: list[Any]) -> Any:
        function, arguments = args
        if not isinstance(arguments, list):
            raise _data_type_error("_py_call_value", arguments)
        callable_value = _larkin_to_py(function)
        if not callable(callable_value):
            raise LarkinRuntimeError(
                "R0016", {"msg": f"{type(callable_value).__name__} is not callable"}
            )
        try:
            result = callable_value(
                *[_larkin_to_py(item) for item in arguments]
            )
        except Exception as error:  # noqa: BLE001 - bridge boundary
            raise _py_error("call", error) from None
        return _py_to_larkin(result)

    def _builtin__py_getattr(self, args: list[Any]) -> Any:
        target, name = args
        if type(name) is not str:
            raise _data_type_error("_py_getattr", name)
        try:
            return _py_to_larkin(getattr(_larkin_to_py(target), name))
        except Exception as error:  # noqa: BLE001
            raise _py_error(f"getattr {name!r}", error) from None

    def _builtin__py_setattr(self, args: list[Any]) -> Any:
        target, name, value = args
        if type(name) is not str:
            raise _data_type_error("_py_setattr", name)
        try:
            setattr(_larkin_to_py(target), name, _larkin_to_py(value))
        except Exception as error:  # noqa: BLE001
            raise _py_error(f"setattr {name!r}", error) from None
        return NIL

    def _builtin__py_eval(self, args: list[Any]) -> Any:
        code = args[0]
        if type(code) is not str:
            raise _data_type_error("_py_eval", code)
        try:
            return _py_to_larkin(
                eval(code, {"__builtins__": _py_builtins.__dict__})
            )
        except Exception as error:  # noqa: BLE001
            raise _py_error("eval", error) from None

    def _builtin__py_exec(self, args: list[Any]) -> Any:
        code = args[0]
        if type(code) is not str:
            raise _data_type_error("_py_exec", code)
        try:
            exec(code, {"__builtins__": _py_builtins.__dict__})
        except Exception as error:  # noqa: BLE001
            raise _py_error("exec", error) from None
        return NIL

    def _builtin__py_to_str(self, args: list[Any]) -> Any:
        try:
            return str(_larkin_to_py(args[0]))
        except Exception as error:  # noqa: BLE001
            raise _py_error("to_str", error) from None

    def _builtin__py_to_int(self, args: list[Any]) -> Any:
        try:
            return int(_larkin_to_py(args[0]))
        except Exception as error:  # noqa: BLE001
            raise _py_error("to_int", error) from None

    def _builtin__py_to_float(self, args: list[Any]) -> Any:
        try:
            return float(_larkin_to_py(args[0]))
        except Exception as error:  # noqa: BLE001
            raise _py_error("to_float", error) from None

    def _builtin__py_to_bool(self, args: list[Any]) -> Any:
        try:
            return bool(_larkin_to_py(args[0]))
        except Exception as error:  # noqa: BLE001
            raise _py_error("to_bool", error) from None

    def _builtin__py_is_none(self, args: list[Any]) -> Any:
        return _larkin_to_py(args[0]) is None

    def _builtin__py_type(self, args: list[Any]) -> Any:
        return type(_larkin_to_py(args[0])).__name__

    def _builtin_len(self, args: list[Any]) -> Any:
        value = args[0]
        if isinstance(value, (str, list)):
            return len(value)
        raise _data_type_error("len", value)

    def _builtin_push(self, args: list[Any]) -> Any:
        array = args[0]
        if not isinstance(array, list):
            raise _data_type_error("push", array)
        array.append(args[1])
        return NIL

    def _builtin_panic(self, args: list[Any]) -> Any:
        message = args[0]
        if type(message) is not str:
            raise _data_type_error("panic", message)
        raise LarkinRuntimeError("R0006", {"msg": message})

    def _builtin_assert(self, args: list[Any]) -> Any:
        condition = args[0]
        if type(condition) is not bool:
            raise _data_type_error("assert", condition)
        if condition:
            return NIL
        message = "assertion failed"
        if len(args) == 2:
            if type(args[1]) is not str:
                raise _data_type_error("assert", args[1])
            message = args[1]
        raise LarkinRuntimeError("R0005", {"msg": message})

    def _builtin_str(self, args: list[Any]) -> Any:
        return _display(args[0])

    def _builtin_int(self, args: list[Any]) -> Any:
        value = args[0]
        if type(value) is int:
            return _wrap_int(value)
        if type(value) is float:
            if math.isnan(value) or math.isinf(value):
                raise LarkinRuntimeError(
                    "R0008",
                    _type_error_args(
                        "int",
                        _type_name(value),
                        "cannot convert a non-finite Float to Int",
                    ),
                )
            return _wrap_int(int(value))
        raise _data_type_error("int", value)

    def _call_object_method(self, obj: Any, name: str, args: list[Any]) -> Any:
        if isinstance(obj, ClassVal):
            return self._invoke_method(obj, name, args)
        method = getattr(obj, name, None)
        if callable(method):
            return method(*args)
        raise _data_type_error(name, obj)

    def _resolve_method(self, obj: ClassVal, name: str) -> str:
        class_name = obj.type_name
        seen: set[str] = set()
        while class_name and class_name not in seen:
            seen.add(class_name)
            layout = self.classes.get(class_name)
            if layout is None:
                break
            methods = layout.get("methods") or {}
            if name in methods:
                return str(methods[name])
            class_name = layout.get("base") or ""
        raise LarkinRuntimeError(
            "R0008",
            _type_error_args(
                "method", f"Class({obj.type_name})", f"missing method {name!r}"
            ),
        )

    def _invoke_method(self, obj: ClassVal, name: str, args: list[Any]) -> Any:
        target = self._resolve_method(obj, name)
        function = self.functions.get(target)
        if function is None:
            raise BytecodeError(f"missing method function {target!r}")
        return self._execute(function, [obj, *args])

    def _builtin___with_enter(self, args: list[Any]) -> Any:
        return self._call_object_method(args[0], "enter", [])

    def _builtin___with_exit(self, args: list[Any]) -> Any:
        self._call_object_method(args[0], "exit", [])
        return NIL

    def _memory_block(self, pointer: PtrVal) -> Any:
        if pointer.kind != "block" or pointer.block is None or pointer.freed:
            raise LarkinRuntimeError("R0011", {"msg": "invalid memory block"})
        return pointer.block

    def _builtin_mem_alloc(self, args: list[Any]) -> Any:
        size = args[0]
        if type(size) is not int or size < 0:
            raise LarkinRuntimeError("R0011", {"msg": "invalid allocation size"})
        if size > 16 * 1024 * 1024:
            raise LarkinRuntimeError("R0011", {"msg": "allocation too large"})
        return PtrVal("block", None, None, bytearray(size))

    def _builtin_mem_free(self, args: list[Any]) -> Any:
        pointer = args[0]
        if not isinstance(pointer, PtrVal) or pointer.kind != "block":
            raise LarkinRuntimeError("R0011", {"msg": "not a memory block"})
        if pointer.freed:
            raise LarkinRuntimeError("R0011", {"msg": "double free"})
        pointer.freed = True
        pointer.block = None
        return NIL

    def _builtin_mem_read(self, args: list[Any]) -> Any:
        pointer, offset = args
        if not isinstance(pointer, PtrVal):
            raise LarkinRuntimeError("R0011", {"msg": "not a memory block"})
        block = self._memory_block(pointer)
        if type(offset) is not int or not 0 <= offset < len(block):
            raise LarkinRuntimeError("R0011", {"msg": "memory offset out of bounds"})
        return block[offset]

    def _builtin_mem_write(self, args: list[Any]) -> Any:
        pointer, offset, value = args
        if not isinstance(pointer, PtrVal):
            raise LarkinRuntimeError("R0011", {"msg": "not a memory block"})
        block = self._memory_block(pointer)
        if type(offset) is not int or not 0 <= offset < len(block):
            raise LarkinRuntimeError("R0011", {"msg": "memory offset out of bounds"})
        if type(value) is not int or not 0 <= value <= 255:
            raise LarkinRuntimeError("R0008", {"msg": "memory values must be bytes"})
        block[offset] = value
        return NIL

    def _builtin_mem_len(self, args: list[Any]) -> Any:
        pointer = args[0]
        if not isinstance(pointer, PtrVal):
            raise LarkinRuntimeError("R0011", {"msg": "not a memory block"})
        return len(self._memory_block(pointer))

    def _builtin__fs_open(self, args: list[Any]) -> Any:
        path, mode = args
        if type(path) is not str or type(mode) is not str:
            raise _data_type_error("_fs_open", path, mode)
        handle = self._next_file
        self._next_file += 1
        try:
            stream = open(path, mode, encoding="utf-8")
        except OSError as error:
            raise LarkinRuntimeError("R0012", {"msg": str(error)}) from None
        self._files[handle] = stream
        return handle

    def _builtin__fs_read(self, args: list[Any]) -> Any:
        handle = args[0]
        stream = self._files.get(handle) if type(handle) is int else None
        if stream is None:
            raise LarkinRuntimeError("R0012", {"msg": "invalid file handle"})
        return stream.read()

    def _builtin__fs_readline(self, args: list[Any]) -> Any:
        handle = args[0]
        stream = self._files.get(handle) if type(handle) is int else None
        if stream is None:
            raise LarkinRuntimeError("R0012", {"msg": "invalid file handle"})
        return stream.readline()

    def _builtin__fs_write(self, args: list[Any]) -> Any:
        handle, text = args
        stream = self._files.get(handle) if type(handle) is int else None
        if stream is None or type(text) is not str:
            raise LarkinRuntimeError("R0012", {"msg": "invalid file handle"})
        stream.write(text)
        stream.flush()
        return NIL

    def _builtin__fs_close(self, args: list[Any]) -> Any:
        handle = args[0]
        stream = self._files.pop(handle, None) if type(handle) is int else None
        if stream is not None:
            stream.close()
        return NIL

    def _builtin__fs_exists(self, args: list[Any]) -> Any:
        return _os.path.exists(args[0])

    def _builtin__fs_remove(self, args: list[Any]) -> Any:
        try:
            _os.remove(args[0])
        except OSError as error:
            raise LarkinRuntimeError("R0012", {"msg": str(error)}) from None
        return NIL

    def _builtin__fs_listdir(self, args: list[Any]) -> Any:
        try:
            return sorted(_os.listdir(args[0]))
        except OSError as error:
            raise LarkinRuntimeError("R0012", {"msg": str(error)}) from None

    def _builtin__fs_mkdir(self, args: list[Any]) -> Any:
        try:
            _os.makedirs(args[0], exist_ok=True)
        except OSError as error:
            raise LarkinRuntimeError("R0012", {"msg": str(error)}) from None
        return NIL

    def _builtin__env(self, args: list[Any]) -> Any:
        return _os.environ.get(str(args[0]), "")

    def _builtin__setenv(self, args: list[Any]) -> Any:
        _os.environ[str(args[0])] = str(args[1])
        return NIL

    def _builtin__cwd(self, args: list[Any]) -> Any:
        return _os.getcwd()

    def _builtin__chdir(self, args: list[Any]) -> Any:
        try:
            _os.chdir(args[0])
        except OSError as error:
            raise LarkinRuntimeError("R0012", {"msg": str(error)}) from None
        return NIL

    def _builtin__argv(self, args: list[Any]) -> Any:
        return list(self.argv)

    def _builtin__exit(self, args: list[Any]) -> Any:
        code = args[0]
        if type(code) is not int:
            raise _data_type_error("_exit", code)
        raise SystemExit(code)

    def _builtin__http(self, args: list[Any]) -> Any:
        url, method, headers_text, body = args
        if type(url) is not str or type(method) is not str:
            raise _data_type_error("_http", url, method)
        try:
            return self._network().http_request(
                method, url, headers_text, body if type(body) is str else None
            )
        except Exception as error:  # noqa: BLE001 - network failures become R0013
            raise LarkinRuntimeError("R0013", {"msg": str(error)}) from None

    def _builtin__http_timeout(self, args: list[Any]) -> Any:
        url, method, headers_text, body, timeout_ms = args
        if type(url) is not str or type(method) is not str:
            raise _data_type_error("_http_timeout", url, method)
        if type(timeout_ms) is not int or timeout_ms <= 0:
            raise _data_type_error("_http_timeout", timeout_ms)
        try:
            return self._network().http_request(
                method,
                url,
                headers_text,
                body if type(body) is str else None,
                timeout_ms / 1000,
            )
        except Exception as error:  # noqa: BLE001
            raise LarkinRuntimeError("R0013", {"msg": str(error)}) from None

    def _builtin__http_bytes(self, args: list[Any]) -> Any:
        url, method, headers_text, body_b64, timeout_ms = args
        if type(url) is not str or type(method) is not str:
            raise _data_type_error("_http_bytes", url, method)
        if type(timeout_ms) is not int or timeout_ms <= 0:
            raise _data_type_error("_http_bytes", timeout_ms)
        try:
            return self._network().http_request(
                method,
                url,
                headers_text,
                body_b64 if type(body_b64) is str else None,
                timeout_ms / 1000,
                binary=True,
            )
        except Exception as error:  # noqa: BLE001
            raise LarkinRuntimeError("R0013", {"msg": str(error)}) from None

    def _network(self) -> Any:
        if self._network_backend is None:
            with self._network_lock:
                if self._network_backend is None:
                    from .network_backend import NetworkBackend

                    self._network_backend = NetworkBackend()
        return self._network_backend

    def _threads(self) -> Any:
        if self._threads_backend is None:
            with self._threads_lock:
                if self._threads_backend is None:
                    from .thread_backend import ThreadBackend

                    self._threads_backend = ThreadBackend()
        return self._threads_backend

    def _scheduler(self) -> Any:
        """Lazy deterministic scheduler backend (``std::sched``)."""
        if self._scheduler_backend is None:
            with self._threads_lock:
                if self._scheduler_backend is None:
                    from .sched_backend import SchedulerBackend

                    self._scheduler_backend = SchedulerBackend()
        return self._scheduler_backend

    def _async_runtime(self) -> Any:
        """Lazy async runtime sharing the scheduler backend."""
        if self._async_backend is None:
            with self._threads_lock:
                if self._async_backend is None:
                    from .async_backend import AsyncRuntime

                    self._async_backend = AsyncRuntime(self._scheduler())
        return self._async_backend

    @staticmethod
    def _concurrency_error(operation: str, error: BaseException) -> Any:
        return LarkinRuntimeError(
            "R0017", {"msg": f"{operation}: {type(error).__name__}: {error}"}
        )

    def _ccall(self, operation: str, method: str, *args: Any) -> Any:
        """Call a concurrency backend method, mapping failures to R0017."""
        backend = (
            self._async_runtime() if method.startswith("async_")
            else self._scheduler() if method.startswith("sched_")
            else self._threads()
        )
        real_method = method[len("sched_"):] if method.startswith("sched_") else method
        try:
            return getattr(backend, real_method)(*args)
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error(operation, error) from None

    def _builtin__isyu_run(self, args: list[Any]) -> Any:
        from .script_runner import run_target

        path = args[0]
        if type(path) is not str:
            raise _data_type_error("_isyu_run", path)
        return run_target(
            path,
            stdout=self._stdout,
            stderr=self._stderr,
            stdin=self._stdin,
        )

    def _builtin__isyu_run_code(self, args: list[Any]) -> Any:
        from .script_runner import run_source

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_isyu_run_code", source)
        return run_source(
            source,
            stdout=self._stdout,
            stderr=self._stderr,
            stdin=self._stdin,
        )

    def _builtin__isyu_capture(self, args: list[Any]) -> Any:
        from .script_runner import capture_target

        path = args[0]
        if type(path) is not str:
            raise _data_type_error("_isyu_capture", path)
        return capture_target(path)

    def _builtin__isyu_capture_code(self, args: list[Any]) -> Any:
        from .script_runner import capture_source

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_isyu_capture_code", source)
        return capture_source(source)

    def _builtin__thread_spawn(self, args: list[Any]) -> Any:
        function, arguments = args
        if not isinstance(function, FnVal):
            raise _data_type_error("_thread_spawn", function)
        if not isinstance(arguments, list):
            raise _data_type_error("_thread_spawn", arguments)
        target_name = function.name
        call_args = list(arguments)

        def target() -> None:
            self._tls.worker_thread = True
            try:
                self.run_function(target_name, call_args)
            finally:
                self._tls.worker_thread = False

        try:
            return self._threads().spawn(target)
        except ValueError as error:
            raise LarkinRuntimeError("R0017", {"msg": str(error)}) from None

    def _builtin__thread_join(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_thread_join", handle)
        try:
            self._threads().join(handle)
        except BaseException as error:  # noqa: BLE001 - thread failures become R0017
            raise LarkinRuntimeError(
                "R0017", {"msg": f"{type(error).__name__}: {error}"}
            ) from None
        return NIL

    def _builtin__thread_alive(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_thread_alive", handle)
        try:
            return self._threads().is_alive(handle)
        except ValueError as error:
            raise LarkinRuntimeError("R0017", {"msg": str(error)}) from None

    def _builtin__thread_count(self, args: list[Any]) -> Any:
        return self._threads().count()

    def _builtin__thread_current_id(self, args: list[Any]) -> Any:
        return self._threads().current_id()

    # -- 0.2.5-Snapshot2 concurrency builtins ----------------------
    def _builtin__mutex_new(self, args: list[Any]) -> Any:
        value = self._ccall("mutex_new", "mutex_new")
        return value

    def _builtin__mutex_lock(self, args: list[Any]) -> Any:
        value = self._ccall("mutex_lock", "mutex_lock", args[0])
        return NIL

    def _builtin__mutex_try_lock(self, args: list[Any]) -> Any:
        value = self._ccall("mutex_try_lock", "mutex_try_lock", args[0])
        return value

    def _builtin__mutex_unlock(self, args: list[Any]) -> Any:
        value = self._ccall("mutex_unlock", "mutex_unlock", args[0])
        return NIL

    def _builtin__channel_new(self, args: list[Any]) -> Any:
        value = self._ccall("channel_new", "channel_new", args[0])
        return value

    def _builtin__channel_send(self, args: list[Any]) -> Any:
        value = self._ccall("channel_send", "channel_send", args[0], args[1])
        return NIL

    def _builtin__channel_try_recv(self, args: list[Any]) -> Any:
        value = self._ccall("channel_try_recv", "channel_try_recv", args[0])
        return NIL if self._threads().is_channel_sentinel(value) else value

    def _builtin__channel_close(self, args: list[Any]) -> Any:
        value = self._ccall("channel_close", "channel_close", args[0])
        return NIL

    def _builtin__channel_size(self, args: list[Any]) -> Any:
        value = self._ccall("channel_size", "channel_size", args[0])
        return value

    def _builtin__atomic_new(self, args: list[Any]) -> Any:
        value = self._ccall("atomic_new", "atomic_new", args[0])
        return value

    def _builtin__atomic_load(self, args: list[Any]) -> Any:
        value = self._ccall("atomic_load", "atomic_load", args[0])
        return value

    def _builtin__atomic_store(self, args: list[Any]) -> Any:
        value = self._ccall("atomic_store", "atomic_store", args[0], args[1])
        return NIL

    def _builtin__atomic_add(self, args: list[Any]) -> Any:
        value = self._ccall("atomic_add", "atomic_add", args[0], args[1])
        return value

    def _builtin__thread_join_timeout(self, args: list[Any]) -> Any:
        value = self._ccall("thread_join_timeout", "join", args[0], args[1])
        return value

    def _builtin__thread_result(self, args: list[Any]) -> Any:
        value = self._ccall("thread_result", "result", args[0])
        return value

    def _builtin__thread_detach(self, args: list[Any]) -> Any:
        value = self._ccall("thread_detach", "detach", args[0])
        return NIL

    def _builtin__thread_yield(self, args: list[Any]) -> Any:
        self._threads().yield_()
        return NIL

    def _builtin__thread_sleep(self, args: list[Any]) -> Any:
        try:
            self._threads().sleep(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("sleep", error) from None
        return NIL

    def _builtin__tls_set(self, args: list[Any]) -> Any:
        value = self._ccall("tls_set", "tls_set", args[0], args[1])
        return NIL

    def _builtin__tls_get(self, args: list[Any]) -> Any:
        return self._threads().tls_get(args[0], NIL)

    def _builtin__channel_recv(self, args: list[Any]) -> Any:
        value = self._ccall("channel_recv", "channel_recv", args[0], args[1])
        return NIL if self._threads().is_channel_sentinel(value) else value

    def _builtin__osdev_boot(self, args: list[Any]) -> Any:
        """Host stand-in for the architecture bootstrap prologue."""
        return NIL

    def _builtin__osdev_arch(self, args: list[Any]) -> Any:
        """The host VM is not a bare-metal target; AOT returns the target."""
        return "host"

    def _builtin__osdev_halt(self, args: list[Any]) -> Any:
        """Host stand-in for ``cli; hlt`` / ``wfe; b .``."""
        return NIL

    def _builtin__osdev_uart_init(self, args: list[Any]) -> Any:
        """Host stand-in for UART controller setup."""
        return NIL

    def _builtin__osdev_uart_putc(self, args: list[Any]) -> Any:
        """Host stand-in: emit one character on stdout."""
        ch = args[0]
        if isinstance(ch, int) and 0 <= ch < 128:
            sys.stdout.write(chr(ch))
            sys.stdout.flush()
        return NIL

    def _builtin__osdev_mmio_write(self, args: list[Any]) -> Any:
        """Host stand-in for a runtime physical-address MMIO write."""
        return NIL

    def _builtin__osdev_mmio_read(self, args: list[Any]) -> Any:
        """Host stand-in for a runtime physical-address MMIO read."""
        return 0

    def _builtin__osdev_fb_init(self, args: list[Any]) -> Any:
        """Host stand-in for framebuffer / terminal setup."""
        return NIL

    def _builtin__osdev_fb_put(self, args: list[Any]) -> Any:
        """Host stand-in: put one character on the terminal."""
        ch = args[2] if len(args) > 2 else 0
        if isinstance(ch, int) and 0 <= ch < 128:
            sys.stdout.write(chr(ch))
            sys.stdout.flush()
        return NIL

    def _builtin__osdev_pmm_alloc(self, args: list[Any]) -> Any:
        """Host stand-in for a physical frame allocation (page-aligned)."""
        self._osdev_next_frame = getattr(self, "_osdev_next_frame", 0) + 4096
        return self._osdev_next_frame

    def _builtin__osdev_vmm_map(self, args: list[Any]) -> Any:
        """Host stand-in for a page-table mapping."""
        return NIL

    def _builtin__osdev_mmu_init(self, args: list[Any]) -> Any:
        """Host stand-in for enabling paging."""
        return NIL

    def _builtin__osdev_exceptions_init(self, args: list[Any]) -> Any:
        """Host stand-in for installing the exception vector table."""
        return NIL

    def _builtin__osdev_panic(self, args: list[Any]) -> Any:
        """Host stand-in prints the panic line to stdout."""
        print(f"panic: {args[0]}" if len(args) == 1 else f"panic: {args}")
        return NIL

    def _builtin__async_spawn(self, args: list[Any]) -> Any:
        name, arguments = args
        if type(name) is not str or not isinstance(arguments, list):
            raise _data_type_error("_async_spawn", name, arguments)
        call_name, call_args = name, list(arguments)
        def task_target() -> Any:
            self._tls.worker_thread = True
            try:
                return self.run_function(call_name, call_args)
            finally:
                self._tls.worker_thread = False
        return self._async_runtime().spawn(call_name, task_target)

    def _builtin__async_await(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().await_(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_await", error) from None

    def _builtin__async_await_timeout(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().await_(args[0], args[1])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_await_timeout", error) from None

    def _builtin__async_poll(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().poll(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_poll", error) from None

    def _builtin__async_state(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().state(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_state", error) from None

    def _builtin__async_run(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().run(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_run", error) from None

    def _builtin__async_sleep(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().sleep(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_sleep", error) from None

    def _builtin__async_all(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().all(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_all", error) from None

    def _builtin__async_race(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().race(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_race", error) from None

    def _builtin__async_cancel(self, args: list[Any]) -> Any:
        try:
            return self._async_runtime().cancel(args[0])
        except Exception as error:  # noqa: BLE001
            raise self._concurrency_error("async_cancel", error) from None

    def _builtin__async_count(self, args: list[Any]) -> Any:
        return self._async_runtime().count()

    def _builtin__async_pending(self, args: list[Any]) -> Any:
        return self._async_runtime().pending_count()

    def _builtin__async_stats(self, args: list[Any]) -> Any:
        return self._async_runtime().stats()

    def _builtin__sched_create(self, args: list[Any]) -> Any:
        value = self._ccall("sched_create", "sched_create", args[0])
        return value

    def _builtin__sched_spawn(self, args: list[Any]) -> Any:
        value = self._ccall("sched_spawn", "sched_spawn", args[0], args[1], args[2], args[3])
        return value

    def _builtin__sched_tick(self, args: list[Any]) -> Any:
        value = self._ccall("sched_tick", "sched_tick", args[0])
        return value

    def _builtin__sched_run(self, args: list[Any]) -> Any:
        value = self._ccall("sched_run", "sched_run", args[0], args[1])
        return value

    def _builtin__sched_grant(self, args: list[Any]) -> Any:
        value = self._ccall("sched_grant", "sched_grant", args[0])
        return value

    def _builtin__sched_yield(self, args: list[Any]) -> Any:
        value = self._ccall("sched_yield", "sched_yield_", args[0], args[1])
        return value

    def _builtin__sched_block(self, args: list[Any]) -> Any:
        value = self._ccall("sched_block", "sched_block", args[0], args[1])
        return value

    def _builtin__sched_wake(self, args: list[Any]) -> Any:
        value = self._ccall("sched_wake", "sched_wake", args[0], args[1])
        return value

    def _builtin__sched_finish(self, args: list[Any]) -> Any:
        value = self._ccall("sched_finish", "sched_finish", args[0], args[1])
        return value

    def _builtin__sched_state(self, args: list[Any]) -> Any:
        value = self._ccall("sched_state", "sched_state", args[0], args[1])
        return value

    def _builtin__sched_priority(self, args: list[Any]) -> Any:
        value = self._ccall("sched_priority", "sched_priority", args[0], args[1])
        return value

    def _builtin__sched_set_priority(self, args: list[Any]) -> Any:
        value = self._ccall("sched_set_priority", "sched_set_priority", args[0], args[1], args[2])
        return NIL

    def _builtin__sched_current(self, args: list[Any]) -> Any:
        value = self._ccall("sched_current", "sched_current", args[0])
        return value

    def _builtin__sched_stats(self, args: list[Any]) -> Any:
        value = self._ccall("sched_stats", "sched_stats", args[0])
        return value

    def _builtin__sched_task_stats(self, args: list[Any]) -> Any:
        value = self._ccall("sched_task_stats", "sched_task_stats", args[0], args[1])
        return value

    def _builtin__sched_quantum(self, args: list[Any]) -> Any:
        value = self._ccall("sched_quantum", "sched_quantum", args[0])
        return value

    def _builtin__sched_close(self, args: list[Any]) -> Any:
        value = self._ccall("sched_close", "sched_close", args[0])
        return NIL


    def _network_error(self, operation: str, error: BaseException) -> LarkinRuntimeError:
        return LarkinRuntimeError("R0013", {"msg": f"{operation}: {error}"})

    def _builtin__ast_tokens(self, args: list[Any]) -> Any:
        from .asttools import tokens_json

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_tokens", source)
        return tokens_json(source)

    def _builtin__ast_validate(self, args: list[Any]) -> Any:
        from .asttools import validate_source

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_validate", source)
        return validate_source(source)

    def _builtin__ast_format(self, args: list[Any]) -> Any:
        from .asttools import format_text

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_format", source)
        return format_text(source)

    def _builtin__ast_symbols(self, args: list[Any]) -> Any:
        from .asttools import symbols_json

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_symbols", source)
        return symbols_json(source)

    def _builtin__ast_diagnostics(self, args: list[Any]) -> Any:
        from .asttools import diagnostics_json

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_diagnostics", source)
        return diagnostics_json(source)

    def _builtin__time_now(self, args: list[Any]) -> Any:
        from .stdlib_extras import time_now

        return time_now()

    def _builtin__time_unix_ms(self, args: list[Any]) -> Any:
        from .stdlib_extras import unix_ms

        return unix_ms()

    def _builtin__time_sleep(self, args: list[Any]) -> Any:
        from .stdlib_extras import sleep_ms

        milliseconds = args[0]
        if type(milliseconds) is not int:
            raise _data_type_error("_time_sleep", milliseconds)
        try:
            sleep_ms(milliseconds)
        except ValueError as error:
            raise LarkinRuntimeError("R0008", {"msg": str(error)}) from None
        return NIL

    def _builtin__time_format(self, args: list[Any]) -> Any:
        from .stdlib_extras import format_time

        unix, fmt = args
        if type(unix) not in (int, float) or type(fmt) is not str:
            raise _data_type_error("_time_format", unix, fmt)
        try:
            return format_time(float(unix), fmt)
        except (ValueError, OSError) as error:
            raise LarkinRuntimeError("R0008", {"msg": str(error)}) from None

    def _builtin__time_iso8601(self, args: list[Any]) -> Any:
        from .stdlib_extras import iso8601

        unix = args[0]
        if type(unix) not in (int, float):
            raise _data_type_error("_time_iso8601", unix)
        try:
            return iso8601(float(unix))
        except (ValueError, OSError) as error:
            raise LarkinRuntimeError("R0008", {"msg": str(error)}) from None

    def _builtin__random_seed(self, args: list[Any]) -> Any:
        from .stdlib_extras import random_seed

        seed = args[0]
        if type(seed) is not int:
            raise _data_type_error("_random_seed", seed)
        random_seed(seed)
        return NIL

    def _builtin__random_int(self, args: list[Any]) -> Any:
        from .stdlib_extras import random_int

        low, high = args
        if type(low) is not int or type(high) is not int:
            raise _data_type_error("_random_int", low, high)
        try:
            return random_int(low, high)
        except ValueError as error:
            raise LarkinRuntimeError("R0008", {"msg": str(error)}) from None

    def _builtin__random_float(self, args: list[Any]) -> Any:
        from .stdlib_extras import random_float

        return random_float()

    def _builtin__random_choice(self, args: list[Any]) -> Any:
        from .stdlib_extras import random_choice

        values = args[0]
        if not isinstance(values, list):
            raise _data_type_error("_random_choice", values)
        try:
            return random_choice(values)
        except ValueError as error:
            raise LarkinRuntimeError("R0008", {"msg": str(error)}) from None

    def _builtin__random_shuffle(self, args: list[Any]) -> Any:
        from .stdlib_extras import random_shuffle

        values = args[0]
        if not isinstance(values, list):
            raise _data_type_error("_random_shuffle", values)
        return random_shuffle(values)

    def _builtin__path_join(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_join

        left, right = args
        if type(left) is not str or type(right) is not str:
            raise _data_type_error("_path_join", left, right)
        return path_join(left, right)

    def _builtin__path_basename(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_basename

        return path_basename(str(args[0]))

    def _builtin__path_dirname(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_dirname

        return path_dirname(str(args[0]))

    def _builtin__path_extname(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_extname

        return path_extname(str(args[0]))

    def _builtin__path_abspath(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_abspath

        return path_abspath(str(args[0]))

    def _builtin__path_normpath(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_normpath

        return path_normpath(str(args[0]))

    def _builtin__path_exists(self, args: list[Any]) -> Any:
        from .stdlib_extras import path_exists

        return path_exists(str(args[0]))

    def _builtin__hash_sha256(self, args: list[Any]) -> Any:
        from .stdlib_extras import hash_sha256

        return hash_sha256(str(args[0]))

    def _builtin__hash_sha1(self, args: list[Any]) -> Any:
        from .stdlib_extras import hash_sha1

        return hash_sha1(str(args[0]))

    def _builtin__hash_md5(self, args: list[Any]) -> Any:
        from .stdlib_extras import hash_md5

        return hash_md5(str(args[0]))

    def _builtin__hash_crc32(self, args: list[Any]) -> Any:
        from .stdlib_extras import crc32

        return crc32(str(args[0]))

    def _builtin__net_listen(self, args: list[Any]) -> Any:
        host, port = args
        if type(host) is not str or type(port) is not int:
            raise _data_type_error("_net_listen", host, port)
        try:
            return self._network().listen(host, port)
        except OSError as error:
            raise self._network_error("listen", error) from None

    def _builtin__net_port(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_port", handle)
        try:
            return self._network().port(handle)
        except OSError as error:
            raise self._network_error("port", error) from None

    def _builtin__net_accept(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_accept", handle)
        try:
            return self._network().accept(handle)
        except OSError as error:
            raise self._network_error("accept", error) from None

    def _builtin__net_connect(self, args: list[Any]) -> Any:
        host, port = args
        if type(host) is not str or type(port) is not int:
            raise _data_type_error("_net_connect", host, port)
        try:
            return self._network().connect(host, port)
        except OSError as error:
            raise self._network_error("connect", error) from None

    def _builtin__net_send(self, args: list[Any]) -> Any:
        handle, text = args
        if type(handle) is not int or type(text) is not str:
            raise _data_type_error("_net_send", handle, text)
        try:
            self._network().send(handle, text)
        except OSError as error:
            raise self._network_error("send", error) from None
        return NIL

    def _builtin__net_send_b64(self, args: list[Any]) -> Any:
        handle, data = args
        if type(handle) is not int or type(data) is not str:
            raise _data_type_error("_net_send_b64", handle, data)
        try:
            self._network().send_base64(handle, data)
        except OSError as error:
            raise self._network_error("send_base64", error) from None
        return NIL

    def _builtin__net_recv(self, args: list[Any]) -> Any:
        handle, limit = args
        if type(handle) is not int or type(limit) is not int:
            raise _data_type_error("_net_recv", handle, limit)
        try:
            return self._network().recv(handle, limit)
        except OSError as error:
            raise self._network_error("recv", error) from None

    def _builtin__net_recv_b64(self, args: list[Any]) -> Any:
        handle, limit = args
        if type(handle) is not int or type(limit) is not int:
            raise _data_type_error("_net_recv_b64", handle, limit)
        try:
            return self._network().recv_base64(handle, limit)
        except OSError as error:
            raise self._network_error("recv_base64", error) from None

    # -- std::yml (0.2.5-Snapshot2) ------------------------------------
    def _builtin__yml_parse(self, args: list[Any]) -> Any:
        from .yamlparse import YamlError, parse_yaml

        text = args[0]
        if type(text) is not str:
            raise _data_type_error("_yml_parse", text)
        try:
            return parse_yaml(text)
        except YamlError as error:
            raise LarkinRuntimeError("R0014", {"msg": str(error)}) from None

    def _builtin__yml_stringify(self, args: list[Any]) -> Any:
        from .yamlparse import dump_yaml

        try:
            return dump_yaml(args[0])
        except (TypeError, ValueError) as error:
            raise LarkinRuntimeError("R0014", {"msg": str(error)}) from None

    def _builtin__yml_get(self, args: list[Any]) -> Any:
        value, key = args
        if isinstance(value, dict) and type(key) is str:
            return value.get(key, NIL)
        return NIL

    def _builtin__yml_array_get(self, args: list[Any]) -> Any:
        value, index = args
        if isinstance(value, list) and type(index) is int and 0 <= index < len(value):
            return value[index]
        return NIL

    def _builtin__yml_array_len(self, args: list[Any]) -> Any:
        value = args[0]
        return len(value) if isinstance(value, (list, dict, str)) else 0

    def _builtin__yml_keys(self, args: list[Any]) -> Any:
        value = args[0]
        return [str(key) for key in value] if isinstance(value, dict) else []

    def _builtin__yml_type(self, args: list[Any]) -> Any:
        value = args[0]
        if value is NIL or value is None:
            return "null"
        if isinstance(value, bool):
            return "bool"
        if type(value) is int:
            return "int"
        if type(value) is float:
            return "float"
        if isinstance(value, str):
            return "str"
        if isinstance(value, dict):
            return "map"
        if isinstance(value, list):
            return "seq"
        return "any"

    # -- network / URL extensions (0.2.5-Snapshot2) --------------------
    def _net_call(self, operation: str, method: str, *args: Any) -> Any:
        try:
            return getattr(self._network(), method)(*args)
        except OSError as error:
            raise self._network_error(operation, error) from None

    def _builtin__net_resolve(self, args: list[Any]) -> Any:
        host = args[0]
        if type(host) is not str:
            raise _data_type_error("_net_resolve", host)
        return self._net_call("resolve", "resolve", host)

    def _builtin__net_peer(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_peer", handle)
        return self._net_call("peer", "peer", handle)

    def _builtin__net_local(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_local", handle)
        return self._net_call("local", "local", handle)

    def _builtin__net_available(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_available", handle)
        return self._net_call("available", "available", handle)

    def _builtin__net_try_accept(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_try_accept", handle)
        return self._net_call("try_accept", "try_accept", handle)

    def _builtin__net_udp_listen(self, args: list[Any]) -> Any:
        host, port = args
        if type(host) is not str or type(port) is not int:
            raise _data_type_error("_net_udp_listen", host, port)
        return self._net_call("udp_listen", "udp_listen", host, port)

    def _builtin__net_udp_send(self, args: list[Any]) -> Any:
        handle, host, port, text = args
        if type(handle) is not int or type(host) is not str or \
                type(port) is not int or type(text) is not str:
            raise _data_type_error("_net_udp_send", handle, host, port, text)
        self._net_call("udp_send", "udp_send", handle, host, port, text)
        return NIL

    def _builtin__net_udp_send_b64(self, args: list[Any]) -> Any:
        handle, host, port, data = args
        if type(handle) is not int or type(host) is not str or \
                type(port) is not int or type(data) is not str:
            raise _data_type_error("_net_udp_send_b64", handle, host, port, data)
        self._net_call("udp_send", "udp_send", handle, host, port, data, True)
        return NIL

    def _builtin__net_udp_recv(self, args: list[Any]) -> Any:
        handle, limit = args
        if type(handle) is not int or type(limit) is not int:
            raise _data_type_error("_net_udp_recv", handle, limit)
        return self._net_call("udp_recv", "udp_recv", handle, limit)

    def _builtin__net_udp_recv_b64(self, args: list[Any]) -> Any:
        handle, limit = args
        if type(handle) is not int or type(limit) is not int:
            raise _data_type_error("_net_udp_recv_b64", handle, limit)
        return self._net_call("udp_recv", "udp_recv", handle, limit, True)

    def _builtin__url_encode(self, args: list[Any]) -> Any:
        text = args[0]
        if type(text) is not str:
            raise _data_type_error("_url_encode", text)
        return self._network().url_encode(text)

    def _builtin__url_decode(self, args: list[Any]) -> Any:
        text = args[0]
        if type(text) is not str:
            raise _data_type_error("_url_decode", text)
        return self._network().url_decode(text)

    def _builtin__net_close(self, args: list[Any]) -> Any:
        handle = args[0]
        if type(handle) is not int:
            raise _data_type_error("_net_close", handle)
        try:
            self._network().close(handle)
        except OSError as error:
            raise self._network_error("close", error) from None
        return NIL

    def _builtin__net_settimeout(self, args: list[Any]) -> Any:
        handle, milliseconds = args
        if type(handle) is not int or type(milliseconds) is not int:
            raise _data_type_error("_net_settimeout", handle, milliseconds)
        try:
            self._network().settimeout(handle, milliseconds)
        except OSError as error:
            raise self._network_error("settimeout", error) from None
        return NIL

    def _builtin__str_split(self, args: list[Any]) -> Any:
        text, sep = args
        if type(text) is not str or type(sep) is not str:
            raise _data_type_error("_str_split", text, sep)
        if sep == "":
            return list(text)
        return text.split(sep)

    def _builtin__str_index(self, args: list[Any]) -> Any:
        text, sub = args
        if type(text) is not str or type(sub) is not str:
            raise _data_type_error("_str_index", text, sub)
        return text.find(sub)

    def _builtin__json_parse(self, args: list[Any]) -> Any:
        try:
            return _json.loads(args[0])
        except (ValueError, TypeError) as error:
            raise LarkinRuntimeError("R0014", {"msg": str(error)}) from None

    def _builtin__json_stringify(self, args: list[Any]) -> Any:
        value = args[0]
        try:
            return _json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError) as error:
            raise LarkinRuntimeError("R0014", {"msg": str(error)}) from None

    def _builtin__json_get(self, args: list[Any]) -> Any:
        value, key = args
        if isinstance(value, dict):
            return value.get(key, NIL)
        if isinstance(value, list) and type(key) is int:
            return value[key] if 0 <= key < len(value) else NIL
        return NIL

    def _builtin__json_array_len(self, args: list[Any]) -> Any:
        value = args[0]
        return len(value) if isinstance(value, (list, dict, str)) else 0

    def _builtin__json_array_get(self, args: list[Any]) -> Any:
        value, index = args
        if isinstance(value, list) and type(index) is int and 0 <= index < len(value):
            return value[index]
        return NIL

    def _builtin__base64_encode(self, args: list[Any]) -> Any:
        return _base64.b64encode(str(args[0]).encode("utf-8")).decode("ascii")

    def _builtin__base64_decode(self, args: list[Any]) -> Any:
        try:
            return _base64.b64decode(str(args[0])).decode("utf-8", errors="replace")
        except Exception as error:  # noqa: BLE001
            raise LarkinRuntimeError("R0015", {"msg": str(error)}) from None

    def _builtin__ast_dump(self, args: list[Any]) -> Any:
        from .diag import DiagnosticBag
        from .parser import parse_source
        from .astdump import dump_ast_json

        source = args[0]
        if type(source) is not str:
            raise _data_type_error("_ast_dump", source)
        bag = DiagnosticBag()
        module = parse_source(source, "<ast>", "ast", bag)
        return dump_ast_json(module)

    def _builtin_CustomError(self, args: list[Any]) -> Any:
        kind, code, message = args
        if type(kind) is not str or kind not in ("E", "W", "R"):
            raise _data_type_error("CustomError", kind)
        if type(code) is not int and type(code) is not str:
            raise _data_type_error("CustomError", code)
        if type(message) is not str:
            raise _data_type_error("CustomError", message)
        if type(code) is int and code < 0:
            raise LarkinRuntimeError("R0008", {"msg": "negative custom error code"})
        return ErrorVal(kind, code, message)

    def _builtin_float(self, args: list[Any]) -> Any:
        value = args[0]
        if type(value) is int:
            return float(value)
        if type(value) is float:
            return value
        raise _data_type_error("float", value)

    # -- VirtualASM bridge (the public `vas` module is the lmm package) ------
    @staticmethod
    def _vas_mod() -> Any:
        from . import vas as vas_module

        return vas_module

    @staticmethod
    def _vas_int_arg(args: list[Any], index: int, op: str) -> int:
        value = args[index]
        if type(value) is not int:
            raise _data_type_error(op, value)
        return value

    @staticmethod
    def _vas_bool_arg(args: list[Any], index: int, op: str) -> bool:
        value = args[index]
        if type(value) is not bool:
            raise _data_type_error(op, value)
        return value

    @staticmethod
    def _vas_str_arg(args: list[Any], index: int, op: str) -> str:
        value = args[index]
        if type(value) is not str:
            raise _data_type_error(op, value)
        return value

    def _vas_vm(self) -> Any:
        vas_module = self._vas_mod()
        active = getattr(vas_module, "current_active", lambda: None)()
        if active is not None:
            return active
        return vas_module.thread_vm()

    def _vas_call(self, function: Any, *args: Any) -> Any:
        vas_module = self._vas_mod()
        try:
            return function(*args)
        except vas_module.VasError as error:
            raise LarkinThrown(
                ErrorVal("E", error.code, str(error))
            ) from None

    def _vas_program(self, handle: int) -> Any:
        vas_module = self._vas_mod()
        try:
            return vas_module.lookup_program(handle)
        except (KeyError, ValueError):
            raise LarkinThrown(
                ErrorVal(
                    "E",
                    "VASM209",
                    "line 1: invalid VirtualASM program handle",
                )
            ) from None

    def _builtin__vas_assemble(self, args: list[Any]) -> Any:
        vas_module = self._vas_mod()
        text = self._vas_str_arg(args, 0, "_vas_assemble")
        program = self._vas_call(vas_module.assemble, text)
        return vas_module.register_program(program)

    def _builtin__vas_disassemble(self, args: list[Any]) -> Any:
        vas_module = self._vas_mod()
        program = self._vas_program(self._vas_int_arg(args, 0, "_vas_disassemble"))
        return self._vas_call(vas_module.disassemble, program)

    def _builtin__vas_program_size(self, args: list[Any]) -> Any:
        program = self._vas_program(
            self._vas_int_arg(args, 0, "_vas_program_size")
        )
        return int(program.size)

    def _builtin__vas_program_ops(self, args: list[Any]) -> Any:
        program = self._vas_program(
            self._vas_int_arg(args, 0, "_vas_program_ops")
        )
        return [str(op) for op in program.ops]

    def _builtin__vas_load(self, args: list[Any]) -> Any:
        program = self._vas_program(self._vas_int_arg(args, 0, "_vas_load"))
        self._vas_call(self._vas_vm().load, program)
        return NIL

    def _builtin__vas_run(self, args: list[Any]) -> Any:
        program = self._vas_program(self._vas_int_arg(args, 0, "_vas_run"))
        self._vas_call(self._vas_vm().run, program)
        return NIL

    def _builtin__vas_resume(self, args: list[Any]) -> Any:
        self._vas_call(self._vas_vm().resume)
        return NIL

    def _builtin__vas_step(self, args: list[Any]) -> Any:
        self._vas_call(self._vas_vm().step)
        return NIL

    def _builtin__vas_halted(self, args: list[Any]) -> Any:
        return bool(self._vas_vm().halted)

    def _builtin__vas_pc(self, args: list[Any]) -> Any:
        return int(self._vas_vm().pc)

    def _builtin__vas_steps(self, args: list[Any]) -> Any:
        return int(self._vas_vm().steps)

    def _builtin__vas_privileged(self, args: list[Any]) -> Any:
        return bool(self._vas_vm().privileged)

    def _builtin__vas_if_enabled(self, args: list[Any]) -> Any:
        return bool(self._vas_vm().interrupts_enabled)

    def _builtin__vas_export(self, args: list[Any]) -> Any:
        name = self._vas_str_arg(args, 0, "_vas_export")
        function = args[1]
        if not isinstance(function, FnVal):
            raise _data_type_error("_vas_export", function)
        target_name = function.name
        host = self

        def callback() -> Any:
            return host.run_function(target_name, [])

        self._vas_call(self._vas_vm().export, name, callback)
        return NIL

    def _builtin__vas_call_larkin(self, args: list[Any]) -> Any:
        name = self._vas_str_arg(args, 0, "_vas_call_larkin")
        result = self._vas_call(self._vas_vm().call_larkin, name)
        return result if type(result) is int else 0

    def _builtin__vas_set_sp(self, args: list[Any]) -> Any:
        addr = self._vas_int_arg(args, 0, "_vas_set_sp")
        self._vas_call(self._vas_vm().set_sp, addr)
        return NIL

    def _builtin__vas_get_sp(self, args: list[Any]) -> Any:
        return int(self._vas_vm().get_sp())

    def _builtin__vas_set_pc(self, args: list[Any]) -> Any:
        addr = self._vas_int_arg(args, 0, "_vas_set_pc")
        self._vas_call(self._vas_vm().set_pc, addr)
        return NIL

    def _builtin__vas_get_pc(self, args: list[Any]) -> Any:
        return int(self._vas_vm().get_pc())

    def _builtin__vas_set_privileged(self, args: list[Any]) -> Any:
        flag = self._vas_bool_arg(args, 0, "_vas_set_privileged")
        self._vas_call(self._vas_vm().set_privileged, flag)
        return NIL

    def _builtin__vas_is_privileged(self, args: list[Any]) -> Any:
        return bool(self._vas_vm().is_privileged())

    def _builtin__vas_halt(self, args: list[Any]) -> Any:
        self._vas_call(self._vas_vm().halt)
        return NIL

    def _builtin__vas_mem_read(self, args: list[Any]) -> Any:
        addr = self._vas_int_arg(args, 0, "_vas_mem_read")
        return int(self._vas_call(self._vas_vm().mem_read, addr))

    def _builtin__vas_mem_write(self, args: list[Any]) -> Any:
        addr = self._vas_int_arg(args, 0, "_vas_mem_write")
        value = self._vas_int_arg(args, 1, "_vas_mem_write")
        self._vas_call(self._vas_vm().mem_write, addr, value)
        return NIL

    def _builtin__vas_reg_read(self, args: list[Any]) -> Any:
        index = self._vas_int_arg(args, 0, "_vas_reg_read")
        return int(self._vas_call(self._vas_vm().reg_read, index))

    def _builtin__vas_reg_write(self, args: list[Any]) -> Any:
        index = self._vas_int_arg(args, 0, "_vas_reg_write")
        value = self._vas_int_arg(args, 1, "_vas_reg_write")
        self._vas_call(self._vas_vm().reg_write, index, value)
        return NIL

    def _builtin__vas_inject_interrupt(self, args: list[Any]) -> Any:
        vector = self._vas_int_arg(args, 0, "_vas_inject_interrupt")
        self._vas_call(self._vas_vm().inject_interrupt, vector)
        return NIL

    def _builtin__vas_set_interrupt_handler(self, args: list[Any]) -> Any:
        vector = self._vas_int_arg(args, 0, "_vas_set_interrupt_handler")
        address = self._vas_int_arg(args, 1, "_vas_set_interrupt_handler")
        self._vas_call(
            self._vas_vm().set_interrupt_handler, vector, address
        )
        return NIL

    def _builtin__vas_configure(self, args: list[Any]) -> Any:
        memory_size = self._vas_int_arg(args, 0, "_vas_configure")
        register_count = self._vas_int_arg(args, 1, "_vas_configure")
        step_limit = self._vas_int_arg(args, 2, "_vas_configure")
        vas_module = self._vas_mod()
        try:
            new_vm = vas_module.VM(
                memory_size=memory_size,
                register_count=register_count,
                step_limit=step_limit,
            )
        except (TypeError, ValueError) as error:
            raise LarkinThrown(
                ErrorVal("E", "VASM209", f"line 1: {error}")
            ) from None
        vas_module.set_thread_vm(new_vm)
        return NIL

    def _builtin__vas_memory_size(self, args: list[Any]) -> Any:
        return int(self._vas_vm().memory_size())

    def _builtin__vas_register_count(self, args: list[Any]) -> Any:
        return int(self._vas_vm().register_count())

    def _builtin__vas_step_limit(self, args: list[Any]) -> Any:
        return int(self._vas_vm().step_limit())


    # -- std::zip (0.2.5-Snapshot3) ------------------------------------
    @staticmethod
    def _zip_name(name: Any, operation: str) -> str:
        """Validate an archive entry name (rejects absolute paths and ``..``)."""
        if type(name) is not str or not name or "\x00" in name:
            raise LarkinRuntimeError(
                "R0012", {"msg": f"zip {operation}: invalid entry name"}
            )
        normalised = name.replace("\\", "/")
        parts = normalised.split("/")
        if normalised.startswith("/") or any(part in ("", "..", ".") for part in parts):
            raise LarkinRuntimeError(
                "R0012", {"msg": f"zip {operation}: unsafe entry name {name!r}"}
            )
        return normalised

    @staticmethod
    def _zip_path(path: Any, operation: str) -> str:
        if type(path) is not str:
            raise _data_type_error(operation, path)
        return path

    @staticmethod
    def _zip_fail(operation: str, error: BaseException) -> LarkinRuntimeError:
        return LarkinRuntimeError("R0012", {"msg": f"zip {operation}: {error}"})

    def _builtin__zip_entries(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_entries")
        try:
            with _zipfile.ZipFile(path, "r") as archive:
                names = [info.filename for info in archive.infolist()
                         if not info.is_dir()]
                return list(dict.fromkeys(names))
        except (OSError, ValueError, _zipfile.BadZipFile) as error:
            raise self._zip_fail("entries", error) from None

    def _builtin__zip_has(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_has")
        name = self._zip_name(args[1], "has")
        try:
            with _zipfile.ZipFile(path, "r") as archive:
                return name in archive.namelist()
        except (OSError, ValueError, _zipfile.BadZipFile) as error:
            raise self._zip_fail("has", error) from None

    def _builtin__zip_read(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_read")
        name = self._zip_name(args[1], "read")
        try:
            with _zipfile.ZipFile(path, "r") as archive:
                data = archive.read(name)
            return data.decode("utf-8")
        except (OSError, ValueError, KeyError, UnicodeError,
                _zipfile.BadZipFile) as error:
            raise self._zip_fail("read", error) from None

    def _builtin__zip_read_b64(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_read_b64")
        name = self._zip_name(args[1], "read_b64")
        try:
            with _zipfile.ZipFile(path, "r") as archive:
                return _base64.b64encode(archive.read(name)).decode("ascii")
        except (OSError, ValueError, KeyError, _zipfile.BadZipFile) as error:
            raise self._zip_fail("read_b64", error) from None

    def _zip_write_entry(self, path: str, name: str, data: bytes) -> Any:
        try:
            with _zipfile.ZipFile(path, "a", compression=_zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(name, data)
        except (OSError, ValueError, _zipfile.BadZipFile) as error:
            raise self._zip_fail("write", error) from None
        return NIL

    def _builtin__zip_write(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_write")
        name = self._zip_name(args[1], "write")
        text = args[2]
        if type(text) is not str:
            raise _data_type_error("_zip_write", text)
        return self._zip_write_entry(path, name, text.encode("utf-8"))

    def _builtin__zip_write_b64(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_write_b64")
        name = self._zip_name(args[1], "write_b64")
        encoded = args[2]
        if type(encoded) is not str:
            raise _data_type_error("_zip_write_b64", encoded)
        try:
            data = _base64.b64decode(encoded, validate=True)
        except (ValueError, _base64.binascii.Error) as error:
            raise LarkinRuntimeError("R0015", {"msg": str(error)}) from None
        return self._zip_write_entry(path, name, data)

    def _builtin__zip_add_file(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_add_file")
        name = self._zip_name(args[1], "add_file")
        source = args[2]
        if type(source) is not str:
            raise _data_type_error("_zip_add_file", source)
        try:
            with open(source, "rb") as handle:
                data = handle.read()
        except OSError as error:
            raise self._zip_fail("add_file", error) from None
        return self._zip_write_entry(path, name, data)

    def _builtin__zip_extract(self, args: list[Any]) -> Any:
        path = self._zip_path(args[0], "_zip_extract")
        directory = args[1]
        if type(directory) is not str:
            raise _data_type_error("_zip_extract", directory)
        from pathlib import Path as _Path

        destination = _Path(directory).resolve()
        try:
            destination.mkdir(parents=True, exist_ok=True)
            written: list[str] = []
            with _zipfile.ZipFile(path, "r") as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    name = self._zip_name(info.filename, "extract")
                    output = (destination / name).resolve()
                    if output != destination and destination not in output.parents:
                        raise LarkinRuntimeError(
                            "R0012",
                            {"msg": f"zip extract: unsafe entry name {name!r}"},
                        )
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(info) as source, open(output, "wb") as target:
                        target.write(source.read())
                    written.append(name)
            return written
        except LarkinRuntimeError:
            raise
        except (OSError, ValueError, KeyError, _zipfile.BadZipFile) as error:
            raise self._zip_fail("extract", error) from None

__all__ = [
    "MAX_CALL_DEPTH",
    "NIL",
    "ClassVal",
    "EnumVal",
    "ErrorVal",
    "PtrVal",
    "PyVal",
    "LarkinThrown",
    "FnVal",
    "IteratorVal",
    "LarkinRuntimeError",
    "RangeVal",
    "StructVal",
    "VM",
    "format_value",
]


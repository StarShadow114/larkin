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

import math
import threading
import sys
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .bytecode import (
    BUILTIN_ARITIES,
    BUILTIN_PREFIX,
    OP_ADD,
    OP_BITAND,
    OP_BITNOT,
    OP_BITOR,
    OP_BITXOR,
    OP_CALL,
    OP_CALL_VALUE,
    OP_CAST,
    OP_CONST,
    OP_DIV,
    OP_DUP,
    OP_ENUM_GET,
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
    OP_JUMP_IF_TRUE,
    OP_LE,
    OP_LOAD_LOCAL,
    OP_LT,
    OP_MAKE_ARRAY,
    OP_MAKE_ENUM,
    OP_MAKE_RANGE,
    OP_MAKE_STRUCT,
    OP_MAKE_TUPLE,
    OP_MOD,
    OP_MUL,
    OP_NE,
    OP_NEG,
    OP_NIL,
    OP_NOT,
    OP_POP,
    OP_POW,
    OP_RETURN,
    OP_SHL,
    OP_SHR,
    OP_SLICE,
    OP_STORE_LOCAL,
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
    if kind is list:
        return "Array"
    if kind is tuple:
        return "Tuple"
    if kind is StructVal:
        return f"Struct({value.type_name})"
    if kind is EnumVal:
        return f"Enum({value.type_name})"
    if kind is RangeVal:
        return "Range"
    if kind is IteratorVal:
        return "Iterator"
    if kind is FnVal:
        return "Function"
    return kind.__name__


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
        if nested:
            return _quote_string(value)
        return value
    if kind is list:
        return "[" + ", ".join(_display(item, True) for item in value) + "]"
    if kind is tuple:
        if len(value) == 1:
            return "(" + _display(value[0], True) + ",)"
        return "(" + ", ".join(_display(item, True) for item in value) + ")"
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


# ---------------------------------------------------------------------------
# Pure value operations (raise bare LarkinRuntimeError; the VM adds traces)
# ---------------------------------------------------------------------------


def _wrap_int(value: int) -> int:
    """Wrap an integer to signed 64-bit two's complement."""
    value &= _MASK64
    if value >= _SIGN64:
        value -= 1 << 64
    return value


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
    if kind == 6:  # subcategory <-> base (no runtime representation change)
        return value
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


def _decode_const(const: Mapping[str, Any]) -> Any:
    tag = const["t"]
    if tag == "nil":
        return NIL
    value = const["v"]
    if tag == "fn":
        return FnVal(value)
    if tag == "float":
        return float(value)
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
        self.globals: dict[str, Any] = {}
        self._lazy_cells: dict[str, _LazyCell] = {}
        self._globals_ready = False
        self._init_lock = threading.Lock()
        self._tls = threading.local()
        self.max_call_depth = self.MAX_CALL_DEPTH
        self._stdout = stdout if stdout is not None else sys.stdout
        self._stderr = stderr if stderr is not None else sys.stderr
        self._builtins: dict[str, Any] = {
            BUILTIN_PREFIX + name: getattr(self, "_builtin_" + name)
            for name in BUILTIN_ARITIES
        }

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
        self._execute(function, [])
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

    def _call_value(self, call_stack: list[_Frame], argc: int) -> None:
        frame = call_stack[-1]
        args = self._pop_n(frame, argc)
        callee = self._pop(frame)
        if not isinstance(callee, FnVal):
            raise _data_type_error("call", callee)
        builtin = self._builtins.get(callee.name)
        if builtin is not None:
            self._check_builtin_arity(callee.name, len(args))
            frame.stack.append(builtin(args))
            return
        function = self.functions.get(callee.name)
        if function is None:
            raise BytecodeError(
                f"function {frame.function.name!r}: call to unknown function "
                f"{callee.name!r}"
            )
        if function.params != len(args):
            raise BytecodeError(
                f"function {frame.function.name!r}: {callee.name!r} takes "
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
                    if not isinstance(obj, StructVal):
                        raise _data_type_error("field access", obj)
                    index_value = instruction[1]
                    if not 0 <= index_value < len(obj.fields):
                        raise _bounds_error(index_value, len(obj.fields))
                    stack.append(obj.fields[index_value])
                elif op == OP_FIELD_SET:
                    value = self._pop(frame)
                    obj = self._pop(frame)
                    if not isinstance(obj, StructVal):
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
                else:  # pragma: no cover - validation rejects unknown opcodes
                    raise BytecodeError(f"unhandled opcode {op!r}")
            except LarkinRuntimeError as error:
                self._attach_trace(error, call_stack, ip)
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

    def _builtin_float(self, args: list[Any]) -> Any:
        value = args[0]
        if type(value) is int:
            return float(value)
        if type(value) is float:
            return value
        raise _data_type_error("float", value)


__all__ = [
    "MAX_CALL_DEPTH",
    "NIL",
    "EnumVal",
    "FnVal",
    "IteratorVal",
    "LarkinRuntimeError",
    "RangeVal",
    "StructVal",
    "VM",
    "format_value",
]

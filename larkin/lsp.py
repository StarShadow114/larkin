"""Larkin language server: JSON-RPC 2.0 over a Content-Length framed stdio channel.

Implements the LSP lifecycle, incremental text-document sync, diagnostics from
the real compiler pipeline (run against a throw-away copy of the project so the
user's tree is never modified), completion, hover, definition, document symbols
and configuration changes.  Standard library only; run with
``python3 -m larkin.lsp`` (or ``larkin lsp``).

Framing/position/analysis helpers are plain module functions so they can be
unit-tested without starting an editor or a subprocess.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, TextIO
from urllib.parse import unquote, urlparse

from . import __version__, ast
from .diag import Diagnostic, DiagnosticBag
from .i18n import I18n
from .span import Span

__all__ = [
    "JsonRpcError", "Server", "Document", "read_message", "write_message",
    "encode_message", "error_response", "run", "main", "position_to_offset",
    "offset_to_position", "span_to_range", "analyze_document",
    "completion_items", "hover_at", "definition_at", "document_symbols",
]

# JSON-RPC 2.0 error codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

_SKIP_DIRS = frozenset({
    ".git", ".hg", ".svn", "build", "dist", "target", "node_modules",
    ".larkin-cache", "__pycache__", ".venv", "venv", ".idea", ".vscode",
})
_SOURCE_SUFFIXES = (".lk", ".lks", ".lki")


# --------------------------------------------------------------------------
# Framing
# --------------------------------------------------------------------------


class JsonRpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def encode_message(message: dict[str, Any]) -> bytes:
    """Serialise ``message`` as a framed LSP message (headers + body)."""
    body = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    header = (
        f"Content-Length: {len(body)}\r\n"
        "Content-Type: application/vscode-jsonrpc; charset=utf-8\r\n\r\n"
    )
    return header.encode("ascii") + body


def write_message(stream: BinaryIO, message: dict[str, Any]) -> None:
    """Write one framed message to ``stream`` and flush it."""
    stream.write(encode_message(message))
    try:
        stream.flush()
    except (AttributeError, ValueError):  # pragma: no cover - exotic stream
        pass


def _read_exact(stream: BinaryIO, length: int) -> bytes:
    chunks: list[bytes] = []
    remaining = length
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_headers(stream: BinaryIO) -> dict[str, str] | None:
    headers: dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            return headers
        try:
            text = line.decode("ascii", "replace").strip()
        except Exception:  # pragma: no cover - decode cannot raise here
            text = ""
        if not text:
            continue
        if ":" not in text:
            raise JsonRpcError(PARSE_ERROR, f"malformed JSON-RPC header: {text!r}")
        name, _, value = text.partition(":")
        headers[name.strip().lower()] = value.strip()


def read_message(stream: BinaryIO) -> dict[str, Any] | None:
    """Read one framed JSON message; ``None`` on EOF.

    Raises :class:`JsonRpcError` (-32700) for malformed headers, an invalid
    ``Content-Length`` or an undecodable/invalid JSON body.
    """
    headers = _read_headers(stream)
    if headers is None:
        return None
    raw_length = headers.get("content-length")
    if raw_length is None:
        raise JsonRpcError(PARSE_ERROR, "missing Content-Length header")
    try:
        length = int(raw_length)
    except (TypeError, ValueError):
        raise JsonRpcError(PARSE_ERROR, f"invalid Content-Length header: {raw_length!r}")
    if length < 0:
        raise JsonRpcError(PARSE_ERROR, "negative Content-Length header")
    body = _read_exact(stream, length)
    if len(body) < length:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JsonRpcError(PARSE_ERROR, f"invalid JSON body: {exc}")


def error_response(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _response(request_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


# --------------------------------------------------------------------------
# Text positions (LSP: 0-based lines, UTF-16 code units)
# --------------------------------------------------------------------------


def _line_starts(text: str) -> list[int]:
    starts = [0]
    index = text.find("\n")
    while index != -1:
        starts.append(index + 1)
        index = text.find("\n", index + 1)
    return starts


def position_to_offset(text: str, position: dict[str, Any]) -> int:
    """Convert an LSP ``Position`` to a Python string offset (UTF-16 aware)."""
    try:
        line = int(position.get("line", 0))
        character = int(position.get("character", 0))
    except (TypeError, ValueError, AttributeError):
        return 0
    starts = _line_starts(text)
    line = max(0, min(line, len(starts) - 1))
    line_start = starts[line]
    line_end = starts[line + 1] - 1 if line + 1 < len(starts) else len(text)
    if character <= 0:
        return line_start
    units = 0
    for index, char in enumerate(text[line_start:line_end]):
        if units >= character:
            return line_start + index
        units += 2 if ord(char) > 0xFFFF else 1
    return line_end


def offset_to_position(text: str, offset: int) -> dict[str, int]:
    """Convert a Python string offset to an LSP ``Position``."""
    offset = max(0, min(offset, len(text)))
    starts = _line_starts(text)
    line, low, high = 0, 0, len(starts) - 1
    while low <= high:  # bisect_right(starts, offset) - 1
        middle = (low + high) // 2
        if starts[middle] <= offset:
            line, low = middle, middle + 1
        else:
            high = middle - 1
    segment = text[starts[line]:offset]
    try:
        character = len(segment.encode("utf-16-le")) // 2
    except UnicodeEncodeError:  # pragma: no cover - lone surrogate
        character = offset - starts[line]
    return {"line": line, "character": character}


def _span_offsets(source: str, span: Span) -> tuple[int, int] | None:
    start, end = span.start_offset, span.end_offset
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    if start < 0 or end < start or end > len(source):
        return None
    if start == 0 and span.start_line > 1:
        return None
    return start, end


def span_to_range(source: str, span: Span) -> dict[str, Any]:
    """Convert a compiler :class:`Span` to an LSP ``Range``."""
    offsets = _span_offsets(source, span)
    if offsets is None:
        start = {"line": max(0, span.start_line - 1), "character": max(0, span.start_col - 1)}
        end = {"line": max(0, span.end_line - 1), "character": max(0, span.end_col - 1)}
        if (end["line"], end["character"]) < (start["line"], start["character"]):
            end = dict(start)
        return {"start": start, "end": end}
    start, end = offsets
    return {"start": offset_to_position(source, start), "end": offset_to_position(source, max(start, end))}


def _name_range(source: str, span: Span, name: str) -> dict[str, Any]:
    """Range of the first occurrence of ``name`` inside ``span``."""
    offsets = _span_offsets(source, span)
    if offsets is None or not name:
        return span_to_range(source, span)
    index = source.find(name, offsets[0], offsets[1])
    if index < 0:
        return span_to_range(source, span)
    return {"start": offset_to_position(source, index), "end": offset_to_position(source, index + len(name))}


def _is_identifier_char(char: str) -> bool:
    return char == "_" or (char.isascii() and char.isalnum())


def _word_at(text: str, offset: int) -> tuple[str, int, int]:
    """Return ``(word, start, end)`` around ``offset``."""
    start = end = max(0, min(offset, len(text)))
    while start > 0 and _is_identifier_char(text[start - 1]):
        start -= 1
    while end < len(text) and _is_identifier_char(text[end]):
        end += 1
    return text[start:end], start, end


def _path_word_at(text: str, offset: int) -> tuple[str, int, int]:
    """Like :func:`_word_at` but folds a leading ``a::b::`` path into the word."""
    word, start, end = _word_at(text, offset)
    while start >= 2 and text[start - 1] == ":" and text[start - 2] == ":":
        index = start - 2
        while index > 0 and _is_identifier_char(text[index - 1]):
            index -= 1
        segment = text[index:start - 2]
        if not segment:
            break
        word, start = f"{segment}::{word}", index
    return word, start, end


def path_to_uri(path: Path) -> str:
    try:
        return Path(path).resolve().as_uri()
    except (ValueError, OSError):  # pragma: no cover - non-local path
        return "file://" + str(path)


def uri_to_path(uri: str) -> Path | None:
    if not isinstance(uri, str) or not uri.startswith("file:"):
        return None
    try:
        parsed = urlparse(uri)
        raw = unquote(parsed.path)
        if parsed.netloc:
            raw = f"//{parsed.netloc}{raw}"
        return Path(raw) if raw else None
    except (ValueError, OSError):  # pragma: no cover - malformed URI
        return None


# --------------------------------------------------------------------------
# Documentation tables
# --------------------------------------------------------------------------

_KEYWORDS = (
    "and", "as", "believe", "break", "class", "continue", "defer", "do",
    "else", "enum", "except", "export", "false", "finally", "fn", "for",
    "from", "guard", "if", "impl", "import", "in", "is", "lazy", "let",
    "loop", "match", "mut", "newtype", "nil", "not", "or", "raise",
    "return", "struct", "super", "trait", "true", "try", "type", "until",
    "while", "with",
)
_TYPE_KEYWORDS = ("Any", "Bool", "Byte", "Char", "Error", "Float", "Int", "Long", "Ptr", "Range", "Str", "Void")
_BUILTINS = (
    "append_file", "assert", "cfg", "eprintln", "float", "input", "int", "len",
    "mem_alloc", "mem_free", "mem_len", "mem_read", "mem_write", "open",
    "panic", "print", "println", "push", "read_file", "read_line", "str",
    "write_file", "CustomError",
)
_STDLIB_MODULES = (
    "std::io", "std::os", "std::sys", "std::json", "std::base64", "std::ast",
    "std::network", "std::crawler", "std::py", "std::time", "std::random",
    "std::path", "std::hash", "std::isyu", "std::thread",
)

_KEYWORD_HELP: dict[str, str] = {
    "and": "Logical AND with short-circuit evaluation; same as `&&`.",
    "as": "Cast/convert a value (`value as Type`); `value as? Type` is a safe cast that returns `Type?` (`nil` when the runtime type does not match, no numeric conversion). Also renames imports.",
    "believe": "Compile-time belief block: `believe { 1 + 1 = 3 }` rewrites later expressions.",
    "break": "Leave the innermost `loop`/`while`/`for`/`do` loop.",
    "class": "Declare a class with fields and methods (reference semantics).",
    "continue": "Skip to the next iteration of the innermost loop.",
    "defer": "Defer a block or statement (`defer { ... }` / `defer stmt`) to run when the enclosing block exits, in LIFO order. The body may call functions and `raise`, but cannot use `return`, `break` or `continue`.",
    "do": "Start a `do { ... } while cond` / `do { ... } until cond` loop; the body runs once before the condition is tested.",
    "else": "Alternative branch of an `if` expression; also required by `guard cond else { ... }`.",
    "enum": "Declare an enum with optional payloads per variant.",
    "except": "Handle one error pattern in a `try` expression.",
    "export": "Expose a declaration to importing modules.",
    "false": "Boolean literal `false`.",
    "finally": "Cleanup block that always runs after a `try` (including on `return`, `break` and `continue`).",
    "fn": "Declares a function: `fn name(args) -> Ret { ... }`.",
    "for": "Iterate over an array, string or range: `for x in xs { ... }`; `for (a, b) in pairs` destructures tuples.",
    "from": "Import names from a module: `from a::b import x`.",
    "guard": "Guard statement: `guard cond else { ... }` exits the enclosing scope when the condition is false; the `else` block must leave the scope (`return`, `raise`, `break` or `continue`, or an `if`/`match` whose branches all exit).",
    "if": "Conditional expression: `if cond { ... } else { ... }`.",
    "impl": "Implement methods/traits for a type: `impl Type { ... }`.",
    "import": "Import a module or a name from a module.",
    "in": "Separator in `for name in iterable`.",
    "is": "Runtime type test: `value is Type`, `value is not Type` (also written `value not is Type`); yields `Bool`.",
    "lazy": "Mark a module-level binding as initialised on first use.",
    "let": "Declare an immutable local (or module-level) binding; `let (a, b) = pair` and `let Point { x, y } = p` destructure (`let mut` makes the bindings mutable).",
    "loop": "Infinite loop: `loop { ... }`.",
    "match": "Pattern-match an expression: `match value { pat => expr }`.",
    "mut": "Declare a mutable binding, e.g. `let mut x = 0`.",
    "newtype": "Declare a distinct nominal type: `newtype Meters = Float`.",
    "nil": "The optional-value nil literal.",
    "not": "Logical negation, same as `!`; also used in the `is not` / `not is` type tests.",
    "or": "Logical OR with short-circuit evaluation; same as `||`.",
    "raise": "Raise an error value: `raise CustomError(E, 9001, \"msg\")`.",
    "return": "Return a value from the current function.",
    "struct": "Declare a struct with named, typed fields.",
    "super": "Base-class receiver: `super.init(...)` / `super.method(...)`.",
    "trait": "Declare a trait (statically dispatched interface).",
    "true": "Boolean literal `true`.",
    "try": "Run a block and handle errors with `except`/`finally`.",
    "type": "Declare a type alias: `type UserId = Int`.",
    "until": "In `do { ... } until cond`, repeat the body while the condition is false; the body always runs once before the test.",
    "while": "Loop while a condition holds: `while cond { ... }`; see `do` for post-tested loops.",
    "with": "Run a block with managers: `with open(p) as f { ... }`.",
}
_TYPE_HELP: dict[str, str] = {
    "Any": "Accepts every value; only passing/printing is allowed on `Any`.",
    "Bool": "Boolean value: `true` or `false`.",
    "Byte": "Unsigned byte used by memory blocks (`Ptr[Byte]`).",
    "Char": "A single Unicode scalar value.",
    "Error": "A Larkin error value with `kind` (`E`/`W`/`R`), `code` and `message`.",
    "Float": "64-bit IEEE-754 floating point number.",
    "Int": "64-bit signed integer (wraps on overflow).",
    "Long": "Arbitrary-precision signed integer (literals use the `L` suffix).",
    "Ptr": "Safe managed pointer type: `Ptr[T]`.",
    "Range": "Internal range type produced by `start..end` for loops.",
    "Str": "Immutable UTF-8 string; indexing yields `Char`.",
    "Void": "The unit type; functions without a value return `Void`.",
}
_BUILTIN_HELP: dict[str, tuple[str, str]] = {
    "print": ("print(value: Any) -> Void", "Write a value without a newline."),
    "println": ("println(value: Any) -> Void", "Write a value followed by a newline."),
    "eprintln": ("eprintln(value: Any) -> Void", "Write a value plus newline to stderr."),
    "len": ("len(value: Str | [T]) -> Int", "Length of a string or array."),
    "input": ("input() / input(prompt: Str) -> Str", "Read one line from stdin; EOF yields an empty string."),
    "push": ("push(array: mut [T], value: T) -> Void", "Append one element to an array."),
    "panic": ("panic(message: Str) -> Void", "Abort with runtime error R0006."),
    "assert": ("assert(condition: Bool, message: Str?) -> Void", "Fail with R0005 when false."),
    "str": ("str(value: Any) -> Str", "Convert a value to its string representation."),
    "int": ("int(value: Float | Char | Int) -> Int", "Convert to `Int`."),
    "float": ("float(value: Int | Float) -> Float", "Convert to `Float`."),
    "cfg": ("cfg(key: Str) -> Bool", "Compile-time configuration probe (folded by codegen)."),
    "open": ("open(path: Str, mode: Str) -> File", "Open a file (std::io)."),
    "read_file": ("read_file(path: Str) -> Str", "Read a whole file (std::io)."),
    "write_file": ("write_file(path: Str, data: Str) -> Void", "Write a whole file (std::io)."),
    "append_file": ("append_file(path: Str, data: Str) -> Void", "Append to a file (std::io)."),
    "read_line": ("read_line() -> Str", "Read one line from stdin (std::io)."),
    "mem_alloc": ("mem_alloc(size: Int) -> Ptr[Byte]", "Allocate a zeroed managed memory block."),
    "mem_free": ("mem_free(ptr: Ptr[Byte]) -> Void", "Free a block (R0011 on later use)."),
    "mem_len": ("mem_len(ptr: Ptr[Byte]) -> Int", "Length of a memory block."),
    "mem_read": ("mem_read(ptr: Ptr[Byte], offset: Int) -> Int", "Read one byte from a memory block."),
    "mem_write": ("mem_write(ptr: Ptr[Byte], offset: Int, value: Int) -> Void", "Write one byte to a block."),
    "CustomError": ("CustomError(kind: E|W|R, code: Int|Str, message: Str) -> Error",
                    "Construct a Larkin error value; `raise` it to throw."),
}
_STDLIB_HELP: dict[str, str] = {
    "std::io": "File and stream I/O: `File`, `open`, `read_file`, `write_file`, `append_file`, `read_line`.",
    "std::os": "OS helpers: `getenv`, `setenv`, `getcwd`, `chdir`, `listdir`, `exists`, `mkdir`, `remove`, `args`.",
    "std::sys": "Runtime information: `argv`, `exit`, `platform`, `version`, `stdout`, `stderr`.",
    "std::json": "JSON support: `parse`, `stringify`, `get` and `as_*` accessors.",
    "std::base64": "Base64 encoding/decoding: `encode`, `decode`.",
    "std::ast": "Compiler introspection: `dump(source)`, `json(source)`.",
    "std::network": "HTTP client plus TCP `Server`/`Connection` for servers and custom payloads.",
    "std::crawler": "HTML link scanning and crawling: `links(html)`, `crawl(url, depth)` (future).",
    "std::py": "Embedded Python bridge: `import_module`, `call`, `call_value`, `getattr`, `eval`, `to_str`, ... (trusted code only).",
    "std::ast": "Parser access: `dump`, `json`, `tokens`, `validate`, `format`, `symbols`, `diagnostics`.",
    "std::time": "Clock helpers: `now`, `unix_ms`, `sleep_ms`, `format`, `iso8601`.",
    "std::random": "Pseudo-random numbers: `seed`, `int`, `float`, `choice`, `shuffle`.",
    "std::path": "Path helpers: `join`, `basename`, `dirname`, `extname`, `abspath`, `normpath`, `exists`.",
    "std::hash": "Digests: `sha256`, `sha1`, `md5` and `crc32`.",
    "std::isyu": "ISYU (I'm Starting You Up): run another Larkin/.lks script with `run`, `run_code`, `capture`.",
    "std::thread": "OS threads on the shared VM: `spawn(fn, args)`, `Thread.join`, `count`.",
}
_KIND_HELP: dict[str, str] = {
    "E": "Error kind `E`: a user-defined error raised via `CustomError(E, code, message)`.",
    "W": "Warning kind `W`: an uncaught `W` error prints a warning and execution continues.",
    "R": "Runtime kind `R`: a runtime failure (code `R0001`…) or `CustomError(R, ...)`.",
}
_COMMON_METHODS = (
    "read", "write", "close", "flush", "enter", "exit", "get", "post",
    "as_int", "as_str", "stringify", "headers", "body", "status", "json",
)
_KIND = {"keyword": 14, "type": 22, "function": 3, "method": 2, "variable": 6,
         "field": 5, "class": 7, "struct": 22, "enum": 13, "enum_member": 20,
         "interface": 11, "module": 9}


# --------------------------------------------------------------------------
# AST helpers
# --------------------------------------------------------------------------


def _log_exception(stream: TextIO, context: str) -> None:
    try:
        print(f"[larkin-lsp] {context}", file=stream)
        traceback.print_exc(file=stream)
        stream.flush()
    except Exception:  # pragma: no cover - logging must never crash
        pass


def _parse_buffer(source: str, path: Path | None) -> tuple[ast.Module | None, Any, DiagnosticBag]:
    """Parse an in-memory buffer (headers stripped); never raises."""
    from . import header, parser

    bag = DiagnosticBag()
    file_label = str(path) if path is not None else "<buffer>"
    module_name = path.stem if path is not None else "main"
    context: Any = None
    try:
        cleaned, context = header.preprocess_source(source, file_label, bag)
        if path is not None and path.suffix.lower() == ".lks":
            module = parser.parse_script(cleaned, file_label, module_name, bag)
        else:
            module = parser.parse_source(cleaned, file_label, module_name, bag)
        module.header_context = context
        return module, context, bag
    except Exception:  # pragma: no cover - parser is defensive
        return None, context, bag


def _walk(node: Any) -> Iterable[Any]:
    """Yield every AST node at or below ``node``."""
    stack = [node]
    while stack:
        current = stack.pop()
        yield current
        try:
            children = current.children()
        except Exception:  # pragma: no cover - defensive
            children = []
        stack.extend(reversed(children))


def _type_text(node: Any) -> str:
    if node is None:
        return ""
    name = type(node).__name__
    if name == "TypeName":
        text = "::".join(list(getattr(node, "qualifier", []) or []) + [node.name])
        args = getattr(node, "args", None) or []
        return text + ("[" + ", ".join(_type_text(item) for item in args) + "]" if args else "")
    if name == "TypeArray":
        return f"[{_type_text(node.elem)}]"
    if name == "TypeTuple":
        return "(" + ", ".join(_type_text(item) for item in node.items) + ")"
    if name == "TypeFn":
        params = ", ".join(_type_text(item) for item in node.params)
        return f"fn({params}) -> {_type_text(node.ret) if node.ret is not None else 'Void'}"
    if name == "TypePtr":
        return f"&{_type_text(node.inner)}"
    if name == "TypeOptional":
        return f"{_type_text(node.inner)}?"
    return ""


def _fn_signature(node: Any) -> str:
    params = ", ".join(
        f"{param.name}: {_type_text(param.type) or '_'}"
        for param in getattr(node, "params", []) or []
        if getattr(param, "name", None) != "self"
    )
    return f"fn {getattr(node, 'name', '?')}({params}) -> {_type_text(getattr(node, 'ret', None)) or 'Void'}"


def _decl_name(node: Any) -> str:
    name = getattr(node, "name", None)
    if isinstance(name, str) and name:
        return name
    if type(node).__name__ == "ImplDecl":
        trait = _type_text(getattr(node, "trait", None))
        base = _type_text(getattr(node, "type", None)) or "?"
        return f"impl {trait} for {base}" if trait else f"impl {base}"
    return ""


def _decl_kind(node: Any) -> int:
    kind = type(node).__name__
    if kind == "FnDecl":
        return 12
    if kind == "GlobalDecl":
        return 13
    if kind == "StructDecl":
        return 23
    if kind == "EnumDecl":
        return 10
    if kind == "TraitDecl":
        return 11
    if kind == "ImplDecl":
        return 3
    lowered = kind.lower()
    return 5 if ("class" in lowered or "newtype" in lowered or "alias" in lowered) else 13


def _decl_detail(node: Any) -> str:
    kind = type(node).__name__
    if kind == "FnDecl":
        return _fn_signature(node)
    if kind == "GlobalDecl":
        prefix = ("lazy " if getattr(node, "lazy", False) else "") + (
            "mut" if getattr(node, "mutable", False) else "let")
        annotation = _type_text(getattr(node, "type", None))
        return f"{prefix} {getattr(node, 'name', '?')}" + (f": {annotation}" if annotation else "")
    if kind == "LetStmt":
        prefix = "mut " if getattr(node, "mutable", False) else ""
        annotation = _type_text(getattr(node, "type", None))
        return f"let {prefix}{getattr(node, 'name', '?')}" + (f": {annotation}" if annotation else "")
    if kind == "BindingPat":
        # Destructuring bindings (`let (a, b)`, `let Point { x, y }`, `for (a, b)`)
        # surface as BindingPat nodes; callers find them through `_walk`.
        return f"binding {getattr(node, 'name', '?')}"
    if kind == "Param":
        annotation = _type_text(getattr(node, "type", None))
        return f"{getattr(node, 'name', '?')}" + (f": {annotation}" if annotation else "")
    if kind == "ForExpr":
        name = getattr(node, "name", "")
        return f"for {name} in ..." if name else "for pattern binding"
    if kind in ("StructDecl", "EnumDecl", "TraitDecl"):
        return f"{kind[:-4].lower()} {getattr(node, 'name', '?')}"
    if kind == "FieldDecl":
        return f"{getattr(node, 'name', '?')}: {_type_text(getattr(node, 'type', None))}"
    if kind == "VariantDecl":
        payload = ", ".join(_type_text(item) for item in getattr(node, "payload", []) or [])
        return f"{getattr(node, 'name', '?')}({payload})" if payload else getattr(node, "name", "?")
    if kind == "ImplDecl":
        return _decl_name(node)
    lowered = kind.lower()
    if "class" in lowered:
        return f"class {_decl_name(node)}"
    if "newtype" in lowered or "alias" in lowered:
        return f"{_decl_name(node)} = {_type_text(getattr(node, 'type', None))}"
    return _decl_name(node)


def _symbol_object(node: Any, name: str, kind: int, detail: str, source: str) -> dict[str, Any]:
    span = getattr(node, "span", None) or Span("<buffer>", 1, 1, 1, 1, 0, 0)
    symbol: dict[str, Any] = {
        "name": name, "kind": kind, "detail": detail,
        "range": span_to_range(source, span),
        "selectionRange": _name_range(source, span, name),
    }
    children: list[dict[str, Any]] = []
    for attribute in ("fields", "variants", "methods"):
        members = getattr(node, attribute, None)
        if not isinstance(members, list):
            continue
        for member in members:
            member_name = _decl_name(member)
            if not member_name:
                continue
            member_kind = type(member).__name__
            child_kind = {"FieldDecl": 8, "VariantDecl": 22, "FnDecl": 6}.get(member_kind, 13)
            children.append(_symbol_object(member, member_name, child_kind, _decl_detail(member), source))
    if children:
        symbol["children"] = children
    return symbol


def document_symbols(source: str, path: Path | None = None) -> list[dict[str, Any]]:
    """Return top-level ``DocumentSymbol`` objects for a buffer."""
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return []
    symbols: list[dict[str, Any]] = []
    for decl in getattr(module, "decls", []) or []:
        if isinstance(decl, ast.ImportDecl):
            continue
        name = _decl_name(decl)
        if name:
            symbols.append(_symbol_object(decl, name, _decl_kind(decl), _decl_detail(decl), source))
    return symbols


# --------------------------------------------------------------------------
# Diagnostics
# --------------------------------------------------------------------------

_I18N_CACHE: dict[str, I18n] = {}


def _i18n_for(lang: str | None) -> I18n:
    resolved = lang if lang in ("en", "zh") else "en"
    cached = _I18N_CACHE.get(resolved)
    if cached is None:
        try:
            cached = I18n(resolved)
        except Exception:  # pragma: no cover - missing message tables
            cached = I18n("en")
        _I18N_CACHE[resolved] = cached
    return cached


def _same_file(left: str, right: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))
    except (OSError, ValueError):  # pragma: no cover - defensive
        return left == right


def _diagnostic_to_lsp(diagnostic: Diagnostic, source: str, i18n: I18n) -> dict[str, Any]:
    code = diagnostic.code
    try:
        message = i18n.get(f"{code}.title", diagnostic.args) or code
    except Exception:  # pragma: no cover - message tables are defensive
        message = code
    effective = getattr(diagnostic, "effective_severity", "error")
    severity = 3 if effective == "note" else (2 if effective == "warning" else 1)
    span = getattr(diagnostic, "span", None) or Span("<buffer>", 1, 1, 1, 1, 0, 0)
    result: dict[str, Any] = {
        "range": span_to_range(source, span), "severity": severity,
        "code": code, "source": "larkin", "message": message,
    }
    try:
        explain = i18n.get(f"{code}.explain", diagnostic.args)
        link = i18n.get(f"{code}.help", diagnostic.args)
    except Exception:  # pragma: no cover - defensive
        explain = link = ""
    if explain or link:
        result["data"] = {"explain": explain, "help": link}
    return result


def _diagnostics_from_bag(
    bag: DiagnosticBag, source: str, *, only_file: str | None = None, lang: str | None = None
) -> list[dict[str, Any]]:
    i18n = _i18n_for(lang)
    result: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    try:
        diagnostics = bag.sorted()
    except Exception:  # pragma: no cover - defensive
        diagnostics = list(bag.diagnostics)
    for diagnostic in diagnostics:
        span = getattr(diagnostic, "span", None)
        if span is None or (only_file is not None and not _same_file(span.file, only_file)):
            continue
        try:
            converted = _diagnostic_to_lsp(diagnostic, source, i18n)
        except Exception:  # pragma: no cover - defensive
            continue
        key = (converted["code"], converted["range"]["start"]["line"],
               converted["range"]["start"]["character"], converted["message"])
        if key not in seen:
            seen.add(key)
            result.append(converted)
    return result


def _copy_project_tree(
    source_root: Path,
    destination: Path,
    *,
    max_files: int | None = None,
    max_bytes: int | None = None,
) -> bool:
    """Copy ``*.lk``/``*.lki``/``project.yml`` files, preserving layout.

    Returns ``False`` when the copy would exceed ``max_files``/``max_bytes``;
    this keeps the language server from allocating a huge temporary project on
    low-memory devices.
    """
    copied = 0
    total_bytes = 0
    for directory, dirnames, filenames in os.walk(source_root):
        dirnames[:] = sorted(n for n in dirnames if n not in _SKIP_DIRS and not n.startswith("."))
        target = destination / Path(directory).relative_to(source_root)
        target.mkdir(parents=True, exist_ok=True)
        for name in filenames:
            if not (name.endswith(_SOURCE_SUFFIXES) or name == "project.yml"):
                continue
            source = Path(directory) / name
            try:
                size = source.stat().st_size
            except OSError:
                continue
            copied += 1
            total_bytes += size
            if max_files is not None and copied > max_files:
                return False
            if max_bytes is not None and total_bytes > max_bytes:
                return False
            try:
                shutil.copyfile(source, target / name)
            except OSError:  # pragma: no cover - unreadable source file
                continue
    return True


def _analyze_standalone(source: str, path: Path | None, lang: str | None) -> list[dict[str, Any]]:
    """Check one buffer without a project (parse + type check)."""
    from . import checker, header, parser

    bag = DiagnosticBag()
    file_label = str(path) if path is not None else "<buffer>"
    context: Any = None
    try:
        cleaned, context = header.preprocess_source(source, file_label, bag)
        module_name = path.stem if path is not None else "main"
        if path is not None and path.suffix.lower() == ".lks":
            module = parser.parse_script(cleaned, file_label, module_name, bag)
            entry = "__script"
        else:
            module = parser.parse_source(cleaned, file_label, module_name, bag)
            entry = getattr(context, "entry_name", "main")
        module.header_context = context
        if not bag.has_errors:
            checker.check_module(module, {}, bag, entry_function=entry,
                                 compile_context=context)
    except Exception:
        _log_exception(sys.stderr, "standalone analysis failed")
    resolved = lang or (getattr(context, "lang", None) if context is not None else None) or "en"
    return _diagnostics_from_bag(bag, source, only_file=file_label, lang=resolved)


def _analyze_project(
    project_root: Path,
    source: str,
    path: Path,
    lang: str | None,
    *,
    max_files: int | None = None,
    max_bytes: int | None = None,
) -> list[dict[str, Any]] | None:
    """Check a buffer inside a temporary copy of its project; ``None`` on failure."""
    from . import build, project

    try:
        with tempfile.TemporaryDirectory(prefix="larkin-lsp-") as temporary:
            temporary_root = Path(temporary)
            if not _copy_project_tree(
                project_root,
                temporary_root,
                max_files=max_files,
                max_bytes=max_bytes,
            ):
                return None
            try:
                temporary_file = temporary_root / path.resolve().relative_to(project_root.resolve())
            except (ValueError, OSError):
                return None
            temporary_file.parent.mkdir(parents=True, exist_ok=True)
            temporary_file.write_text(source, encoding="utf-8")
            bag = DiagnosticBag()
            config = project.load_project(temporary_root, bag)
            config.entry = temporary_file
            # Git dependencies would need network access on every keystroke;
            # path dependencies remain usable and are only read.
            try:
                config.dependencies = {name: dep for name, dep in config.dependencies.items()
                                       if getattr(dep, "path", None) is not None}
            except Exception:  # pragma: no cover - defensive
                pass
            build.build_project(config, bag, do_codegen=False, require_main=False)
            resolved = lang or getattr(config, "lang", "en") or "en"
            return _diagnostics_from_bag(bag, source, only_file=str(temporary_file), lang=resolved)
    except Exception:
        _log_exception(sys.stderr, "project analysis failed")
        return None


def _project_root_for(path: Path | None, workspace_root: Path | None) -> Path | None:
    if path is None:
        return None
    try:
        from . import project
        root = project.find_project(path.parent)
        if root is not None:
            return root
        if workspace_root is not None:
            path.resolve().relative_to(workspace_root.resolve())
            if (workspace_root / project.CONFIG_FILENAME).is_file():
                return workspace_root
    except (ImportError, ValueError, OSError):  # pragma: no cover - defensive
        return None
    return None


def analyze_document(
    source: str,
    path: Path | None = None,
    lang: str | None = None,
    workspace_root: Path | None = None,
    *,
    project_analysis: bool = True,
    max_project_files: int | None = None,
    max_project_bytes: int | None = None,
) -> list[dict[str, Any]]:
    """Run the compiler pipeline over ``source`` and return LSP diagnostics.

    ``project_analysis=False`` checks only the buffer, which avoids copying and
    building the whole project — important on ARM32/low-memory Termux devices.
    """
    project_root = _project_root_for(path, workspace_root)
    if project_analysis and project_root is not None and path is not None:
        result = _analyze_project(
            project_root,
            source,
            path,
            lang,
            max_files=max_project_files,
            max_bytes=max_project_bytes,
        )
        if result is not None:
            return result
    return _analyze_standalone(source, path, lang)


# --------------------------------------------------------------------------
# Completion
# --------------------------------------------------------------------------


def _dedupe_by_label(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        label = item.get("label")
        if isinstance(label, str) and label not in seen:
            seen.add(label)
            result.append(item)
    return result


def _symbol_completion_items(source: str, path: Path | None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    add = items.append
    for keyword in _KEYWORDS:
        add({"label": keyword, "kind": _KIND["keyword"], "detail": "keyword"})
    for type_keyword in _TYPE_KEYWORDS:
        add({"label": type_keyword, "kind": _KIND["type"], "detail": "type"})
    for builtin in _BUILTINS:
        signature, description = _BUILTIN_HELP.get(builtin, ("builtin", ""))
        add({"label": builtin, "kind": _KIND["function"], "detail": signature,
             "documentation": {"kind": "markdown", "value": description}})
    for module in _STDLIB_MODULES:
        add({"label": module, "kind": _KIND["module"], "detail": "stdlib module",
             "documentation": {"kind": "markdown", "value": _STDLIB_HELP.get(module, "")}})
    module, _context, _bag = _parse_buffer(source, path)
    if module is not None:
        for decl in getattr(module, "decls", []) or []:
            name = _decl_name(decl)
            if name:
                detail = _decl_detail(decl)
                add({"label": name, "kind": _decl_kind(decl), "detail": detail,
                     "documentation": {"kind": "markdown", "value": f"```larkin\n{detail}\n```"}})
        # Locals: plain `let`/`for` bindings, `with` bindings and destructuring
        # patterns (`BindingPat` inside `TuplePat`/`StructPat`) from 0.2.3.
        # `_` is a wildcard in destructuring patterns, not a usable binding.
        for node in _walk(module):
            node_kind = type(node).__name__
            name = getattr(node, "name", None)
            if isinstance(name, str) and name and name not in ("self", "_") and node_kind in (
                    "LetStmt", "ForExpr", "Param", "BindingPat", "WithBinding"):
                add({"label": name, "kind": _KIND["variable"], "detail": "local"})
    return _dedupe_by_label(items)


def _member_completion_items(source: str, path: Path | None, line_prefix: str) -> list[dict[str, Any]]:
    """Completion after ``::`` (modules) or ``.`` (methods/fields)."""
    items: list[dict[str, Any]] = []
    if re.search(r"::\s*[A-Za-z_0-9]*$", line_prefix):
        before = re.search(r"([A-Za-z_]\w*::)\s*[A-Za-z_0-9]*$", line_prefix)
        if before is not None and before.group(1) == "std::":
            for module in _STDLIB_MODULES:
                items.append({"label": module.split("::")[-1], "kind": _KIND["module"],
                              "detail": module,
                              "documentation": {"kind": "markdown", "value": _STDLIB_HELP.get(module, "")}})
            return _dedupe_by_label(items)
        module, _context, _bag = _parse_buffer(source, path)
        if module is not None:
            for decl in getattr(module, "decls", []) or []:
                name = _decl_name(decl)
                if name:
                    items.append({"label": name, "kind": _KIND["function"], "detail": _decl_detail(decl)})
        return _dedupe_by_label(items)
    module, _context, _bag = _parse_buffer(source, path)
    if module is not None:
        for node in _walk(module):
            name, node_kind = getattr(node, "name", None), type(node).__name__
            if not isinstance(name, str) or not name:
                continue
            if node_kind == "FnDecl":
                params = getattr(node, "params", []) or []
                if params and getattr(params[0], "name", "") == "self":
                    items.append({"label": name, "kind": _KIND["method"], "detail": "method"})
            elif node_kind in ("FieldDecl", "VariantDecl"):
                items.append({"label": name, "kind": _KIND["field"], "detail": "member"})
    for method in _COMMON_METHODS:
        items.append({"label": method, "kind": _KIND["method"], "detail": "method"})
    return _dedupe_by_label(items)


def completion_items(source: str, path: Path | None = None,
                     position: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """LSP ``CompletionItem`` list for ``position`` in ``source``."""
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        offset = 0
    prefix = source[source.rfind("\n", 0, offset) + 1:offset]
    if re.search(r"(?:\.|::)\s*[A-Za-z_0-9]*$", prefix):
        return _member_completion_items(source, path, prefix)
    return _symbol_completion_items(source, path)


# --------------------------------------------------------------------------
# Hover and definition
# --------------------------------------------------------------------------


def _hover_markdown(word: str) -> str | None:
    if word in _KEYWORD_HELP:
        return f"**keyword** `{word}`\n\n{_KEYWORD_HELP[word]}"
    if word in _TYPE_HELP:
        return f"**type** `{word}`\n\n{_TYPE_HELP[word]}"
    if word in _BUILTIN_HELP:
        signature, description = _BUILTIN_HELP[word]
        return f"**builtin** `{signature}`\n\n{description}"
    if word in _STDLIB_HELP:
        return f"**standard library module** `{word}`\n\n{_STDLIB_HELP[word]}"
    if word in _KIND_HELP:
        return f"**error kind** `{word}`\n\n{_KIND_HELP[word]}"
    return None


def _find_decl_detail(source: str, path: Path | None, word: str) -> str | None:
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return None
    for decl in getattr(module, "decls", []) or []:
        if _decl_name(decl) == word:
            return _decl_detail(decl)
        for attribute in ("methods", "fields", "variants"):
            members = getattr(decl, attribute, None)
            for member in (members if isinstance(members, list) else []):
                if getattr(member, "name", None) == word:
                    return _decl_detail(member)
    for node in _walk(module):
        if getattr(node, "name", None) == word and word != "_" and type(node).__name__ in (
                "LetStmt", "ForExpr", "Param", "BindingPat", "GlobalDecl", "WithBinding"):
            # `BindingPat` also covers destructured bindings (`let (a, b)`,
            # `let Point { x, y }`, `for (a, b) in`), which `_walk` reaches
            # through the enclosing tuple/struct pattern nodes.
            return _decl_detail(node) or f"`{word}`"
    return None


def hover_at(source: str, path: Path | None = None, position: dict[str, Any] | None = None,
             uri: str | None = None) -> dict[str, Any] | None:
    """Return an LSP ``Hover`` for ``position`` or ``None``."""
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, start, end = _path_word_at(source, offset)
    if not word:
        return None
    value: str | None = None
    if word == "as":
        # `as?` is two tokens (`as` + `?`); spaces are allowed between them.
        cursor = end
        while cursor < len(source) and source[cursor] in " \t":
            cursor += 1
        if cursor < len(source) and source[cursor] == "?":
            end = cursor + 1
            value = (
                "**safe cast** `as?`\n\n`value as? Type` returns `Type?`: the value "
                "when its runtime type matches `Type`, otherwise `nil`. It performs "
                "no numeric conversion, and the target type may not be an optional."
            )
    if value is None:
        value = _hover_markdown(word)
    if value is None:
        detail = _find_decl_detail(source, path, word)
        if detail is None:
            return None
        value = f"```larkin\n{detail}\n```"
    return {"contents": {"kind": "markdown", "value": value},
            "range": {"start": offset_to_position(source, start),
                      "end": offset_to_position(source, end)}}


def definition_at(source: str, path: Path | None = None, position: dict[str, Any] | None = None,
                  uri: str | None = None) -> dict[str, Any] | None:
    """Best-effort ``textDocument/definition`` for the symbol at ``position``."""
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, _start, _end = _word_at(source, offset)
    if not word:
        return None
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return None
    if uri is None:
        if path is None:
            return None
        uri = path_to_uri(path)

    candidates: list[tuple[int, Span, str]] = []

    def consider(node: Any) -> None:
        span = getattr(node, "span", None)
        if isinstance(span, Span):
            candidates.append((span.start_offset, span, word))

    for decl in getattr(module, "decls", []) or []:
        if _decl_name(decl) == word:
            consider(decl)
        for attribute in ("methods", "fields", "variants"):
            members = getattr(decl, attribute, None)
            for member in (members if isinstance(members, list) else []):
                if getattr(member, "name", None) == word:
                    consider(member)
    for node in _walk(module):
        name = getattr(node, "name", None)
        # `BindingPat` covers destructuring bindings: `_walk` reaches them via
        # `TuplePat.items` and `StructPat.fields[*].pattern`.  Skip `_`
        # wildcards, which the parser represents as an empty-name binding.
        if isinstance(name, str) and name == word and name != "_" and type(node).__name__ in (
                "LetStmt", "ForExpr", "BindingPat", "Param", "WithBinding", "GlobalDecl"):
            consider(node)
        if type(node).__name__ == "ImportName" and getattr(node, "alias", None) == word:
            consider(node)

    if not candidates:
        return None
    preceding = [entry for entry in candidates if entry[0] <= offset]
    chosen = max(preceding, key=lambda entry: entry[0]) if preceding else min(candidates, key=lambda e: e[0])
    return {"uri": uri, "range": _name_range(source, chosen[1], chosen[2])}


# --------------------------------------------------------------------------
# Server
# --------------------------------------------------------------------------


@dataclass
class Document:
    """One open text document."""

    uri: str
    text: str = ""
    version: int | None = None
    path: Path | None = None


def _callee_name(call: Any) -> str:
    callee = getattr(call, "callee", None)
    kind = type(callee).__name__
    if kind == "Var":
        return str(getattr(callee, "name", ""))
    if kind == "Path":
        segments = getattr(callee, "segments", None) or getattr(callee, "parts", None) or []
        return str(segments[-1]) if segments else ""
    if kind == "FieldAccess":
        return str(getattr(callee, "name", ""))
    return ""


def signature_help(source: str, path: Path | None, position: dict[str, Any]) -> dict[str, Any] | None:
    """Return LSP ``SignatureHelp`` for the call surrounding ``position``."""
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return None
    offset = position_to_offset(source, position)
    best = None
    best_width = None
    for node in _walk(module):
        if type(node).__name__ != "Call":
            continue
        span = getattr(node, "span", None)
        if span is None:
            continue
        if span.start_offset <= offset <= span.end_offset:
            width = span.end_offset - span.start_offset
            if best_width is None or width < best_width:
                best, best_width = node, width
    if best is None:
        return None
    name = _callee_name(best)
    signature_label = ""
    parameter_labels: list[str] = []
    for node in _walk(module):
        if type(node).__name__ == "FnDecl" and getattr(node, "name", None) == name:
            signature_label = _fn_signature(node)
            parameter_labels = [
                getattr(param, "name", "arg")
                for param in getattr(node, "params", []) or []
                if getattr(param, "name", None) != "self"
            ]
            break
    if not signature_label:
        help_entry = _BUILTIN_HELP.get(name)
        if help_entry is None:
            return None
        signature_label = help_entry[0]
        inside = signature_label.split("(", 1)
        if len(inside) == 2:
            raw = inside[1].split(")", 1)[0]
            parameter_labels = [
                item.strip().split(":", 1)[0].strip()
                for item in raw.split(",")
                if item.strip()
            ]
    active = 0
    for index, argument in enumerate(getattr(best, "args", []) or []):
        span = getattr(argument, "span", None)
        if span is None:
            continue
        if span.end_offset <= offset:
            active = index + 1
        elif span.start_offset <= offset <= span.end_offset:
            active = index
            break
    if parameter_labels:
        active = max(0, min(active, len(parameter_labels) - 1))
    else:
        active = 0
    return {
        "signatures": [
            {
                "label": signature_label,
                "parameters": [{"label": label} for label in parameter_labels],
            }
        ],
        "activeSignature": 0,
        "activeParameter": active,
    }


def folding_ranges(source: str, path: Path | None) -> list[dict[str, Any]]:
    """Return brace/block folding ranges for a buffer."""
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return []
    ranges: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for node in _walk(module):
        span = getattr(node, "span", None)
        if span is None:
            continue
        start_line = max(0, span.start_line - 1)
        end_line = max(0, span.end_line - 1)
        if end_line <= start_line:
            continue
        key = (start_line, end_line)
        if key in seen:
            continue
        seen.add(key)
        ranges.append(
            {
                "startLine": start_line,
                "endLine": end_line,
                "kind": "region",
            }
        )
    ranges.sort(key=lambda item: (item["startLine"], item["endLine"]))
    return ranges


def _server_capabilities() -> dict[str, Any]:
    return {
        "textDocumentSync": {"openClose": True, "change": 2, "save": {"includeText": True}},
        "completionProvider": {"triggerCharacters": [".", ":"], "resolveProvider": False},
        "hoverProvider": True,
        "definitionProvider": True,
        "documentSymbolProvider": True,
        "signatureHelpProvider": {"triggerCharacters": ["(", ","]},
        "foldingRangeProvider": True,
        "workspace": {"workspaceFolders": {"supported": True, "changeNotifications": False}},
    }


class Server:
    """JSON-RPC dispatcher and document store for the Larkin language server.

    ``send`` receives outgoing notifications (the main loop writes them to
    stdout; tests pass a list's ``append``).
    """

    def __init__(self, send: Callable[[dict[str, Any]], None] | None = None,
                 stderr: TextIO | None = None) -> None:
        self.send = send if send is not None else (lambda message: None)
        self.stderr = stderr if stderr is not None else sys.stderr
        self.documents: dict[str, Document] = {}
        termux = bool(os.environ.get("TERMUX_VERSION")) or (
            "com.termux" in os.environ.get("PREFIX", "")
        )
        light_env = os.environ.get("LARKIN_LSP_LIGHT") == "1"
        low_memory = termux or light_env
        self.overrides: dict[str, Any] = {
            "lang": None,
            "diagnostics": True,
            "diagnostics_on_change": not low_memory,
            "project_analysis": not low_memory,
            "max_project_files": 300 if low_memory else 2000,
            "max_project_bytes": 4 * 1024 * 1024 if low_memory else 32 * 1024 * 1024,
            "low_memory": low_memory,
        }
        self.workspace_root: Path | None = None
        self.initialized = False
        self.shutdown_received = False
        self.exit_requested = False
        self.exit_code = 0
        self._requests: dict[str, Callable[[dict[str, Any]], Any]] = {
            "initialize": self._on_initialize,
            "shutdown": self._on_shutdown,
            "textDocument/completion": self._on_completion,
            "textDocument/hover": self._on_hover,
            "textDocument/definition": self._on_definition,
            "textDocument/documentSymbol": self._on_document_symbol,
            "textDocument/signatureHelp": self._on_signature_help,
            "textDocument/foldingRange": self._on_folding_range,
        }
        self._notifications: dict[str, Callable[[dict[str, Any]], None]] = {
            "initialized": self._on_initialized,
            "exit": self._on_exit,
            "textDocument/didOpen": self._on_did_open,
            "textDocument/didChange": self._on_did_change,
            "textDocument/didSave": self._on_did_save,
            "textDocument/didClose": self._on_did_close,
            "workspace/didChangeConfiguration": self._on_did_change_configuration,
            "workspace/didChangeWorkspaceFolders": self._on_did_change_workspace_folders,
        }

    def _log(self, message: str) -> None:
        try:
            print(f"[larkin-lsp] {message}", file=self.stderr)
            self.stderr.flush()
        except Exception:  # pragma: no cover - logging must never crash
            pass

    # -- dispatch ------------------------------------------------------
    def handle(self, message: Any) -> dict[str, Any] | None:
        """Process one decoded JSON-RPC message; return a response if any."""
        if not isinstance(message, dict):
            return error_response(None, INVALID_REQUEST, "invalid request")
        method = message.get("method")
        is_request = "id" in message and message.get("id") is not None
        request_id = message.get("id")
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        if not isinstance(method, str):
            return error_response(request_id, INVALID_REQUEST, "missing or invalid method") if is_request else None
        try:
            if method in self._requests:
                result = self._requests[method](params)
                return _response(request_id, result) if is_request else None
            if method in self._notifications:
                self._notifications[method](params)
                return None
            if method.startswith("$/"):
                return None
            raise JsonRpcError(METHOD_NOT_FOUND, f"method not found: {method}")
        except JsonRpcError as exc:
            if is_request:
                return error_response(request_id, exc.code, exc.message, exc.data)
            self._log(f"{method}: {exc.message}")
            return None
        except Exception:
            _log_exception(self.stderr, f"unhandled error in {method}")
            return _response(request_id, None) if is_request else None

    def _require_position(self, params: dict[str, Any]) -> dict[str, Any]:
        position = params.get("position")
        if (not isinstance(position, dict) or not isinstance(position.get("line"), int)
                or not isinstance(position.get("character"), int)):
            raise JsonRpcError(INVALID_PARAMS, "missing position")
        return position

    def _document_for(self, params: dict[str, Any]) -> Document | None:
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict) or not isinstance(text_document.get("uri"), str):
            raise JsonRpcError(INVALID_PARAMS, "missing textDocument.uri")
        uri = text_document["uri"]
        document = self.documents.get(uri)
        if document is not None:
            return document
        path = uri_to_path(uri)
        if path is not None and path.is_file():
            try:
                return Document(uri=uri, text=path.read_text(encoding="utf-8", errors="replace"), path=path)
            except OSError:  # pragma: no cover - unreadable file
                return None
        return None

    # -- lifecycle -----------------------------------------------------
    def _on_initialize(self, params: dict[str, Any]) -> dict[str, Any]:
        root_uri = params.get("rootUri")
        if not isinstance(root_uri, str) or not root_uri:
            folders = params.get("workspaceFolders")
            root_uri = folders[0].get("uri") if (
                isinstance(folders, list) and folders and isinstance(folders[0], dict)
                and isinstance(folders[0].get("uri"), str)) else None
        root_path = params.get("rootPath")
        if isinstance(root_uri, str) and root_uri:
            self.workspace_root = uri_to_path(root_uri)
        elif isinstance(root_path, str) and root_path:
            self.workspace_root = Path(root_path)
        options = params.get("initializationOptions")
        if not isinstance(options, dict):
            options = params.get("init_options")
        if isinstance(options, dict):
            self._apply_settings(options)
        self.initialized = True
        return {"capabilities": _server_capabilities(),
                "serverInfo": {"name": "larkin-lsp", "version": __version__}}

    def _on_initialized(self, _params: dict[str, Any]) -> None:
        self.initialized = True

    def _on_shutdown(self, _params: dict[str, Any]) -> None:
        self.shutdown_received = True

    def _on_exit(self, _params: dict[str, Any]) -> None:
        self.exit_requested = True
        self.exit_code = 0 if self.shutdown_received else 1

    def _on_did_change_workspace_folders(self, params: dict[str, Any]) -> None:
        event = params.get("event")
        added = event.get("added") if isinstance(event, dict) else None
        if isinstance(added, list) and added and isinstance(added[0], dict):
            uri = added[0].get("uri")
            if isinstance(uri, str):
                self.workspace_root = uri_to_path(uri)
                for document in list(self.documents.values()):
                    self._publish_diagnostics(document)

    # -- configuration -------------------------------------------------
    def _apply_settings(self, settings: dict[str, Any]) -> None:
        config = settings.get("larkin")
        config = config if isinstance(config, dict) else settings
        if config.get("lang") in ("en", "zh", None):
            self.overrides["lang"] = config.get("lang")
        if isinstance(config.get("diagnostics"), bool):
            self.overrides["diagnostics"] = config["diagnostics"]
        if config.get("light") is True:
            self.overrides["low_memory"] = True
            self.overrides["diagnostics_on_change"] = False
            self.overrides["project_analysis"] = False
            self.overrides["max_project_files"] = 300
            self.overrides["max_project_bytes"] = 4 * 1024 * 1024
        for key in ("diagnostics_on_change", "project_analysis"):
            if isinstance(config.get(key), bool):
                self.overrides[key] = config[key]
        for key in ("max_project_files", "max_project_bytes"):
            value = config.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                self.overrides[key] = value

    def _on_did_change_configuration(self, params: dict[str, Any]) -> None:
        settings = params.get("settings")
        if isinstance(settings, dict):
            self._apply_settings(settings)
        for document in list(self.documents.values()):
            self._publish_diagnostics(document)

    # -- document sync -------------------------------------------------
    def _on_did_open(self, params: dict[str, Any]) -> None:
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict):
            raise JsonRpcError(INVALID_PARAMS, "missing textDocument")
        uri = text_document.get("uri")
        if not isinstance(uri, str) or not uri:
            raise JsonRpcError(INVALID_PARAMS, "missing textDocument.uri")
        text = text_document.get("text")
        version = text_document.get("version")
        self.documents[uri] = Document(
            uri=uri, text=text if isinstance(text, str) else "",
            version=version if isinstance(version, int) else None, path=uri_to_path(uri))
        self._publish_diagnostics(self.documents[uri])

    def _on_did_change(self, params: dict[str, Any]) -> None:
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict):
            raise JsonRpcError(INVALID_PARAMS, "missing textDocument")
        uri = text_document.get("uri")
        if not isinstance(uri, str) or uri not in self.documents:
            self._log(f"didChange for unknown document {uri!r}")
            return
        document = self.documents[uri]
        version = text_document.get("version")
        if isinstance(version, int):
            document.version = version
        changes = params.get("contentChanges")
        for change in (changes if isinstance(changes, list) else []):
            self._apply_change(document, change)
        if self.overrides.get("diagnostics_on_change", True):
            self._publish_diagnostics(document)

    def _apply_change(self, document: Document, change: Any) -> None:
        if not isinstance(change, dict) or not isinstance(change.get("text"), str):
            return
        range_value = change.get("range")
        if not isinstance(range_value, dict):
            document.text = change["text"]
            return
        try:
            start = position_to_offset(document.text, range_value["start"])
            end = position_to_offset(document.text, range_value["end"])
        except (KeyError, TypeError, ValueError):  # pragma: no cover - malformed
            return
        if end >= start:
            document.text = document.text[:start] + change["text"] + document.text[end:]

    def _on_did_save(self, params: dict[str, Any]) -> None:
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict):
            return
        document = self.documents.get(text_document.get("uri"))
        if document is None:
            return
        if isinstance(params.get("text"), str):
            document.text = params["text"]
        self._publish_diagnostics(document)

    def _on_did_close(self, params: dict[str, Any]) -> None:
        text_document = params.get("textDocument")
        if not isinstance(text_document, dict):
            return
        uri = text_document.get("uri")
        if not isinstance(uri, str):
            return
        self.documents.pop(uri, None)
        self.send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                   "params": {"uri": uri, "diagnostics": []}})

    # -- diagnostics ---------------------------------------------------
    def _publish_diagnostics(self, document: Document) -> None:
        diagnostics: list[dict[str, Any]] = []
        if self.overrides.get("diagnostics", True):
            try:
                diagnostics = analyze_document(
                    document.text,
                    document.path,
                    lang=self.overrides.get("lang"),
                    workspace_root=self.workspace_root,
                    project_analysis=bool(self.overrides.get("project_analysis", True)),
                    max_project_files=self.overrides.get("max_project_files"),
                    max_project_bytes=self.overrides.get("max_project_bytes"),
                )
            except Exception:
                _log_exception(self.stderr, "diagnostics failed")
        params: dict[str, Any] = {"uri": document.uri, "diagnostics": diagnostics}
        if document.version is not None:
            params["version"] = document.version
        self.send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": params})

    # -- language features --------------------------------------------
    def _on_completion(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        position = self._require_position(params)
        return [] if document is None else completion_items(document.text, document.path, position)

    def _on_hover(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        return None if document is None else hover_at(document.text, document.path, position, document.uri)

    def _on_definition(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        return None if document is None else definition_at(document.text, document.path, position, document.uri)

    def _on_document_symbol(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        return [] if document is None else document_symbols(document.text, document.path)

    def _on_signature_help(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        return None if document is None else signature_help(document.text, document.path, position)

    def _on_folding_range(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        return [] if document is None else folding_ranges(document.text, document.path)


# --------------------------------------------------------------------------
# Main loop
# --------------------------------------------------------------------------


def run(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None,
        stderr: TextIO | None = None) -> int:
    """Serve LSP over the given streams until EOF/exit; return the exit code."""
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    stderr = stderr if stderr is not None else sys.stderr
    server = Server(send=lambda message: write_message(stdout, message), stderr=stderr)
    while not server.exit_requested:
        try:
            message = read_message(stdin)
        except JsonRpcError as exc:
            try:
                write_message(stdout, error_response(None, exc.code, exc.message))
            except Exception:  # pragma: no cover - broken stdout
                break
            continue
        except OSError:  # pragma: no cover - closed port
            break
        if message is None:
            break
        try:
            response = server.handle(message)
        except Exception:  # pragma: no cover - handle is already defensive
            _log_exception(stderr, "dispatch failed")
            response = None
        if response is not None:
            try:
                write_message(stdout, response)
            except Exception:  # pragma: no cover - broken stdout
                break
    return server.exit_code


def main(argv: list[str] | None = None) -> int:
    """Entry point for ``python3 -m larkin.lsp`` / ``larkin lsp``."""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--version" in arguments:
        print(f"larkin-lsp {__version__}")
        return 0
    if "--help" in arguments or "-h" in arguments:
        print("usage: larkin lsp\n\nJSON-RPC 2.0 language server over stdin/stdout.")
        return 0
    return run()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())

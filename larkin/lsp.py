"""Larkin language server: JSON-RPC 2.0 over a Content-Length framed stdio channel.

Implements the LSP lifecycle, incremental text-document sync, diagnostics from
the real compiler pipeline, completion, hover, definition, document symbols
and configuration changes.  Standard library only; run with
``python3 -m larkin.lsp`` (or ``larkin lsp``).

Project awareness (v0.2.4-Snapshot1/Snapshot2/PreRelease1): the server scans the project/workspace
directories to derive the module table and resolves imports against it, scans
the bundled ``stdlib/`` directory to discover standard-library modules, and
publishes diagnostics for every affected file (open buffers plus other project
and dependency files with errors) without copying the project to a temporary
directory.  Editor buffers are overlaid on the scanned files, so unsaved edits
drive both the current file and cross-file diagnostics.  See
:mod:`larkin.lsp_project` for the scanner/analyser and :func:`analyze_documents`
for the batch entry point.

VirtualASM (v0.2.4-PreRelease1): ``.vas`` files (by extension or by languageId
``vas``/``vasm``/``virtualasm``) are never passed to the Larkin parser.  They
are assembled by :mod:`larkin.vas` (imported lazily), so ``VASM1xx`` assembly
errors are published as diagnostics (source ``larkin-vas``), and completion
offers instruction mnemonics, registers, buffer labels and exported Larkin
functions for ``CALL_LK``.  Open ``.vas`` buffers always work; project ``.vas``
files are scanned together with the project when project analysis is enabled.

Framing/position/analysis helpers are plain module functions so they can be
unit-tested without starting an editor or a subprocess.
"""

from __future__ import annotations

import json
import os
import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable, TextIO
from urllib.parse import unquote, urlparse

from . import __version__, ast, lsp_project
from .diag import Diagnostic, DiagnosticBag
from .i18n import I18n
from .span import Span

__all__ = [
    "JsonRpcError", "Server", "Document", "read_message", "write_message",
    "encode_message", "error_response", "run", "main", "position_to_offset",
    "offset_to_position", "span_to_range", "analyze_document",
    "analyze_documents", "completion_items", "hover_at", "definition_at",
    "workspace_symbols",
    "document_symbols", "analyze_vas_source", "vas_completion_items",
    "vas_hover_at", "vas_definition_at", "vas_document_symbols",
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
#: VirtualASM assembly sources (v0.2.4); never sent to the Larkin parser.
_VAS_SOURCE = "larkin-vas"
_VAS_LANGUAGE_IDS = frozenset({"vas", "vasm", "virtualasm"})
#: Larkin config DSL files (0.2.5-Snapshot2); never sent to the Larkin parser.
_CONFIG_SOURCE = "larkin-config"
_CONFIG_LANGUAGE_IDS = frozenset({"larkinconfig", "larkin-config", "lkc"})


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
    "move", "return", "share", "struct", "super", "team", "together", "trait",
    "async", "await", "const", "static", "switch", "case", "default", "where",
    "pre", "post", "contract_assert", "extern",
    "true", "try", "type", "until", "while", "with",
)
_TYPE_KEYWORDS = ("Any", "Bool", "Byte", "Char", "Error", "Float", "Int", "Long", "Ptr", "Range", "Str", "Void")
_BUILTINS = (
    "append_file", "assert", "cfg", "eprintln", "float", "input", "int", "len",
    "mem_alloc", "mem_free", "mem_len", "mem_read", "mem_write", "open",
    "panic", "print", "println", "push", "read_file", "read_line", "str",
    "write_file", "CustomError",
)
_DEFAULT_STDLIB_MODULES = (
    "std::io", "std::os", "std::sys", "std::json", "std::base64", "std::ast",
    "std::network", "std::crawler", "std::py", "std::time", "std::random",
    "std::path", "std::hash", "std::isyu", "std::thread", "std::yml",
    "std::future", "std::sched", "std::zip",
)
_STDLIB_SCAN_CACHE: tuple[str, ...] | None = None


def _stdlib_modules() -> tuple[str, ...]:
    """Standard-library module names discovered by scanning ``stdlib/``."""
    global _STDLIB_SCAN_CACHE
    if _STDLIB_SCAN_CACHE is None:
        try:
            scanned = lsp_project.stdlib_module_names()
        except Exception:  # pragma: no cover - defensive
            scanned = []
        _STDLIB_SCAN_CACHE = tuple(scanned) if scanned else _DEFAULT_STDLIB_MODULES
    return _STDLIB_SCAN_CACHE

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
    "fn": "Declares a function: `fn name(args) -> Ret { ... }`. In expression position `fn(x: Int) -> Int { ... }` is an anonymous function (lambda) capturing free locals by value; `fn(Int) -> Int` is a function type. `fn f[T: Show]` and `where T: Show` constrain type parameters (0.2.5-PreRelease1).",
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
    "move": "Transfer ownership of a local binding: `let y = move x`. Ownership is a static rule; the original name cannot be read, written, borrowed or moved again until a new `let` rebinds it (E4006).",

    "async": ("async f(args)", "Admit a named function call as a task and evaluate to an `Int` task handle; `std::future` drives the scheduler (0.2.5-Snapshot2)."),
    "const": "Compile-time constant: `const NAME: T = literal`; the initializer must be a literal or a constant reference (0.2.5-PreRelease1).",
    "static": "Static storage duration: `static NAME: T = expr`, or `static mut NAME: T = expr`; `static mut` access is gated by `&mut` borrows (0.2.5-PreRelease1).",
    "switch": "C-style branch: `switch x { case 1: ... default: ... }`; desugars to `match` (0.2.5-PreRelease1).",
    "case": "One `switch` value arm; `case 2, 3:` expands to several `match` arms (0.2.5-PreRelease1).",
    "default": "The wildcard arm of a `switch` expression; desugars to `_` in `match`.",
    "where": "Trait-bound clause: `fn f[T](x: T) -> Void where T: Show + Eq { ... }` (0.2.5-PreRelease1).",
    "pre": "Precondition clause: `pre { cond }` on a function signature; checked on entry (0.2.5-PreRelease2).",
    "post": "Postcondition clause: `post { cond }` on a function signature; `result` binds the return value (0.2.5-PreRelease2).",
    "extern": "C ABI declaration: `extern \"C\" fn name(args) -> T`; linked by `larkin-cpp emit-obj` with the system C toolchain (0.3.1-Snapshot1-Phase5).",
    "contract_assert": "Internal invariant assertion: `contract_assert cond`; honours the `--contract-level` setting (0.2.5-PreRelease2).",
    "await": ("await task", "Wait for an `async` task handle and yield its result as an `Any`; pumps the scheduler while waiting (0.2.5-Snapshot2)."),
    "mut": "Declare a mutable binding, e.g. `let mut x = 0`. `&mut x` borrows it mutably (exclusive access until the enclosing block ends).",
    "newtype": "Declare a distinct nominal type: `newtype Meters = Float`.",
    "nil": "The optional-value nil literal.",
    "not": "Logical negation, same as `!`; also used in the `is not` / `not is` type tests.",
    "or": "Logical OR with short-circuit evaluation; same as `||`.",
    "raise": "Raise an error value: `raise CustomError(E, 9001, \"msg\")`.",
    "return": "Return a value from the current function.",
    "share": "Contribute one value to a `together` block: `together { share a; share b }`; `share` outside `together` is rejected.",
    "struct": "Declare a struct with named, typed fields.",
    "super": "Base-class receiver: `super.init(...)` / `super.method(...)`.",
    "team": "Declare a team: a namespace of static functions (`team Name { fn ... }`). Call members as `Name::fn(...)`; members that use `self` or `super` cannot be called that way.",
    "together": "Evaluate two or more `share` expressions left to right and produce them as a tuple: `together { share a; share b }`.",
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
    "std::network": "HTTP client plus TCP `Server`/`Connection` for servers and custom payloads.",
    "std::crawler": "HTML link scanning and crawling: `links(html)`, `crawl(url, depth)` (future).",
    "std::py": "Embedded Python bridge: `import_module`, `call`, `call_value`, `getattr`, `eval`, `to_str`, ... (trusted code only).",
    "std::ast": "Parser/compiler introspection: `dump`, `json`, `tokens`, `validate`, `format`, `symbols`, `diagnostics` (`dump(source)`, `json(source)`).",
    "std::time": "Clock helpers: `now`, `unix_ms`, `sleep_ms`, `format`, `iso8601`.",
    "std::random": "Pseudo-random numbers: `seed`, `int`, `float`, `choice`, `shuffle`.",
    "std::path": "Path helpers: `join`, `basename`, `dirname`, `extname`, `abspath`, `normpath`, `exists`.",
    "std::hash": "Digests: `sha256`, `sha1`, `md5` and `crc32`.",
    "std::isyu": "ISYU (I'm Starting You Up): run another Larkin/.lks script with `run`, `run_code`, `capture`.",
    "std::thread": "OS threads on the shared VM: `spawn(fn, args)`, `Thread.join`, `count`.",
    "std::future": "Task/future runtime for `async`/`await`: `wait`, `poll`, `run`, `sleep`, `all`, `race`, `cancel`, `stats` (0.2.5-Snapshot2).",
    "std::sched": "Deterministic priority + round-robin scheduler for tasks and FakeOS `CALL_LK` kernels: `create`, `spawn`, `tick`, `grant`, `block`, `wake`, `stats` (0.2.5-Snapshot2).",
    "std::zip": "ZIP archives: `entries`, `has`, `read`, `read_b64`, `write`, `write_b64`, `add_file`, `extract` (0.2.5-Snapshot3).",
    "std::yml": "YAML subset values: `parse`, `parse_file`, `stringify`, `get`, `array_get`, `array_len`, `keys`, `kind_of`, `as_str`, `as_int` (0.2.5-Snapshot2).",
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
#: Snippet templates for the three 0.2.4 formal-release batches, offered by
#: completion only when the client advertises ``snippetSupport``.  Each item
#: keeps ``filterText`` equal to the trigger word so editors that filter by
#: prefix still show the template while typing.
_SYNTAX_SNIPPETS: tuple[tuple[str, str, str, str], ...] = (
    ("fn(...) { ... }", "fn", "fn(${1:x: Int}) -> ${2:Int} { $0 }",
     "Anonymous function (lambda) with by-value captures (0.2.4 §8.6)."),
    ("fn(Int) -> Int", "fn", "fn(${1:Int}) -> ${2:Int}",
     "Function type; lambdas are accepted where a `fn(...)` type is expected."),
    ("&mut x", "&mut", "&mut ${1:x}",
     "Exclusive mutable borrow; conflicts report E4001/E4002/E4003/E4005 (0.2.4 §8.7)."),
    ("move x", "move", "move ${1:x}",
     "Transfer ownership of a local binding; later uses report E4006 (0.2.4 §8.7)."),
    ("together { share ... }", "together",
     "together { share ${1:a}; share ${2:b} }",
     "Evaluate two or more share expressions into a tuple (0.2.4-PreRelease1)."),
    ("switch ... case ... default", "switch",
     "switch ${1:x} {\n    case ${2:1}: ${3:print(\"one\")}\n    default: $0\n}",
     "C-style switch; desugars to match (0.2.5-PreRelease1)."),
    ("const NAME: T = ...", "const", "const ${1:MAX}: ${2:Int} = ${3:1024}",
     "Compile-time constant with a literal initializer."),
    ("static mut NAME: T = ...", "static", "static mut ${1:COUNTER}: ${2:Int} = ${3:0}",
     "Mutable static storage; access is gated by &mut borrows."),
    ("fn f[T: Show] ... where ...", "where",
     "fn ${1:f}[${2:T}: ${3:Show}](${4:x}: ${2:T}) -> ${5:Void} where ${2:T}: ${3:Show} {\n    $0\n}",
     "Trait bounds in the parameter list and a where clause."),
    ("$\"...{expr}...\"", "$", "$\"${1:hello} {${2:name}}\"",
     "String interpolation; {expr} is converted with str()."),
    ("[Int]()", "[Int]", "[${1:Int}]()",
     "Typed empty array without a binding annotation."),
    ("fn f(a, b = 10)", "fn", "fn ${1:f}(${2:a}: ${3:Int}, ${4:b}: ${3:Int} = ${5:10}) -> ${6:Void} {\n    $0\n}",
     "Optional parameter with a default value."),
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
        if path is not None and not lsp_project._is_virtual(path):
            cleaned, context = header.preprocess_source_file(source, path, bag)
        else:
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
    if _is_vas_path(path):
        return vas_document_symbols(source)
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


def _result_to_lsp(
    result: lsp_project.AnalysisResult, lang: str
) -> dict[Path, list[dict[str, Any]]]:
    """Convert raw compiler diagnostics in an analysis result to LSP form."""
    i18n = _i18n_for(lang)
    converted_by_path: dict[Path, list[dict[str, Any]]] = {}
    for path, diagnostics in result.diagnostics.items():
        source = result.sources.get(path)
        if source is None:
            if path == lsp_project.BUFFER_PATH:
                source = ""
            else:
                try:
                    source = path.read_text(encoding="utf-8")
                except (OSError, UnicodeError):
                    continue
        converted: list[dict[str, Any]] = []
        seen: set[tuple[Any, ...]] = set()
        for diagnostic in diagnostics:
            try:
                item = _diagnostic_to_lsp(diagnostic, source, i18n)
            except Exception:  # pragma: no cover - defensive
                continue
            key = (item["code"], item["range"]["start"]["line"],
                   item["range"]["start"]["character"], item["message"])
            if key in seen:
                continue
            seen.add(key)
            converted.append(item)
        if converted:
            converted.sort(key=lambda item: (
                item["range"]["start"]["line"],
                item["range"]["start"]["character"],
                item["code"],
                item["message"],
            ))
            converted_by_path[path] = converted
    return converted_by_path


def analyze_documents(
    documents: dict[Path | str, str],
    current_path: Path | str | None = None,
    lang: str | None = None,
    workspace_root: Path | None = None,
    *,
    project_analysis: bool = True,
    max_project_files: int | None = None,
    max_project_bytes: int | None = None,
) -> dict[Path, list[dict[str, Any]]]:
    """Analyse project/workspace modules with editor buffers overlaid.

    ``documents`` maps source files (or :data:`larkin.lsp_project.BUFFER_PATH`)
    to in-memory text.  The module table is derived by scanning the project or
    workspace directories, and the bundled standard library is discovered by
    scanning ``stdlib/``.  The returned mapping contains LSP diagnostics for
    every file that has any (the current buffer, imported modules, other
    project files and standard-library modules with errors).

    ``project_analysis=False`` keeps import/stdlib resolution but checks only
    the current module and its transitive imports instead of the whole project.
    ``.vas`` documents in ``documents`` are VirtualASM sources: they are
    assembled by :mod:`larkin.vas` instead of being parsed as Larkin, and
    project ``.vas`` files are included when project analysis is enabled.
    """
    normalized: dict[Path, str] = {}
    for raw_path, text in documents.items():
        path = raw_path if isinstance(raw_path, Path) else Path(raw_path)
        key = path if lsp_project._is_virtual(path) else lsp_project.normalize_path(path)
        normalized[key] = text

    if current_path is None:
        current_key = lsp_project.BUFFER_PATH
        normalized.setdefault(current_key, "")
    else:
        current = current_path if isinstance(current_path, Path) else Path(current_path)
        current_key = (
            current if lsp_project._is_virtual(current)
            else lsp_project.normalize_path(current)
        )
        if current_key not in normalized:
            try:
                normalized[current_key] = current.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                normalized[current_key] = ""

    # VirtualASM `.vas` buffers never go through the Larkin parser; they are
    # assembled by `larkin.vas`.  Everything else is Larkin source.
    vas_documents = {path: text for path, text in normalized.items() if _is_vas_path(path)}
    larkin_documents = {path: text for path, text in normalized.items() if not _is_vas_path(path)}
    current_is_vas = _is_vas_path(current_key)

    # Keep the Larkin module-analysis anchor on a Larkin file even when the
    # first opened buffer of a group happens to be `.vas`: the anchor decides
    # the module name and entry module of the compiler analysis.
    if not current_is_vas and current_key != lsp_project.BUFFER_PATH:
        larkin_current: Path | None = current_key
    elif larkin_documents:
        candidates = [path for path in sorted(larkin_documents)
                      if path != lsp_project.BUFFER_PATH]
        larkin_current = candidates[0] if candidates else None
    else:
        larkin_current = None

    is_script = (
        larkin_current is not None
        and larkin_current.suffix.lower() == ".lks"
    )

    if current_key != lsp_project.BUFFER_PATH:
        index_anchor: Path | None = current_key
    elif larkin_current is not None:
        index_anchor = larkin_current
    else:
        index_anchor = None
    index = lsp_project.build_index(
        index_anchor,
        workspace_root,
        max_files=max_project_files,
        max_bytes=max_project_bytes,
        scan_project=not is_script,
    )
    cross_file = bool(project_analysis) and not index.truncated and not is_script

    # With only `.vas` buffers open there is no Larkin module to check; skip
    # the compiler pipeline entirely (and never feed `.vas` to it).
    result = lsp_project.AnalysisResult()
    if larkin_documents:
        result = lsp_project.analyze_modules(
            index, larkin_documents, larkin_current, cross_file=cross_file
        )
    config_lang = (
        getattr(index.config, "lang", None) if index.config is not None else None
    )
    context_lang = (
        getattr(result.context, "lang", None) if result.context is not None else None
    )
    resolved_lang = lang or context_lang or config_lang or "en"
    converted = _result_to_lsp(result, resolved_lang)

    # VirtualASM: open `.vas` overlays are always assembled (even in
    # lightweight mode); project `.vas` files found by the index are added
    # when project analysis is enabled and the scan was not truncated.
    include_project_vas = bool(project_analysis) and not index.truncated
    try:
        vas_issues = lsp_project.analyze_vas_files(
            index, vas_documents, include_project=include_project_vas
        )
    except Exception:  # pragma: no cover - defensive
        vas_issues = {}
    for path, issues in vas_issues.items():
        if not issues:
            continue
        source = vas_documents.get(path)
        if source is None:
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
        converted[path] = _vas_issues_to_lsp(source, issues)
    return converted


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

    The file is analysed in the context of its project or workspace: internal
    modules and the standard library are discovered by directory scanning, so
    imports resolve even for unsaved buffers.  The returned list contains the
    diagnostics for ``source`` itself; use :func:`analyze_documents` (or the
    language server) to obtain diagnostics for other files as well.
    """
    if path is None:
        key = lsp_project.BUFFER_PATH
        documents: dict[Path, str] = {key: source}
        current: Path | None = None
    else:
        key = path if lsp_project._is_virtual(path) else lsp_project.normalize_path(path)
        documents = {key: source}
        current = path
    diagnostics = analyze_documents(
        documents,
        current,
        lang=lang,
        workspace_root=workspace_root,
        project_analysis=project_analysis,
        max_project_files=max_project_files,
        max_project_bytes=max_project_bytes,
    )
    return diagnostics.get(key, [])


def workspace_symbols(
    query: str = "",
    path: Path | None = None,
    workspace_root: Path | None = None,
    open_sources: dict[Path, str] | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """LSP ``workspace/symbol`` over every indexed module.

    Project, package, dependency and standard-library modules are all searched;
    unsaved buffers overlay their on-disk text.  Standard-library hits are
    restricted to exported declarations to keep the result list useful.
    """
    index = _lsp_index(path, workspace_root)
    if index is None:
        return []
    needle = (query or "").strip().lower()
    results: list[dict[str, Any]] = []
    for info in sorted(index.modules_by_path.values(), key=lambda item: item.name):
        source = _module_source(info.path, index, open_sources)
        if source is None:
            continue
        module, _context, _bag = _parse_buffer(source, info.path)
        if module is None:
            continue
        for decl in getattr(module, "decls", []) or []:
            name = _decl_name(decl)
            if not name or isinstance(decl, ast.ImportDecl):
                continue
            if info.is_stdlib and not getattr(decl, "exported", False):
                continue
            if needle and needle not in name.lower():
                continue
            span = getattr(decl, "span", None)
            if not isinstance(span, Span):
                continue
            results.append({
                "name": name,
                "kind": _decl_kind(decl),
                "containerName": info.name,
                "location": {
                    "uri": path_to_uri(info.path),
                    "range": _name_range(source, span, name),
                },
            })
            if len(results) >= limit:
                return results
    return results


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


def _symbol_completion_items(source: str, path: Path | None,
                             snippets: bool = False) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    add = items.append
    for keyword in _KEYWORDS:
        add({"label": keyword, "kind": _KIND["keyword"], "detail": "keyword",
             "documentation": {"kind": "markdown",
                               "value": _KEYWORD_HELP.get(keyword, "")}})
    for type_keyword in _TYPE_KEYWORDS:
        add({"label": type_keyword, "kind": _KIND["type"], "detail": "type"})
    for builtin in _BUILTINS:
        signature, description = _BUILTIN_HELP.get(builtin, ("builtin", ""))
        add({"label": builtin, "kind": _KIND["function"], "detail": signature,
             "documentation": {"kind": "markdown", "value": description}})
    for module in _stdlib_modules():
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
    if snippets:
        for label, trigger, insert, help_text in _SYNTAX_SNIPPETS:
            items.append({
                "label": label,
                "kind": 15,  # CompletionItemKind.Snippet
                "detail": "Larkin syntax template",
                "filterText": trigger,
                "insertText": insert,
                "insertTextFormat": 2,  # InsertTextFormat.Snippet
                "documentation": {"kind": "markdown", "value": help_text},
            })
    return _dedupe_by_label(items)


def _turbofish_completion_items(source: str, path: Path | None,
                                prefix: str) -> list[dict[str, Any]]:
    """Completion inside ``name::<T, U>`` (explicit generic function values).

    ``::<`` is not a token of its own: the lexer emits ``::`` and ``<``.  A
    turbofish is therefore recognised from the line prefix, and offers the
    built-in type keywords plus every type declared in the current buffer.
    """
    if not re.search(r"::<\s*[A-Za-z_0-9:,\s]*$", prefix):
        return []
    items: list[dict[str, Any]] = []
    for name in _TYPE_KEYWORDS:
        items.append({
            "label": name, "kind": _KIND["type"], "detail": "type",
            "documentation": {"kind": "markdown",
                              "value": _TYPE_HELP.get(name, "")},
        })
    module, _context, _bag = _parse_buffer(source, path)
    if module is not None:
        type_decls = (
            "StructDecl", "EnumDecl", "ClassDecl", "TraitDecl",
            "TypeAliasDecl", "NewtypeDecl", "TeamDecl",
        )
        for decl in getattr(module, "decls", []) or []:
            if type(decl).__name__ not in type_decls:
                continue
            name = _decl_name(decl)
            if name:
                items.append({
                    "label": name, "kind": _decl_kind(decl),
                    "detail": _decl_detail(decl),
                })
    return _dedupe_by_label(items)


def _import_aliases(module: Any) -> dict[str, str]:
    """Module aliases introduced by ``import`` declarations in ``module``."""
    aliases: dict[str, str] = {}
    for decl in getattr(module, "decls", []) or []:
        if not isinstance(decl, ast.ImportDecl) or decl.kind != "path":
            continue
        if not decl.path:
            continue
        alias = decl.alias or decl.path[-1]
        aliases[str(alias)] = "::".join(str(segment) for segment in decl.path)
    return aliases


def _module_member_items(
    source: str,
    path: Path | None,
    prefix: str,
    workspace_root: Path | None,
) -> list[dict[str, Any]]:
    """Completion after ``module::`` using directory-scanned modules/exports."""
    from . import project as project_module

    match = re.search(r"([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)::\s*[A-Za-z_0-9]*$", prefix)
    if match is None:
        return []
    base = match.group(1)
    module_ast, _context, _bag = _parse_buffer(source, path)
    aliases = _import_aliases(module_ast) if module_ast is not None else {}
    parts = base.split("::")
    if parts and parts[0] in aliases:
        resolved = aliases[parts[0]]
        if len(parts) > 1:
            resolved += "::" + "::".join(parts[1:])
    else:
        resolved = base
    items: list[dict[str, Any]] = []
    try:
        index = lsp_project.build_index(
            path, workspace_root, max_files=2000, max_bytes=32 * 1024 * 1024
        )
    except Exception:  # pragma: no cover - defensive
        index = None
    all_names: dict[str, Any] = {}
    if index is not None:
        for name, info in index.project_modules.items():
            all_names[name] = info
        for name, info in index.stdlib_modules.items():
            all_names.setdefault(name, info)
    exact = all_names.get(resolved)
    if exact is not None:
        module_source: str | None = None
        if path is not None and lsp_project.normalize_path(path) == exact.path:
            module_source = source
        else:
            try:
                module_source = exact.path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                module_source = None
        if module_source is not None:
            target_ast, _ctx, _head_bag = _parse_buffer(module_source, exact.path)
            if target_ast is not None:
                for decl in getattr(target_ast, "decls", []) or []:
                    name = _decl_name(decl)
                    if not name or not getattr(decl, "exported", False):
                        continue
                    detail = _decl_detail(decl)
                    items.append({
                        "label": name,
                        "kind": _decl_kind(decl),
                        "detail": detail,
                        "documentation": {"kind": "markdown", "value": f"```larkin\n{detail}\n```"},
                    })
        if items:
            return _dedupe_by_label(items)
    # Otherwise list direct child modules of the path prefix (e.g. ``std::``).
    child_prefix = resolved + "::"
    for name in sorted(all_names):
        if not name.startswith(child_prefix):
            continue
        remainder = name[len(child_prefix):]
        if "::" in remainder:
            continue
        documentation = _STDLIB_HELP.get(name, "") if name.startswith("std::") else ""
        items.append({
            "label": remainder,
            "kind": _KIND["module"],
            "detail": name,
            "documentation": {"kind": "markdown", "value": documentation},
        })
    return _dedupe_by_label(items)


def _import_completion_items(
    prefix: str,
    path: Path | None,
    workspace_root: Path | None,
) -> list[dict[str, Any]]:
    """Module-name completion after ``import`` / ``from``."""
    match = re.search(r"\b(?:import|from)\s+([A-Za-z_0-9:]*)$", prefix)
    if match is None:
        return []
    typed = match.group(1)
    index = _lsp_index(path, workspace_root)
    if index is None:
        return []
    kinds: dict[str, str] = {}
    for name, info in index.project_modules.items():
        if info.root in index.dependency_roots.values():
            kinds[name] = "dependency module"
        elif info.is_package:
            kinds[name] = "package module"
        else:
            kinds[name] = "project module"
    for name, info in index.stdlib_modules.items():
        kinds.setdefault(name, "stdlib module")
    for name in index.package_roots:
        kinds.setdefault(name, "package")
    for name in index.dependency_roots:
        kinds.setdefault(name, "dependency")
    items: list[dict[str, Any]] = []
    base = typed.rsplit("::", 1)[0] if "::" in typed else ""
    child_prefix = base + "::" if base else ""
    seen: set[str] = set()
    for name in sorted(kinds):
        if child_prefix:
            if not name.startswith(typed):
                continue
            label = name[len(child_prefix):].split("::", 1)[0]
        else:
            label = name.split("::", 1)[0]  # first segment of a module path
        if not label.startswith(typed.rsplit("::", 1)[-1]) or label in seen:
            continue
        seen.add(label)
        kind = kinds[name]
        documentation = _STDLIB_HELP.get(name, f"`{name}` — {kind}.")
        items.append({
            "label": label,
            "kind": _KIND["module"],
            "detail": (base + "::" + label) if child_prefix else kind,
            "documentation": {"kind": "markdown", "value": documentation},
        })
    return items


def _member_completion_items(
    source: str,
    path: Path | None,
    line_prefix: str,
    workspace_root: Path | None = None,
) -> list[dict[str, Any]]:
    """Completion after ``::`` (modules) or ``.`` (methods/fields)."""
    items: list[dict[str, Any]] = []
    if re.search(r"::\s*[A-Za-z_0-9]*$", line_prefix):
        items = _module_member_items(source, path, line_prefix, workspace_root)
        if items:
            return items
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
                     position: dict[str, Any] | None = None,
                     workspace_root: Path | None = None,
                     snippets: bool = False) -> list[dict[str, Any]]:
    """LSP ``CompletionItem`` list for ``position`` in ``source``."""
    if _is_vas_path(path):
        return vas_completion_items(source, path, position, workspace_root)
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        offset = 0
    prefix = source[source.rfind("\n", 0, offset) + 1:offset]
    imported = _import_completion_items(prefix, path, workspace_root)
    if imported:
        return imported
    turbofish = _turbofish_completion_items(source, path, prefix)
    if turbofish:
        return turbofish
    if re.search(r"(?:\.|::)\s*[A-Za-z_0-9]*$", prefix):
        return _member_completion_items(source, path, prefix, workspace_root)
    return _symbol_completion_items(source, path, snippets=snippets)


# --------------------------------------------------------------------------
# Cross-module navigation (0.2.5-Snapshot2)
# --------------------------------------------------------------------------


def _lsp_index(path: Path | None, workspace_root: Path | None = None):
    """Build the directory-scanned module index (never raises)."""
    try:
        return lsp_project.build_index(
            path, workspace_root, max_files=2000, max_bytes=32 * 1024 * 1024
        )
    except Exception:  # pragma: no cover - defensive
        return None


def _imported_names(module: Any) -> dict[str, tuple[str, str]]:
    """Names introduced by ``import { a, b as c } from a::b`` declarations.

    Maps the local name to ``(canonical module path, original name)``.
    """
    result: dict[str, tuple[str, str]] = {}
    for decl in getattr(module, "decls", []) or []:
        if not isinstance(decl, ast.ImportDecl) or decl.kind != "names":
            continue
        target = "::".join(str(part) for part in (decl.path or []))
        for name in getattr(decl, "names", None) or []:
            original = getattr(name, "name", None)
            alias = getattr(name, "alias", None) or original
            if isinstance(alias, str) and isinstance(original, str):
                result[alias] = (target, original)
    return result


def _module_source(
    target: Path,
    index: Any,
    open_sources: dict[Path, str] | None,
) -> str | None:
    """Read a module's source, preferring an unsaved editor buffer."""
    key = lsp_project.normalize_path(target)
    if open_sources is not None:
        for candidate, text in open_sources.items():
            if lsp_project.normalize_path(candidate) == key:
                return text
    try:
        return target.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _find_exported_decl(target_source: str, target: Path, symbol: str):
    """Locate ``symbol`` among a module's exported declarations and members."""
    target_ast, _context, _bag = _parse_buffer(target_source, target)
    if target_ast is None:
        return None
    for decl in getattr(target_ast, "decls", []) or []:
        if not getattr(decl, "exported", False):
            continue
        if _decl_name(decl) == symbol:
            return decl
        for attribute in ("methods", "fields", "variants"):
            members = getattr(decl, attribute, None)
            for member in (members if isinstance(members, list) else []):
                if getattr(member, "name", None) == symbol:
                    return member
    return None


def _cross_module_lookup(
    source: str,
    path: Path | None,
    word: str,
    offset: int,
    workspace_root: Path | None = None,
    open_sources: dict[Path, str] | None = None,
) -> dict[str, Any] | None:
    """Resolve a qualified or imported symbol to its defining module.

    Returns ``{"uri", "range", "detail", "module"}`` or ``None``.  The lookup
    is read-only: it never writes the working tree, clones a repository or
    touches the build cache.  ``open_sources`` overlays unsaved buffers so
    ``<gd>`` lands on the text currently visible in the editor.
    """
    if not word:
        return None
    module, _context, _bag = _parse_buffer(source, path)
    if module is None:
        return None
    aliases = _import_aliases(module)
    imports = _imported_names(module)

    symbol: str | None = None
    if "::" in word:
        parts = word.split("::")
        symbol = parts[-1]
        qualifier = parts[:-1]
        if qualifier and qualifier[0] in aliases:
            resolved = aliases[qualifier[0]].split("::")
            qualifier = resolved + qualifier[1:]
        module_path = qualifier
    else:
        # An ``import a::b`` alias names a whole module; check it before
        # interpreting the same word as a member of a ``::`` path.
        if word in aliases:
            module_path = aliases[word].split("::")
            symbol = None
        elif word in imports:
            module_path = imports[word][0].split("::")
            symbol = imports[word][1]
        else:
            # Word right after ``::``: recover the qualifier from the line prefix.
            line_start = source.rfind("\n", 0, offset) + 1
            prefix = source[line_start:offset]
            match = re.search(
                r"([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)::\s*[A-Za-z_0-9]*$", prefix
            )
            if match is None:
                return None
            qualifier = match.group(1).split("::")
            symbol = word
            if qualifier and qualifier[0] in aliases:
                resolved = aliases[qualifier[0]].split("::")
                qualifier = resolved + qualifier[1:]
            module_path = qualifier
    if not module_path:
        return None

    index = _lsp_index(path, workspace_root)
    if index is None:
        return None
    # First the exact module (``math::abs`` -> module ``math``, symbol ``abs``).
    resolved = index.resolve(module_path, importer_root=(
        index.root_for_path(path) if path is not None else None
    ))
    if resolved is None:
        return None
    canonical, target = resolved
    target_source = _module_source(target, index, open_sources)
    if target_source is None:
        return None
    if symbol is None:
        # The cursor is on an import alias: jump to the module itself.
        return {
            "uri": path_to_uri(target),
            "range": {"start": {"line": 0, "character": 0},
                      "end": {"line": 0, "character": 0}},
            "detail": f"module {canonical}",
            "module": canonical,
        }
    decl = _find_exported_decl(target_source, target, symbol)
    if decl is None:
        return None
    span = getattr(decl, "span", None)
    if not isinstance(span, Span):
        return None
    return {
        "uri": path_to_uri(target),
        "range": _name_range(target_source, span, _decl_name(decl) or symbol),
        "detail": _decl_detail(decl),
        "module": canonical,
    }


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


def _syntax_help_at(source: str, offset: int, word: str,
                    start: int, end: int) -> tuple[str, int, int] | None:
    """Hover help for multi-token 0.2.4 syntax (``&mut``, ``::<T>``)."""
    if word == "mut" and start > 0 and source[start - 1] == "&":
        return (
            "**mutable borrow** `&mut x`\n\nExclusive mutable borrow of a local "
            "binding; conflicts with other borrows report E4001/E4002/E4003/E4005, "
            "and escaping the owning scope reports E4004 (0.2.4 borrow checker).",
            start - 1, end,
        )
    # `::<` is two tokens (`::` and `<`); hovering either part shows the
    # explicit generic function value help.  A word inside the type argument
    # list keeps its usual type hover.
    if end >= 2 and source[end - 2:end] == "::" and end < len(source) \
            and source[end] == "<":
        colon = end - 2
    elif not word and source[max(0, offset - 3):offset] == "::<":
        colon = offset - 3
    else:
        colon = -1
    if colon >= 0:
        return (
            "**turbofish** `name::<T>`\n\nExplicitly instantiate a generic "
            "function as a first-class value; an uninstantiated generic "
            "function value is E3027. `::<` is not a token of its own (0.2.4 §8.6).",
            colon, colon + 3,
        )
    return None


def hover_at(source: str, path: Path | None = None, position: dict[str, Any] | None = None,
             uri: str | None = None, workspace_root: Path | None = None,
             open_sources: dict[Path, str] | None = None) -> dict[str, Any] | None:
    """Return an LSP ``Hover`` for ``position`` or ``None``."""
    if _is_vas_path(path) or _is_vas_uri(uri):
        return vas_hover_at(source, position, uri)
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
        syntax_help = _syntax_help_at(source, offset, word, start, end)
        if syntax_help is not None:
            value, start, end = syntax_help
    if value is None:
        value = _hover_markdown(word)
    if value is None:
        target = _cross_module_lookup(
            source, path, word, start, workspace_root=workspace_root,
            open_sources=open_sources,
        )
        if target is not None:
            value = (
                f"```larkin\n{target['detail']}\n```\n\n"
                f"*module* `{target['module']}`"
            )
    if value is None:
        detail = _find_decl_detail(source, path, word)
        if detail is None:
            return None
        value = f"```larkin\n{detail}\n```"
    return {"contents": {"kind": "markdown", "value": value},
            "range": {"start": offset_to_position(source, start),
                      "end": offset_to_position(source, end)}}


def definition_at(source: str, path: Path | None = None, position: dict[str, Any] | None = None,
                  uri: str | None = None, workspace_root: Path | None = None,
                  open_sources: dict[Path, str] | None = None) -> dict[str, Any] | None:
    """Best-effort ``textDocument/definition`` for the symbol at ``position``."""
    if _is_vas_path(path) or _is_vas_uri(uri):
        return vas_definition_at(source, path, position, uri)
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, start, _end = _word_at(source, offset)
    if not word:
        return None
    target = _cross_module_lookup(
        source, path, word, start, workspace_root=workspace_root,
        open_sources=open_sources,
    )
    if target is not None:
        return {"uri": target["uri"], "range": target["range"]}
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
# Larkin config DSL support (0.2.5-Snapshot2)
# --------------------------------------------------------------------------


def _is_config_path(path: Path | None) -> bool:
    """True for ``.lkc`` / ``.lkconfig`` / ``.config.lks`` files."""
    from . import config_dsl

    return config_dsl.is_lkc_path(path)


def _is_config_uri(uri: str | None) -> bool:
    from . import config_dsl

    if not isinstance(uri, str) or not uri:
        return False
    try:
        path = uri_to_path(uri)
    except Exception:  # pragma: no cover - defensive
        path = None
    if path is not None and _is_config_path(path):
        return True
    cleaned = uri.split("?", 1)[0].split("#", 1)[0].lower()
    return cleaned.endswith(config_dsl.LKC_SUFFIXES) or cleaned.endswith(
        config_dsl.CONFIG_SCRIPT_NAME
    )


def _is_config_document(document: "Document") -> bool:
    return (
        _is_config_path(getattr(document, "path", None))
        or _is_config_uri(getattr(document, "uri", None))
        or (isinstance(getattr(document, "language_id", None), str)
            and document.language_id.strip().lower() in _CONFIG_LANGUAGE_IDS)
    )


def config_diagnostics(text: str) -> list[dict[str, Any]]:
    """LSP diagnostics for a config DSL buffer (syntax problems only)."""
    from . import config_dsl

    _data, issues = config_dsl.parse_lkc(text)
    result: list[dict[str, Any]] = []
    for issue in issues:
        line = max(0, issue.line - 1)
        col = max(0, issue.col - 1)
        result.append({
            "range": {
                "start": {"line": line, "character": col},
                "end": {"line": line, "character": col + 1},
            },
            "severity": 1,
            "code": "LKC1",
            "source": _CONFIG_SOURCE,
            "message": issue.message,
        })
    return result


def _config_section_at(text: str, offset: int) -> str:
    """Innermost config section name containing ``offset`` ("" at top level)."""
    from . import config_dsl

    try:
        tokens = config_dsl._tokenize(text[:offset])
    except Exception:  # pragma: no cover - incomplete buffer
        return ""
    stack: list[str] = []
    for index, token in enumerate(tokens):
        if token.value == "{":
            name = ""
            if index > 0 and tokens[index - 1].kind == "word":
                name = tokens[index - 1].value
            stack.append("" if name == "config" else name)
        elif token.value == "}" and stack:
            stack.pop()
    for name in reversed(stack):
        if name:
            return name
    return ""


def config_completion_items(text: str, position: dict[str, Any],
                            snippets: bool = False) -> list[dict[str, Any]]:
    """Completion items for config keys, sections and task names."""
    from . import config_dsl

    try:
        offset = position_to_offset(text, position)
    except Exception:  # pragma: no cover - defensive
        offset = 0
    word, start, _end = _word_at(text, offset)
    prefix = text[text.rfind("\n", 0, offset) + 1:offset]
    data, _issues = config_dsl.parse_lkc(text)
    section = _config_section_at(text, start)
    if section == "task":
        keys = ["command", "description"]
    elif section:
        keys = list(config_dsl.config_keys_for_path(section, data))
    else:
        keys = list(config_dsl.config_keys_for_path("", data))
        keys += ["config", "task"]
    items: list[dict[str, Any]] = []
    for key in keys:
        if word and not key.startswith(word):
            continue
        help_text = config_dsl.section_help(
            f"{section}.{key}" if section else key
        ) or config_dsl.section_help(key)
        items.append({
            "label": key,
            "kind": 15 if key in ("config", "task", "compiler", "incremental",
                                  "format", "test", "nestle", "lmm", "packages",
                                  "dependencies") else 10,
            "detail": "Larkin config key" if section else "Larkin config section",
            "documentation": {"kind": "markdown", "value": help_text or f"`{key}`"},
        })
    if snippets and not section and (not word or "task".startswith(word)):
        items.append({
            "label": "task ${1:name} = \"${2:command}\"",
            "kind": 15, "detail": "Larkin config task template",
            "filterText": "task",
            "insertText": "task ${1:name} = \"${2:command}\"",
            "insertTextFormat": 2,
            "documentation": {"kind": "markdown",
                              "value": "Named shell tasks declared with `task <name> = \"command\"` and run by `larkin task <name>` (0.2.4 §8.5)."},
        })
    if section or "=" in prefix or ":" in prefix:
        for literal in ("true", "false", "nil"):
            if not word or literal.startswith(word):
                items.append({
                    "label": literal, "kind": 20, "detail": "literal",
                    "documentation": {"kind": "markdown", "value": f"`{literal}`"},
                })
    return items


def config_hover_at(text: str, position: dict[str, Any]) -> dict[str, Any] | None:
    """Markdown help for the config key under ``position``."""
    from . import config_dsl

    try:
        offset = position_to_offset(text, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, start, end = _word_at(text, offset)
    if not word:
        return None
    section = _config_section_at(text, start)
    help_text = config_dsl.section_help(
        f"{section}.{word}" if section else word
    ) or config_dsl.section_help(word)
    if not help_text:
        return None
    return {
        "contents": {"kind": "markdown", "value": f"**config** `{word}`\n\n{help_text}"},
        "range": {"start": offset_to_position(text, start),
                  "end": offset_to_position(text, end)},
    }


def config_document_symbols(text: str) -> list[dict[str, Any]]:
    """Outline of top-level keys, sections and named tasks in a config file."""
    from . import config_dsl

    data, _issues = config_dsl.parse_lkc(text)
    lines = text.splitlines()

    def line_of(key: str, after: int = 0) -> int:
        pattern = re.compile(r"\b" + re.escape(key) + r"\b")
        for number in range(after, len(lines)):
            if pattern.search(lines[number]):
                return number
        return 0

    def span_for(key: str, after: int = 0) -> dict[str, Any]:
        index = line_of(key, after)
        line = lines[index] if lines else ""
        column = line.find(key) if key in line else 0
        return {
            "start": {"line": index, "character": max(0, column)},
            "end": {"line": index, "character": max(0, column) + len(key)},
        }

    symbols: list[dict[str, Any]] = []
    for key, value in data.items():
        if key == "task" and isinstance(value, dict):
            children = []
            for name in value:
                children.append({
                    "name": name, "kind": 6,
                    "range": span_for(name), "selectionRange": span_for(name),
                })
            symbols.append({
                "name": "task", "kind": 9,
                "range": span_for("task"), "selectionRange": span_for("task"),
                "children": children,
            })
            continue
        children = []
        if isinstance(value, dict):
            for name in value:
                children.append({
                    "name": name, "kind": 10,
                    "range": span_for(name), "selectionRange": span_for(name),
                })
        symbols.append({
            "name": key, "kind": 9 if isinstance(value, dict) else 10,
            "range": span_for(key), "selectionRange": span_for(key),
            "children": children,
        })
    return symbols


# --------------------------------------------------------------------------
# VirtualASM (.vas) support (v0.2.4-PreRelease1)
# --------------------------------------------------------------------------

_VAS_INSTRUCTIONS: dict[str, tuple[str, str]] = {
    "MOVI": ("MOVI rD, imm", "Load a 64-bit immediate into register rD."),
    "MOV": ("MOV rD, rS", "Copy register rS into rD."),
    "ADD": ("ADD rD, rA, rB", "rD = rA + rB (64-bit wrapping)."),
    "SUB": ("SUB rD, rA, rB", "rD = rA - rB (64-bit wrapping)."),
    "MUL": ("MUL rD, rA, rB", "rD = rA * rB (64-bit wrapping)."),
    "DIV": ("DIV rD, rA, rB", "rD = rA / rB (truncated toward zero); division by zero raises VASM202."),
    "MOD": ("MOD rD, rA, rB", "rD = rA % rB (sign of the dividend); modulo by zero raises VASM202."),
    "AND": ("AND rD, rA, rB", "rD = rA & rB (bitwise AND)."),
    "OR": ("OR rD, rA, rB", "rD = rA | rB (bitwise OR)."),
    "XOR": ("XOR rD, rA, rB", "rD = rA ^ rB (bitwise XOR)."),
    "NEG": ("NEG rD, rA", "rD = -rA (arithmetic negation)."),
    "NOT": ("NOT rD, rA", "rD = ~rA (bitwise NOT)."),
    "CMP": ("CMP rA, rB", "Compare rA and rB as signed integers; sets the compare flag to -1/0/1."),
    "JMP": ("JMP label", "Jump unconditionally to label."),
    "JZ": ("JZ label", "Jump to label if the compare flag is 0 (same as JEQ)."),
    "JEQ": ("JEQ label", "Jump to label if the compare flag is 0 (same as JZ)."),
    "JNZ": ("JNZ label", "Jump to label if the compare flag is not 0."),
    "JGT": ("JGT label", "Jump to label if the compare flag is greater than 0."),
    "JLT": ("JLT label", "Jump to label if the compare flag is less than 0."),
    "LOAD": ("LOAD rD, [rA]", "rD = mem[rA]; an out-of-range address raises VASM203."),
    "STORE": ("STORE [rA], rS", "mem[rA] = rS; an out-of-range address raises VASM203."),
    "PUSH": ("PUSH rS", "Push rS onto the memory stack (sp -= 1; mem[sp] = rS)."),
    "POP": ("POP rD", "Pop the top of the memory stack into rD."),
    "CALL": ("CALL label", "Push the next pc and jump to label."),
    "RET": ("RET", "Pop a return address from the stack into pc."),
    "SET_SP": ("SET_SP imm", "Privileged: set sp to imm."),
    "GET_SP": ("GET_SP rD", "rD = sp."),
    "SET_PC": ("SET_PC imm", "Privileged: set pc to imm (must be in 0..size-1, else VASM205)."),
    "GET_PC": ("GET_PC rD", "rD = current pc (the index of the next instruction)."),
    "PRIV_ON": ("PRIV_ON", "Privileged: enter privileged mode."),
    "PRIV_OFF": ("PRIV_OFF", "Privileged: leave privileged mode."),
    "CALL_LK": ("CALL_LK name", "Privileged: call the exported Larkin function name with no arguments; an Int return value goes to r0."),
    "INT": ("INT vector", "Raise software interrupt vector (0..255) immediately."),
    "IRET": ("IRET", "Privileged: return from an interrupt, restoring pc, privileged mode and the interrupt flag."),
    "EI": ("EI", "Privileged: enable interrupts."),
    "DI": ("DI", "Privileged: disable interrupts."),
    "HALT": ("HALT", "Privileged: halt the VM (alias HLT)."),
    "HLT": ("HLT", "Privileged: halt the VM (alias of HALT)."),
    "NOP": ("NOP", "Do nothing."),
}

_VAS_LABEL_PREFIX = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*:")
_VAS_EXPORT_FN_RE = re.compile(r"\bexport\b[^\n;{}]*?\bfn\s+([A-Za-z_][A-Za-z0-9_]*)")
_VAS_REGISTER_RE = re.compile(r"\br([0-9]+)\b", re.IGNORECASE)
_VAS_REGISTER_DEFAULT = 16


def _is_vas_path(path: Path | None) -> bool:
    """True when ``path`` names a VirtualASM assembly source (``.vas``)."""
    return path is not None and path.suffix.lower() == ".vas"


def _is_vas_uri(uri: str | None) -> bool:
    """True when a document URI names a ``.vas`` file (even non-``file:``)."""
    if not isinstance(uri, str) or not uri:
        return False
    try:
        path = uri_to_path(uri)
    except Exception:  # pragma: no cover - defensive
        path = None
    if path is not None and _is_vas_path(path):
        return True
    cleaned = uri.split("?", 1)[0].split("#", 1)[0].lower()
    return cleaned.endswith(".vas")


def _is_vas_language(language_id: Any) -> bool:
    return isinstance(language_id, str) and language_id.strip().lower() in _VAS_LANGUAGE_IDS


def _is_vas_document(document: "Document") -> bool:
    """True when an open document is VirtualASM (by path, URI or languageId)."""
    return (
        _is_vas_path(getattr(document, "path", None))
        or _is_vas_language(getattr(document, "language_id", None))
        or _is_vas_uri(getattr(document, "uri", None))
    )


def _vas_line_range(source: str, line: int) -> dict[str, Any]:
    """LSP range covering 1-based VASM error ``line`` (the whole source line)."""
    starts = _line_starts(source) or [0]
    try:
        index = int(line) - 1
    except (TypeError, ValueError):  # pragma: no cover - defensive
        index = 0
    index = max(0, min(index, len(starts) - 1))
    start_offset = starts[index]
    end_offset = start_offset
    while end_offset < len(source) and source[end_offset] not in "\r\n":
        end_offset += 1
    return {
        "start": offset_to_position(source, start_offset),
        "end": offset_to_position(source, end_offset),
    }


def _vas_issue_to_lsp(source: str, issue: lsp_project.VasIssue) -> dict[str, Any]:
    return {
        "range": _vas_line_range(source, issue.line),
        "severity": int(getattr(issue, "severity", 1) or 1),
        "code": issue.code,
        "source": _VAS_SOURCE,
        "message": issue.message,
    }


def _vas_issues_to_lsp(
    source: str, issues: Iterable[lsp_project.VasIssue]
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for issue in issues:
        try:
            item = _vas_issue_to_lsp(source, issue)
        except Exception:  # pragma: no cover - defensive
            continue
        key = (item["code"], item["range"]["start"]["line"],
               item["range"]["start"]["character"], item["message"])
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    result.sort(key=lambda item: (
        item["range"]["start"]["line"],
        item["range"]["start"]["character"],
        str(item["code"]),
        item["message"],
    ))
    return result


def analyze_vas_source(source: str) -> list[dict[str, Any]]:
    """LSP diagnostics for one VirtualASM buffer (no project scan).

    Used for open ``.vas`` buffers and untitled VirtualASM documents; returns
    ``[]`` when the source assembles cleanly or when :mod:`larkin.vas` is not
    available in this installation.
    """
    try:
        issues = lsp_project.analyze_vas_source(source)
    except Exception:  # pragma: no cover - defensive
        return []
    return _vas_issues_to_lsp(source, issues)


def _strip_vas_comment(line: str) -> str:
    """Remove a ``;`` or ``#`` comment from one VirtualASM source line."""
    cut = len(line)
    for marker in (";", "#"):
        position = line.find(marker)
        if 0 <= position < cut:
            cut = position
    return line[:cut]


def _vas_label_defs(source: str) -> list[tuple[str, int, int]]:
    """Return ``(name, name_start, name_end)`` for labels defined in ``source``.

    Labels sit at the start of a line (several may share a line, e.g.
    ``start: loop: MOVI r0, 0``), are case-sensitive, and a ``name:`` inside a
    ``;``/``#`` comment is not a label definition.
    """
    labels: list[tuple[str, int, int]] = []
    offset = 0
    for raw_line in source.split("\n"):
        line = _strip_vas_comment(raw_line).rstrip("\r")
        position = 0
        while True:
            match = _VAS_LABEL_PREFIX.match(line, position)
            if match is None:
                break
            labels.append((match.group(1),
                           offset + match.start(1),
                           offset + match.end(1)))
            position = match.end()
        offset += len(raw_line) + 1
    return labels


def _vas_registers(source: str) -> list[str]:
    """Registers to offer for a ``.vas`` buffer: ``r0``..``r15`` plus used ``rN``."""
    stripped = "\n".join(_strip_vas_comment(line) for line in source.split("\n"))
    numbers = {str(index) for index in range(_VAS_REGISTER_DEFAULT)}
    for match in _VAS_REGISTER_RE.finditer(stripped):
        try:
            index = int(match.group(1))
        except ValueError:  # pragma: no cover - regex guarantees digits
            continue
        if 0 <= index <= 255:
            numbers.add(str(index))
    return [f"r{index}" for index in sorted(int(value) for value in numbers)]


def _vas_export_functions(
    path: Path | None, workspace_root: Path | None
) -> list[str]:
    """Best-effort ``export fn`` names from the project's Larkin files.

    Used for ``CALL_LK`` completion in ``.vas`` buffers.  Scans the project
    module table (same roots as the Larkin analysis); parse failures only mean
    fewer suggestions, never an error.
    """
    names: set[str] = set()
    try:
        index = lsp_project.build_index(
            path, workspace_root, max_files=2000, max_bytes=32 * 1024 * 1024
        )
    except Exception:  # pragma: no cover - defensive
        return []
    for module in list(index.project_modules.values()):
        module_path = getattr(module, "path", None)
        if not isinstance(module_path, Path):
            continue
        try:
            text = module_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # Ignore `//` comments so documentation mentioning `export fn` does
        # not turn into a CALL_LK suggestion.
        text = re.sub(r"//[^\n]*", "", text)
        for match in _VAS_EXPORT_FN_RE.finditer(text):
            names.add(match.group(1))
    return sorted(names)


def _vas_mnemonic_snippet(syntax: str) -> tuple[str, int | None]:
    """Return ``(insert_text, insert_text_format)`` for an instruction syntax.

    Instructions with operands become snippets with one placeholder per
    operand (``ADD ${1:rD}, ${2:rA}, ${3:rB}``); zero-operand instructions
    insert the plain mnemonic.
    """
    parts = syntax.split(" ", 1)
    name = parts[0]
    if len(parts) == 1 or not parts[1].strip():
        return name, None
    operands = parts[1].split(", ")
    snippet = name + " " + ", ".join(
        "${%d:%s}" % (index + 1, operand)
        for index, operand in enumerate(operands)
    )
    return snippet, 2


def _vas_mnemonic_items() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for mnemonic, (syntax, description) in _VAS_INSTRUCTIONS.items():
        insert_text, format_id = _vas_mnemonic_snippet(syntax)
        item: dict[str, Any] = {
            "label": mnemonic,
            "kind": _KIND["keyword"],
            "detail": syntax,
            "documentation": {
                "kind": "markdown",
                "value": f"{description}\n\n```vasm\n{syntax}\n```",
            },
            "insertText": insert_text,
        }
        if format_id is not None:
            item["insertTextFormat"] = format_id
        items.append(item)
    return items


def _vas_register_items(source: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for register in _vas_registers(source):
        index = register[1:]
        items.append({
            "label": register,
            "kind": _KIND["variable"],
            "detail": "register",
            "documentation": {
                "kind": "markdown",
                "value": (
                    f"General-purpose 64-bit signed register `{register}` "
                    f"(index {index}; arithmetic wraps on overflow). The default "
                    "machine has `r0`..`r15`."
                ),
            },
            "insertText": register,
        })
    return items


def _vas_label_items(source: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, name_start, _name_end in _vas_label_defs(source):
        if name in seen:
            continue
        seen.add(name)
        line = offset_to_position(source, name_start)["line"] + 1
        items.append({
            "label": name,
            "kind": 18,  # Reference: a label is a named code address
            "detail": "label",
            "documentation": {
                "kind": "markdown",
                "value": (
                    f"Label `{name}` defined on line {line} of this `.vas` "
                    "file; use it as the target of `JMP`/`JZ`/`JEQ`/`JNZ`/"
                    "`JGT`/`JLT`/`CALL`."
                ),
            },
            "insertText": name,
        })
    return items


def _vas_export_items(path: Path | None, workspace_root: Path | None) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for name in _vas_export_functions(path, workspace_root):
        items.append({
            "label": name,
            "kind": _KIND["function"],
            "detail": "Larkin export (CALL_LK)",
            "documentation": {
                "kind": "markdown",
                "value": (
                    f"Exported Larkin function `{name}`; invoke it from "
                    f"VirtualASM with `CALL_LK {name}` (privileged, no "
                    "arguments; an `Int` return value goes to `r0`)."
                ),
            },
            "insertText": name,
        })
    return items


def vas_completion_items(source: str, path: Path | None = None,
                         position: dict[str, Any] | None = None,
                         workspace_root: Path | None = None) -> list[dict[str, Any]]:
    """LSP ``CompletionItem`` list for a VirtualASM (``.vas``) document.

    Offers the instruction mnemonics (with operand snippets), the default
    ``r0``..``r15`` registers (plus any higher ``rN`` used in the buffer),
    labels defined in the buffer, and exported Larkin functions from the
    project for ``CALL_LK``.  Works for an empty document and for operand
    positions (the full list is returned; the client filters by the typed
    prefix).
    """
    del position  # The full list is returned; clients filter by prefix.
    items: list[dict[str, Any]] = []
    items.extend(_vas_mnemonic_items())
    items.extend(_vas_register_items(source))
    items.extend(_vas_label_items(source))
    items.extend(_vas_export_items(path, workspace_root))
    return _dedupe_by_label(items)


def vas_hover_at(source: str, position: dict[str, Any] | None = None,
                 uri: str | None = None) -> dict[str, Any] | None:
    """Return an LSP ``Hover`` for a VirtualASM document or ``None``."""
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, start, end = _word_at(source, offset)
    if not word:
        return None
    value: str | None = None
    # Labels (case-sensitive) win over case-insensitive mnemonics/registers.
    for name, name_start, _name_end in _vas_label_defs(source):
        if name == word:
            line = offset_to_position(source, name_start)["line"] + 1
            value = (
                f"**label** `{word}`\n\nLabel defined on line {line} of this "
                "`.vas` file; use it as a jump/call target (`JMP`, `JZ`, `JEQ`, "
                "`JNZ`, `JGT`, `JLT`, `CALL`)."
            )
            break
    if value is None:
        upper = word.upper()
        if upper in _VAS_INSTRUCTIONS:
            syntax, description = _VAS_INSTRUCTIONS[upper]
            value = (
                f"**instruction** `{upper}`\n\n{description}\n\n"
                f"```vasm\n{syntax}\n```"
            )
        elif re.fullmatch(r"[rR][0-9]+", word):
            index = int(word[1:])
            value = (
                f"**register** `r{index}`\n\nGeneral-purpose 64-bit signed "
                "register (arithmetic wraps on overflow). The default machine "
                "has `r0`..`r15`."
            )
    if value is None:
        return None
    return {"contents": {"kind": "markdown", "value": value},
            "range": {"start": offset_to_position(source, start),
                      "end": offset_to_position(source, end)}}


def vas_definition_at(source: str, path: Path | None = None,
                      position: dict[str, Any] | None = None,
                      uri: str | None = None) -> dict[str, Any] | None:
    """Best-effort ``textDocument/definition`` for labels in a ``.vas`` file."""
    position = position or {"line": 0, "character": 0}
    try:
        offset = position_to_offset(source, position)
    except Exception:  # pragma: no cover - defensive
        return None
    word, _start, _end = _word_at(source, offset)
    if not word:
        return None
    for name, name_start, name_end in _vas_label_defs(source):
        if name != word:
            continue
        if uri is None:
            if path is None:
                return None
            uri = path_to_uri(path)
        return {
            "uri": uri,
            "range": {"start": offset_to_position(source, name_start),
                      "end": offset_to_position(source, name_end)},
        }
    return None


def vas_document_symbols(source: str) -> list[dict[str, Any]]:
    """Document symbols for a ``.vas`` file: its label definitions."""
    symbols: list[dict[str, Any]] = []
    seen: set[str] = set()
    for name, name_start, name_end in _vas_label_defs(source):
        if name in seen:
            continue
        seen.add(name)
        line_index = offset_to_position(source, name_start)["line"]
        symbols.append({
            "name": name,
            "kind": 14,  # Constant: a label names a code address
            "detail": "label",
            "range": _vas_line_range(source, line_index + 1),
            "selectionRange": {
                "start": offset_to_position(source, name_start),
                "end": offset_to_position(source, name_end),
            },
        })
    symbols.sort(key=lambda item: (
        item["range"]["start"]["line"],
        item["range"]["start"]["character"],
        item["name"],
    ))
    return symbols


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
    language_id: str | None = None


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
    if _is_vas_path(path):
        return None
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
    if _is_vas_path(path):
        return []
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
        "completionProvider": {"triggerCharacters": [".", ":", "<"], "resolveProvider": False},
        "hoverProvider": True,
        "definitionProvider": True,
        "documentSymbolProvider": True,
        "workspaceSymbolProvider": True,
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
            # Directory scanning is lightweight even in light mode, so project
            # and standard-library awareness stays enabled on Termux.
            "project_analysis": True,
            "max_project_files": 300 if low_memory else 2000,
            "max_project_bytes": 4 * 1024 * 1024 if low_memory else 32 * 1024 * 1024,
            "low_memory": low_memory,
        }
        self.workspace_root: Path | None = None
        self._published_uris: set[str] = set()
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
            "workspace/symbol": self._on_workspace_symbol,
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
        capabilities = params.get("capabilities")
        completion = capabilities.get("textDocument", {}).get("completion", {}) \
            if isinstance(capabilities, dict) else {}
        item = completion.get("completionItem", {}) if isinstance(completion, dict) else {}
        self.overrides["snippets"] = bool(
            isinstance(item, dict) and item.get("snippetSupport") is True
        )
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
                self._publish_analysis()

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
        self._publish_analysis()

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
        language_id = text_document.get("languageId")
        self.documents[uri] = Document(
            uri=uri, text=text if isinstance(text, str) else "",
            version=version if isinstance(version, int) else None, path=uri_to_path(uri),
            language_id=language_id if isinstance(language_id, str) else None)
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
        self._published_uris.discard(uri)
        self.send({"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics",
                   "params": {"uri": uri, "diagnostics": []}})
        if self.documents:
            # Cross-file diagnostics: closing a buffer reverts it to the on-disk
            # version, so other open files may need updated diagnostics.
            self._publish_analysis(suppress={uri})

    # -- diagnostics ---------------------------------------------------
    def _scope_key(self, path: Path) -> Path:
        """Group open documents that belong to the same project/workspace."""
        norm = lsp_project.normalize_path(path)
        if norm.suffix.lower() == ".lks":
            # Scripts are standalone units and are analysed without project
            # scanning, so keep each one in its own analysis group.
            return norm
        try:
            from . import project
            root = project.find_project(norm.parent)
            if root is not None:
                return lsp_project.normalize_path(root)
        except Exception:  # pragma: no cover - defensive
            pass
        if self.workspace_root is not None:
            workspace = lsp_project.normalize_path(self.workspace_root)
            try:
                norm.relative_to(workspace)
                return workspace
            except ValueError:
                pass
        return norm.parent

    def _diagnostics_by_uri(self) -> dict[str, list[dict[str, Any]]]:
        """Analyse every open document group; return diagnostics per URI."""
        if not self.overrides.get("diagnostics", True):
            return {}
        groups: dict[Path, list[Document]] = {}
        pathless: list[Document] = []
        standalone_vas: list[Document] = []
        config_results: dict[str, list[dict[str, Any]]] = {}
        for document in self.documents.values():
            if _is_config_document(document):
                # Config DSL buffers have their own diagnostics path; never
                # feed the DSL text to the Larkin compiler pipeline.
                try:
                    config_results[document.uri] = config_diagnostics(document.text)
                except Exception:
                    _log_exception(self.stderr, "config diagnostics failed")
                    config_results[document.uri] = []
                continue
            if _is_vas_document(document) and not _is_vas_path(document.path):
                # VirtualASM buffer without a `.vas` path (untitled buffer or a
                # languageId-only document): assemble it standalone and never
                # hand it to the Larkin parser.
                standalone_vas.append(document)
                continue
            if document.path is None:
                pathless.append(document)
                continue
            groups.setdefault(self._scope_key(document.path), []).append(document)
        results: dict[str, list[dict[str, Any]]] = {}
        uri_by_path: dict[Path, str] = {}
        for document in self.documents.values():
            if document.path is not None:
                uri_by_path[lsp_project.normalize_path(document.path)] = document.uri
        for _scope, docs in groups.items():
            overlays: dict[Path, str] = {}
            larkin_docs: list[Document] = []
            vas_docs: list[Document] = []
            for document in docs:
                if document.path is None:
                    continue
                overlays[lsp_project.normalize_path(document.path)] = document.text
                if _is_vas_document(document):
                    vas_docs.append(document)
                else:
                    larkin_docs.append(document)
            # Keep the module-analysis anchor on a Larkin buffer when the group
            # has one; a group of only `.vas` files uses its `.vas` path so
            # `analyze_documents` can derive the project root and scan for
            # project `.vas` files.
            anchor = larkin_docs[0].path if larkin_docs else vas_docs[0].path
            try:
                diagnostics_by_path = analyze_documents(
                    overlays,
                    anchor,
                    lang=self.overrides.get("lang"),
                    workspace_root=self.workspace_root,
                    project_analysis=bool(self.overrides.get("project_analysis", True)),
                    max_project_files=self.overrides.get("max_project_files"),
                    max_project_bytes=self.overrides.get("max_project_bytes"),
                )
            except Exception:
                _log_exception(self.stderr, "diagnostics failed")
                diagnostics_by_path = {}
            for path, diagnostics in diagnostics_by_path.items():
                if path == lsp_project.BUFFER_PATH or not diagnostics:
                    continue
                uri = uri_by_path.get(path, path_to_uri(path))
                results[uri] = diagnostics
        for document in pathless:
            try:
                diagnostics = analyze_document(
                    document.text,
                    None,
                    lang=self.overrides.get("lang"),
                    workspace_root=self.workspace_root,
                    project_analysis=bool(self.overrides.get("project_analysis", True)),
                    max_project_files=self.overrides.get("max_project_files"),
                    max_project_bytes=self.overrides.get("max_project_bytes"),
                )
            except Exception:
                _log_exception(self.stderr, "diagnostics failed")
                diagnostics = []
            results[document.uri] = diagnostics
        for document in standalone_vas:
            try:
                diagnostics = analyze_vas_source(document.text)
            except Exception:
                _log_exception(self.stderr, "VirtualASM diagnostics failed")
                diagnostics = []
            results[document.uri] = diagnostics
        results.update(config_results)
        return results

    def _publish_analysis(self, suppress: set[str] | None = None) -> None:
        """Publish diagnostics for open files and cross-file diagnostics."""
        suppress = suppress or set()
        results = self._diagnostics_by_uri()
        published: set[str] = set()
        for uri in sorted(self.documents):
            if uri in suppress:
                continue
            document = self.documents[uri]
            params: dict[str, Any] = {
                "uri": uri,
                "diagnostics": results.get(uri, []),
            }
            if document.version is not None:
                params["version"] = document.version
            self.send({
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": params,
            })
            published.add(uri)
        for uri in sorted(results):
            if uri in self.documents or uri in suppress:
                continue
            diagnostics = results[uri]
            if not diagnostics:
                continue
            self.send({
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": diagnostics},
            })
            published.add(uri)
        stale = (self._published_uris - published) - suppress
        for uri in sorted(stale):
            self.send({
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": []},
            })
        self._published_uris = (self._published_uris - suppress) | published

    def _publish_diagnostics(self, document: Document) -> None:
        """Recompute and publish diagnostics for every open document."""
        self._publish_analysis()

    # -- language features --------------------------------------------
    def _open_sources(self) -> dict[Path, str]:
        """Unsaved Larkin buffers, keyed by path, for cross-file lookups."""
        return {
            document.path: document.text
            for document in self.documents.values()
            if (document.path is not None and not _is_vas_document(document)
                    and not _is_config_document(document))
        }

    def _on_completion(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        position = self._require_position(params)
        if document is None:
            return []
        if _is_vas_document(document):
            return vas_completion_items(
                document.text, document.path, position,
                workspace_root=self.workspace_root,
            )
        snippets = bool(self.overrides.get("snippets"))
        if _is_config_document(document):
            return config_completion_items(document.text, position, snippets=snippets)
        return completion_items(
            document.text, document.path, position,
            workspace_root=self.workspace_root, snippets=snippets,
        )

    def _on_hover(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        if document is None:
            return None
        if _is_vas_document(document):
            return vas_hover_at(document.text, position, document.uri)
        if _is_config_document(document):
            return config_hover_at(document.text, position)
        return hover_at(
            document.text, document.path, position, document.uri,
            workspace_root=self.workspace_root, open_sources=self._open_sources(),
        )

    def _on_definition(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        if document is None:
            return None
        if _is_vas_document(document):
            return vas_definition_at(document.text, document.path, position, document.uri)
        if _is_config_document(document):
            return None
        return definition_at(
            document.text, document.path, position, document.uri,
            workspace_root=self.workspace_root, open_sources=self._open_sources(),
        )

    def _on_document_symbol(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        if document is None:
            return []
        if _is_vas_document(document):
            return vas_document_symbols(document.text)
        if _is_config_document(document):
            return config_document_symbols(document.text)
        return document_symbols(document.text, document.path)

    def _on_workspace_symbol(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        query = params.get("query") if isinstance(params, dict) else None
        if not isinstance(query, str):
            query = ""
        path: Path | None = None
        for document in self.documents.values():
            if (document.path is not None and not _is_vas_document(document)
                    and not _is_config_document(document)):
                path = document.path
                break
        return workspace_symbols(
            query, path, workspace_root=self.workspace_root,
            open_sources=self._open_sources(),
        )

    def _on_signature_help(self, params: dict[str, Any]) -> dict[str, Any] | None:
        document = self._document_for(params)
        position = self._require_position(params)
        if (document is None or _is_vas_document(document)
                or _is_config_document(document)):
            return None
        return signature_help(document.text, document.path, position)

    def _on_folding_range(self, params: dict[str, Any]) -> list[dict[str, Any]]:
        document = self._document_for(params)
        if (document is None or _is_vas_document(document)
                or _is_config_document(document)):
            return []
        return folding_ranges(document.text, document.path)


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

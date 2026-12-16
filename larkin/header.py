"""Compile-time header definitions (``#let ... = <value>``).

Header definitions are compiler input, not runtime data.  They may appear:

* at the top of any ``.lk`` file -- before the first declaration, attribute
  lines and comments are allowed before them; and
* in a companion ``.lki`` (Larkin Include) file next to the module.

The preprocessor runs *before* lexing and parsing: recognised ``#let`` lines
are parsed, evaluated and removed from the source (replaced by empty lines so
that line numbers are preserved).  The resulting :class:`CompileContext` is
attached to the parsed module and merged into one project-wide context.

Syntax accepted (``::`` and ``.`` are equivalent separators)::

    #let ~:head_define::test = <True>          // anonymous, key retained
    #let head_define::entry = <"start">        // named form, key == name
    #let name:config::mode = <"debug">         // explicit binder + key

Values are angle-bracketed compile-time literals: ``<True>``, ``<False>``,
``<42>``, ``<-1>``, ``<3.5>`` and ``<"text">``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .diag import DiagnosticBag
from .span import Span

__all__ = [
    "CompileContext",
    "HeaderSyntaxError",
    "HeaderValue",
    "RESERVED_KEYS",
    "preprocess_file",
    "preprocess_source",
    "read_context",
]

#: Reserved ``head_define::*`` keys: name -> (kind, allowed values or None).
RESERVED_KEYS: dict[str, tuple[str, frozenset[str] | None]] = {
    "head_define::test": ("bool", None),
    "head_define::entry": ("str", None),
    "head_define::no_std": ("bool", None),
    "head_define::lang": ("str", frozenset({"en", "zh"})),
}

_HEADER_PREFIX = "#let"
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INT_RE = re.compile(r"[+-]?[0-9][0-9_]*")
_FLOAT_RE = re.compile(
    r"[+-]?(?:[0-9][0-9_]*)?\.[0-9][0-9_]*(?:[eE][+-]?[0-9]+)?"
    r"|[+-]?[0-9][0-9_]*(?:[eE][+-]?[0-9]+)"
)


class HeaderSyntaxError(ValueError):
    """Raised internally for a malformed ``#let`` line."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(slots=True)
class HeaderValue:
    """One evaluated header value with its source location."""

    path: str
    kind: str  # "bool" | "str" | "int" | "float"
    value: Any
    span: Span

    def render(self) -> str:
        if self.kind == "bool":
            return "True" if self.value else "False"
        if self.kind == "str":
            return json.dumps(self.value)
        return repr(self.value)


@dataclass
class CompileContext:
    """Project-wide compile-time key/value store populated by ``#let``."""

    values: dict[str, HeaderValue] = field(default_factory=dict)

    # -- queries -------------------------------------------------------
    def get(self, path: str) -> HeaderValue | None:
        return self.values.get(path)

    def get_value(self, path: str, default: Any = None) -> Any:
        entry = self.values.get(path)
        return default if entry is None else entry.value

    def get_bool(self, path: str, default: bool = False) -> bool:
        value = self.get_value(path, default)
        return value if isinstance(value, bool) else default

    def get_str(self, path: str, default: str = "") -> str:
        value = self.get_value(path, default)
        return value if isinstance(value, str) else default

    @property
    def is_test(self) -> bool:
        return self.get_bool("head_define::test")

    @property
    def entry_name(self) -> str:
        return self.get_str("head_define::entry", "main") or "main"

    @property
    def no_std(self) -> bool:
        return self.get_bool("head_define::no_std")

    @property
    def lang(self) -> str | None:
        value = self.get_str("head_define::lang", "")
        return value if value in ("en", "zh") else None

    def is_empty(self) -> bool:
        return not self.values

    # -- mutation ------------------------------------------------------
    def define(
        self,
        path: str,
        kind: str,
        value: Any,
        span: Span,
        bag: DiagnosticBag,
    ) -> None:
        previous = self.values.get(path)
        if previous is not None:
            bag.add(
                "W0701",
                span,
                path=path,
                labels=[],
            )
        self.values[path] = HeaderValue(path, kind, value, span)

    def merge(
        self, other: "CompileContext", bag: DiagnosticBag | None = None
    ) -> None:
        """Merge ``other`` into ``self`` (later definitions win)."""
        for path, entry in other.values.items():
            if bag is not None and path in self.values:
                bag.add("W0701", entry.span, path=path)
            self.values[path] = entry

    def to_dict(self) -> dict[str, Any]:
        return {
            path: {"kind": value.kind, "value": value.value}
            for path, value in self.values.items()
        }


# ---------------------------------------------------------------------------
# Header-zone scanning
# ---------------------------------------------------------------------------

_DECL_START = (
    "fn", "struct", "enum", "trait", "impl", "import", "export",
)
_ATTRIBUTE_LIKE = ("@", "#cfg", "#[", "#!")


def _line_is_header_candidate(stripped: str) -> bool:
    return stripped == _HEADER_PREFIX or stripped.startswith(_HEADER_PREFIX + " ")


def _header_zone_end(text: str) -> int:
    """Return the line index where the header zone ends (exclusive)."""
    lines = text.split("\n")
    index = 0
    in_block_comment = False
    while index < len(lines):
        stripped = lines[index].strip()
        if in_block_comment:
            if "*/" in stripped:
                in_block_comment = False
            index += 1
            continue
        if not stripped:
            index += 1
            continue
        if stripped.startswith("//"):
            index += 1
            continue
        if stripped.startswith("/*"):
            in_block_comment = "*/" not in stripped
            index += 1
            continue
        if stripped.startswith(_ATTRIBUTE_LIKE):
            index += 1
            continue
        if _line_is_header_candidate(stripped):
            index += 1
            continue
        break
    return index


# ---------------------------------------------------------------------------
# One-line parser
# ---------------------------------------------------------------------------


def _is_name_start(char: str) -> bool:
    return char.isalpha() or char == "_"


def _read_path(text: str, index: int) -> tuple[list[str], int]:
    """Read ``a::b.c`` into segments; return ``(segments, new_index)``."""
    while index < len(text) and text[index].isspace():
        index += 1
    match = _NAME_RE.match(text, index)
    if match is None:
        raise HeaderSyntaxError("expected a header key")
    segments = [match.group(0)]
    index = match.end()
    while True:
        rest = text[index:]
        stripped = rest.lstrip()
        offset = len(rest) - len(stripped)
        if stripped.startswith("::"):
            index += offset + 2
        elif stripped.startswith("."):
            index += offset + 1
        else:
            break
        match = _NAME_RE.match(text, index)
        if match is None:
            raise HeaderSyntaxError("expected a name after the path separator")
        segments.append(match.group(0))
        index = match.end()
    return segments, index


def _skip_space(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _parse_value(text: str, index: int) -> tuple[str, Any, int]:
    """Parse ``<literal>`` starting at ``index``; return (kind, value, index)."""
    text = text.rstrip()
    if index >= len(text) or text[index] != "<":
        raise HeaderSyntaxError("expected a compile-time value in angle brackets")
    depth = 0
    end = -1
    for position in range(index, len(text)):
        char = text[position]
        if char == "<":
            depth += 1
        elif char == ">":
            depth -= 1
            if depth == 0:
                end = position
                break
    if end < 0:
        raise HeaderSyntaxError("unterminated `<...>` value")
    inner = text[index + 1 : end].strip()
    if not inner:
        raise HeaderSyntaxError("empty `<...>` value")
    tail = text[end + 1 :].strip()
    if tail:
        raise HeaderSyntaxError(
            f"unexpected text after the value: {tail!r}"
        )
    if inner == "True":
        return "bool", True, end + 1
    if inner == "False":
        return "bool", False, end + 1
    if inner.startswith('"'):
        try:
            parsed = json.loads(inner)
        except (json.JSONDecodeError, ValueError):
            raise HeaderSyntaxError(
                "malformed string value (use escapes such as \\\" and \\\\)"
            ) from None
        if not isinstance(parsed, str):
            raise HeaderSyntaxError("malformed string value")
        return "str", parsed, end + 1
    if _INT_RE.fullmatch(inner):
        return "int", int(inner.replace("_", "")), end + 1
    if _FLOAT_RE.fullmatch(inner):
        return "float", float(inner.replace("_", "")), end + 1
    raise HeaderSyntaxError(
        f"unsupported value {inner!r}; use <True>, <False>, "
        "<integer>, <float> or <\"string\">"
    )


def _parse_header_line(
    line: str,
) -> tuple[str, str, str, Any]:
    """Parse one ``#let`` line into ``(binder, key, kind, value)``."""
    match = re.match(r"\s*#let\b(.*)$", line)
    if match is None:
        raise HeaderSyntaxError("expected `#let`")
    rest = match.group(1)
    index = _skip_space(rest, 0)
    if index >= len(rest):
        raise HeaderSyntaxError("expected a name or `~` after `#let`")
    if rest[index] == "~":
        binder = "~"
        index += 1
        index = _skip_space(rest, index)
        if index >= len(rest) or rest[index] != ":":
            raise HeaderSyntaxError("expected `:` after the `~` placeholder")
        index += 1
        segments, index = _read_path(rest, index)
        key = "::".join(segments)
    else:
        segments, index = _read_path(rest, index)
        binder = "::".join(segments)
        index = _skip_space(rest, index)
        if index < len(rest) and rest[index] == ":":
            index += 1
            segments, index = _read_path(rest, index)
            key = "::".join(segments)
        else:
            key = binder
    index = _skip_space(rest, index)
    if index >= len(rest) or rest[index] != "=":
        raise HeaderSyntaxError("expected `=` between the key and its value")
    index = _skip_space(rest, index + 1)
    kind, value, _end = _parse_value(rest, index)
    return binder, key, kind, value


# ---------------------------------------------------------------------------
# Diagnostics helpers
# ---------------------------------------------------------------------------


def _line_span(path: str, line_number: int, text: str) -> Span:
    start = len(text) - len(text.lstrip())
    start_col = start + 1
    end_col = max(start_col + 1, len(text.rstrip()) + 1)
    return Span(str(path), line_number, start_col, line_number, end_col, 0, 0)


def _validate_reserved(
    key: str, kind: str, value: Any, span: Span, bag: DiagnosticBag
) -> bool:
    spec = RESERVED_KEYS.get(key)
    if spec is None:
        if key.startswith("head_define::"):
            bag.add("W0702", span, path=key)
        return True
    expected_kind, allowed = spec
    if kind != expected_kind:
        expected_name = "Bool" if expected_kind == "bool" else "Str"
        bag.add(
            "E0702",
            span,
            path=key,
            expected=expected_name,
            found=kind.capitalize(),
        )
        return False
    if allowed is not None and value not in allowed:
        bag.add(
            "E0702",
            span,
            path=key,
            expected="one of en, zh",
            found=json.dumps(value),
        )
        return False
    return True


# ---------------------------------------------------------------------------
# Preprocessing
# ---------------------------------------------------------------------------


def _preprocess_text(
    source: str, file: str, bag: DiagnosticBag, context: CompileContext
) -> str:
    """Collect header definitions from ``source`` and return cleaned source."""
    end = _header_zone_end(source)
    lines = source.split("\n")
    new_lines = list(lines)
    changed = False
    for index in range(end):
        line = lines[index]
        if not _line_is_header_candidate(line.strip()):
            continue
        span = _line_span(file, index + 1, line)
        try:
            _binder, key, kind, value = _parse_header_line(line)
        except HeaderSyntaxError as error:
            bag.add("E0701", span, detail=error.detail)
        else:
            if _validate_reserved(key, kind, value, span, bag):
                context.define(key, kind, value, span, bag)
        # Remove the line but keep the line number stable.
        new_lines[index] = ""
        changed = True
    if not changed:
        return source
    return "\n".join(new_lines)


def preprocess_source(
    source: str, file: str, bag: DiagnosticBag
) -> tuple[str, CompileContext]:
    """Collect head definitions from ``source`` (used by tests and tooling)."""
    context = CompileContext()
    cleaned = _preprocess_text(source, file, bag, context)
    return cleaned, context


def preprocess_source_file(
    source: str, path: str | Path, bag: DiagnosticBag
) -> tuple[str, CompileContext]:
    """Preprocess in-memory ``source`` as the content of ``path``.

    Unlike :func:`preprocess_source`, the companion ``.lki`` file next to
    ``path`` is merged first, matching :func:`preprocess_file`.  The language
    server uses this for unsaved editor buffers while still honouring header
    includes on disk.
    """
    path = Path(path)
    context = CompileContext()
    include = path.with_suffix(".lki")
    try:
        if include.is_file():
            include_source = include.read_text(encoding="utf-8")
            _preprocess_text(include_source, str(include), bag, context)
    except (OSError, UnicodeError):
        from .span import synthetic_span

        bag.add("E5001", synthetic_span(str(path)), module=str(path))
        return "", context
    cleaned = _preprocess_text(source, str(path), bag, context)
    return cleaned, context


def preprocess_file(
    path: str | Path, bag: DiagnosticBag
) -> tuple[str, CompileContext]:
    """Read ``path`` plus its companion ``.lki`` and return cleaned source."""
    from . import langdebug

    path = Path(path)
    langdebug.log("header/start", path=str(path), include=str(path.with_suffix(".lki")))
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        from .span import synthetic_span

        langdebug.log("header/read-failed", path=str(path), error=str(exc))
        empty = CompileContext()
        bag.add("E5001", synthetic_span(str(path)), module=str(path))
        return "", empty
    cleaned, context = preprocess_source_file(source, path, bag)
    langdebug.log(
        "header/done",
        path=str(path),
        chars=len(source),
        language=context.lang,
        keys=len(context.values),
    )
    return cleaned, context


def read_context(path: str | Path) -> CompileContext:
    """Read a header context without reporting diagnostics (probe only)."""
    _source, context = preprocess_file(path, DiagnosticBag())
    return context

"""Token-based source formatter for Larkin (ARCHITECTURE section 12).

Design
------
The formatter is deliberately *token and line preserving*:

* the lexer supplies the meaningful token sequence; comments are recovered
  from the gaps between tokens (the lexer drops ordinary comments) so they can
  be emitted verbatim;
* every line break that existed in the input is preserved (blank runs collapse
  to a single blank line), therefore the statement structure seen by the parser
  never changes;
* only horizontal spacing and indentation are recomputed.

The output is checked to be idempotent (``format(format(x)) == format(x)``) and
to lex to the same non-trivia token sequence as the input (the single
documented exception is ``format.trailing_comma`` inserting a ``,`` before the
``]`` of a multiline array literal).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .diag import DiagnosticBag
from .lexer import tokenize
from .project import FormatOptions
from .tokens import PUNCTUATION, Token

__all__ = ["FormatResult", "format_source", "format_file"]

_TOP_LEVEL_DECLARATIONS = frozenset(
    {"fn", "struct", "enum", "trait", "impl", "import", "export", "class", "team",
     "const", "static"}
)
_AMBIGUOUS_UNARY = frozenset({"-", "+", "&", "*", "++", "--"})
_VALUE_ENDING_KINDS = frozenset(
    {
        "IDENT",
        "INT",
        "FLOAT",
        "STR",
        "CHAR",
        "true",
        "false",
        "nil",
        ")",
        "]",
        "}",
        "?",
    }
)
_HEADER_LINE_PREFIXES = ("@", "#", "//", "/*", "*")


@dataclass
class FormatResult:
    """The formatting outcome.

    ``text`` is the proposed (or written) source; ``changed`` is ``True`` when
    it differs from the input.
    """

    text: str
    changed: bool


# ---------------------------------------------------------------------------
# Comment recovery
# ---------------------------------------------------------------------------


@dataclass
class _Comment:
    start: int
    end: int


def _scan_comments(source: str) -> list[_Comment]:
    """Find all ``//`` and ``/* ... */`` comments, skipping literals."""
    comments: list[_Comment] = []
    i = 0
    length = len(source)
    while i < length:
        ch = source[i]
        if ch == "/" and i + 1 < length and source[i + 1] == "/":
            j = i + 2
            while j < length and source[j] not in "\n\r":
                j += 1
            comments.append(_Comment(i, j))
            i = j
            continue
        if ch == "/" and i + 1 < length and source[i + 1] == "*":
            start = i
            i += 2
            depth = 1
            while i < length and depth > 0:
                if source.startswith("/*", i):
                    depth += 1
                    i += 2
                elif source.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
            comments.append(_Comment(start, i))
            continue
        if ch == "r" and i + 1 < length and source[i + 1] == '"':
            i += 1
            if source.startswith('"""', i):
                i += 3
                end = source.find('"""', i)
                i = length if end < 0 else end + 3
            else:
                i += 1
                while i < length and source[i] not in '"\n\r':
                    i += 1
                if i < length and source[i] == '"':
                    i += 1
            continue
        if ch == '"':
            if source.startswith('"""', i):
                i += 3
                while i < length:
                    if source[i] == "\\":
                        i += 2
                        continue
                    if source.startswith('"""', i):
                        i += 3
                        break
                    i += 1
            else:
                i += 1
                while i < length:
                    current = source[i]
                    if current == "\\":
                        i += 2
                        continue
                    if current == '"':
                        i += 1
                        break
                    if current in "\n\r":
                        break
                    i += 1
            continue
        if ch == "'":
            i += 1
            while i < length:
                current = source[i]
                if current == "\\":
                    i += 2
                    continue
                if current == "'":
                    i += 1
                    break
                if current in "\n\r":
                    break
                i += 1
            continue
        i += 1
    return comments


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


@dataclass
class _Event:
    kind: str  # "token" | "comment"
    text: str
    token: Token | None
    start: int
    end: int


def _build_events(source: str, tokens: list[Token]) -> list[_Event]:
    events: list[_Event] = []
    for token in tokens:
        if token.kind in ("NEWLINE", "EOF", "DOC_COMMENT"):
            # DOC_COMMENT is recovered by the comment scanner, which keeps the
            # exact ``///`` spelling.
            continue
        events.append(
            _Event(
                kind="token",
                text=token.text,
                token=token,
                start=token.span.start_offset,
                end=token.span.end_offset,
            )
        )
    for comment in _scan_comments(source):
        events.append(
            _Event(
                kind="comment",
                text=source[comment.start:comment.end],
                token=None,
                start=comment.start,
                end=comment.end,
            )
        )
    events.sort(key=lambda event: event.start)
    return events


def _count_newlines(text: str) -> int:
    """Number of line breaks in ``text``."""
    return text.count("\n")


# ---------------------------------------------------------------------------
# Output writer
# ---------------------------------------------------------------------------


class _Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.current = ""

    def append(self, text: str) -> None:
        if "\n" not in text:
            self.current += text
            return
        parts = text.split("\n")
        self.current += parts[0]
        for part in parts[1:-1]:
            self.lines.append(self.current)
            self.current = part
        self.lines.append(self.current)
        self.current = parts[-1]

    def end_line(self) -> None:
        if self.current:
            self.lines.append(self.current.rstrip())
        self.current = ""

    def blank(self) -> None:
        if self.lines and self.lines[-1] != "":
            self.lines.append("")


# ---------------------------------------------------------------------------
# Spacing rules
# ---------------------------------------------------------------------------


def _is_prefix_position(previous: _Event | None) -> bool:
    """Whether an ambiguous operator in the current position is a prefix one."""
    if previous is None:
        return True
    if previous.kind != "token" or previous.token is None:
        return False
    return previous.token.kind not in _VALUE_ENDING_KINDS


def _is_array_literal(previous: _Event | None) -> bool:
    """Whether a ``[`` opening here starts an array literal (not indexing)."""
    if previous is None:
        return True
    if previous.kind != "token" or previous.token is None:
        return True
    return previous.token.kind not in _VALUE_ENDING_KINDS


def _tokens_would_merge(previous_text: str, current_text: str) -> bool:
    """Would omitting whitespace fuse two tokens into a different one?"""
    if not previous_text or not current_text:
        return False
    joined = previous_text + current_text
    for punct in PUNCTUATION:
        # Only a *longer* punctuation spelling can be formed by joining;
        # `++` followed by `n` is not a merge (it is the prefix operator).
        if len(punct) > max(1, len(previous_text)) and joined.startswith(punct):
            return True
    return False


def _separator(
    previous: _Event | None, token: Token, previous_was_prefix: bool,
    turbofish: bool = False,
) -> str:
    """Whitespace between ``previous`` and ``token`` on the same line."""
    if previous is None:
        return ""
    if turbofish:
        # `name::<T, U>` is one syntactic unit, not comparisons.
        return ""
    if previous.kind == "comment":
        return " "
    assert previous.token is not None
    current_kind = token.kind
    previous_kind = previous.token.kind
    if current_kind in (")", "]", ",", ";", ":"):
        return ""
    if current_kind in (".", "..", "::"):
        return ""
    if previous_kind == "&" and current_kind == "mut":
        return ""  # `&mut x` is one borrow operator, not bitwise-and + keyword
    if current_kind == "?":
        return ""
    if previous_kind in (".", "..", "::"):
        return ""
    if previous_kind in ("(", "["):
        return ""
    if current_kind == "(" and previous_kind == "!":
        # macro invocation: `name!(...)`
        return ""
    if previous_kind == "$":
        return ""
    if current_kind in ("@", "#"):
        return ""
    if previous_kind in ("@", "#"):
        return ""
    if current_kind in ("(", "["):
        if previous_kind in _VALUE_ENDING_KINDS:
            return ""
        if previous_kind == "fn":
            return ""
        return " "
    if current_kind == "{":
        return " "
    if previous_kind == "{":
        if current_kind == "}":
            return ""
        return " "
    if current_kind == "}":
        return " "
    if current_kind == "!" and previous_kind in _VALUE_ENDING_KINDS:
        # postfix optional unwrap binds tightly: `value!`
        return ""
    if previous_kind == "}":
        return " "
    if previous_kind in ("!", "~"):
        if _tokens_would_merge(previous.token.text, token.text):
            return " "
        return ""
    if previous_kind in _AMBIGUOUS_UNARY and previous_was_prefix:
        if _tokens_would_merge(previous.token.text, token.text):
            return " "
        return ""
    return " "


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


@dataclass
class _Bracket:
    close_kind: str
    is_array: bool = False
    multiline: bool = False


def _maybe_blank_before_top_level(writer: _Writer) -> None:
    """Insert the blank line that separates top-level declarations."""
    if not writer.lines:
        return
    last = writer.lines[-1]
    if not last.strip():
        return
    stripped = last.lstrip()
    if stripped.startswith(_HEADER_LINE_PREFIXES):
        return
    if stripped in ("export",):
        return
    writer.blank()


def _insert_trailing_comma(writer: _Writer) -> None:
    """Add a ``,`` before a closing ``]`` on the previous or current line."""
    if writer.current:
        if writer.current.rstrip().endswith(","):
            return
        writer.append(",")
        return
    for index in range(len(writer.lines) - 1, -1, -1):
        line = writer.lines[index]
        if not line.strip():
            continue
        if line.rstrip().endswith(","):
            return
        writer.lines[index] = line.rstrip() + ","
        return


def _render(events: list[_Event], source: str, options: FormatOptions) -> str:
    unit = options.indent
    writer = _Writer()
    brace_depth = 0
    bracket_depth = 0
    stack: list[_Bracket] = []
    previous: _Event | None = None
    previous_was_prefix = False
    turbofish_active = False
    turbofish_tail = False
    for event in events:
        breaks = (
            _count_newlines(source[previous.end:event.start])
            if previous is not None
            else 0
        )
        if breaks > 0:
            for entry in stack:
                entry.multiline = True
        if event.kind == "comment":
            if breaks > 0:
                writer.end_line()
                if breaks > 1:
                    writer.blank()
            if not writer.current:
                if brace_depth == 0 and bracket_depth == 0:
                    _maybe_blank_before_top_level(writer)
                writer.append(" " * (unit * (brace_depth + bracket_depth)))
            else:
                writer.append(" ")
            writer.append(event.text)
            previous = event
            continue
        token = event.token
        assert token is not None
        closing: _Bracket | None = None
        if token.kind == "}":
            brace_depth = max(0, brace_depth - 1)
        elif token.kind == ")":
            if stack and stack[-1].close_kind == ")":
                closing = stack.pop()
            bracket_depth = max(0, bracket_depth - 1)
        elif token.kind == "]":
            if stack and stack[-1].close_kind == "]":
                closing = stack.pop()
            bracket_depth = max(0, bracket_depth - 1)
        if breaks > 0:
            writer.end_line()
            if breaks > 1:
                writer.blank()
        if not writer.current:
            if (
                brace_depth == 0
                and bracket_depth == 0
                and (
                    token.kind in _TOP_LEVEL_DECLARATIONS
                    or token.kind in ("@", "#")
                )
            ):
                _maybe_blank_before_top_level(writer)
            writer.append(" " * (unit * (brace_depth + bracket_depth)))
        else:
            prev_token = previous.token if previous is not None else None
            if (token.kind == "<" and prev_token is not None
                    and prev_token.kind == "::"):
                turbofish_active = True
            writer.append(_separator(previous, token, previous_was_prefix,
                                     turbofish_active or turbofish_tail))
            if turbofish_active and token.kind == ">":
                turbofish_active = False
                turbofish_tail = True
            else:
                turbofish_tail = False
        if (
            token.kind == "]"
            and closing is not None
            and closing.is_array
            and closing.multiline
            and options.trailing_comma
        ):
            previous_is_token = previous is not None and previous.kind == "token"
            if previous_is_token and previous.token is not None:
                if previous.token.kind not in (",", "["):
                    _insert_trailing_comma(writer)
        writer.append(token.text)
        if token.kind == "(":
            stack.append(_Bracket(")", is_array=False))
            bracket_depth += 1
        elif token.kind == "[":
            stack.append(_Bracket("]", is_array=_is_array_literal(previous)))
            bracket_depth += 1
        elif token.kind == "{":
            brace_depth += 1
        previous_was_prefix = (
            token.kind in _AMBIGUOUS_UNARY
            # A line break resets the "value ending" context, so `-`/`*` at
            # the start of a line is still a prefix operator.
            and (breaks > 0 or _is_prefix_position(previous))
        )
        previous = event
    writer.end_line()
    while writer.lines and not writer.lines[-1].strip():
        writer.lines.pop()
    if not writer.lines:
        return ""
    return "\n".join(writer.lines) + "\n"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def format_source(
    source: str,
    file: str,
    options: FormatOptions,
    bag: DiagnosticBag | None = None,
) -> FormatResult:
    """Format ``source`` and return the proposed text.

    Lexically invalid input is returned unchanged; the lexer's ``E0xxx``
    diagnostics are appended to ``bag`` (a private bag is used when ``bag`` is
    ``None``) and the formatter never raises.
    """
    options = options if options is not None else FormatOptions()
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    # Header definitions (`#let ... = <...>`) are compiler metadata, not
    # ordinary syntax: keep their exact spelling instead of re-spacing them.
    protected, header_like = _protect_header_lines(normalized)
    local_bag = DiagnosticBag()
    tokens = tokenize(protected, file, local_bag)
    if bag is not None:
        bag.extend(local_bag)
    if local_bag.has_errors:
        return FormatResult(source, False)
    events = _build_events(protected, tokens)
    text = _render(events, protected, options)
    if header_like:
        text = _restore_header_lines(text, header_like)
    return FormatResult(text, text != source)


_HEADER_SENTINEL = "// larkin:header:"


def _protect_header_lines(source: str) -> tuple[str, dict[str, str]]:
    """Replace ``#let`` header lines with comments so the formatter keeps them."""
    try:
        from .header import _header_zone_end
    except Exception:  # pragma: no cover - defensive
        return source, {}
    lines = source.split("\n")
    end = _header_zone_end(source)
    originals: dict[str, str] = {}
    for index in range(end):
        stripped = lines[index].strip()
        if not (
            stripped.startswith("#let")
            or stripped.startswith("#![")
            or (
                stripped.startswith("#!")
                and not stripped.startswith("#![")
                and index == 0
            )
        ):
            continue
        sentinel = f"{_HEADER_SENTINEL}{index}"
        originals[sentinel] = lines[index]
        lines[index] = sentinel
    if not originals:
        return source, {}
    return "\n".join(lines), originals


def _restore_header_lines(text: str, originals: dict[str, str]) -> str:
    lines = text.split("\n")
    for index, line in enumerate(lines):
        stripped = line.strip()
        original = originals.get(stripped)
        if original is not None:
            lines[index] = original
    return "\n".join(lines)


def format_file(
    path: Path,
    options: FormatOptions,
    write: bool = False,
    bag: DiagnosticBag | None = None,
) -> FormatResult:
    """Format a file; ``write=True`` rewrites it, otherwise return the text.

    Lexical ``E0xxx`` diagnostics are appended to ``bag`` when one is given
    (e.g. by the CLI so ``larkin fmt`` reports unlexable files).
    """
    file_path = Path(path)
    source = file_path.read_text(encoding="utf-8")
    result = format_source(source, str(file_path), options, bag)
    if write and result.changed:
        file_path.write_text(result.text, encoding="utf-8")
    return result

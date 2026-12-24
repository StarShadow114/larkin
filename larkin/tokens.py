"""Token definitions for the Larkin lexer.

Token kinds are plain strings.  Literals and identifiers use upper-case
descriptive names (``INT``, ``IDENT``, ``EOF`` ...); keywords and punctuation
use their own spelling (``fn``, ``+``, ``..``).  ``NEWLINE`` is a real token:
Larkin's optional-semicolon rule is implemented in the parser by treating
newlines as statement terminators.

The lexer suppresses ``NEWLINE`` tokens inside ``(`` and ``[`` so that call
arguments and array literals may span lines.  Inside ``{`` newlines are kept
because blocks depend on them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .span import Span

__all__ = [
    "Token",
    "KEYWORDS",
    "TYPE_KEYWORDS",
    "is_keyword",
    "is_type_keyword",
    "describe_kind",
]

#: Reserved lower-case keywords (section 3.1 of the language specification).
KEYWORDS: frozenset[str] = frozenset(
    {
        "fn", "let", "mut", "if", "else", "while", "for", "in", "return",
        "break", "continue", "loop", "struct", "enum", "impl", "trait", "match",
        "import", "export", "as", "from", "true", "false", "nil", "lazy",
        "try", "except", "finally", "raise", "with", "class", "newtype",
        "type", "super", "believe",
        # v0.2.3: word operators and new control-flow/type-test keywords.
        "and", "or", "not", "do", "until", "guard", "defer", "is",
        # v0.2.4 pre-release: collaboration features (teams, together/share).
        "team", "together", "share",
        # v0.2.4: ownership / borrow checking.
        "move",
        # v0.2.5-Snapshot2: task-based asynchronous expressions.
        "async", "await",
        # v0.2.5-PreRelease1: compile-time constants, static storage,
        # C-style switch and trait bounds.
        "const", "static", "switch", "case", "default", "where",
        # v0.2.5-PreRelease2: assertion clause is reserved; `pre`/`post` are
        # *context* keywords (only recognised on a function signature) so the
        # standard library's `export fn post(...)` stays valid.
        "contract_assert",
    }
)

#: Type keywords (section 3.2).  Capitalised; strictly case sensitive.
TYPE_KEYWORDS: frozenset[str] = frozenset(
    {"Int", "Float", "Bool", "Char", "Str", "Void", "Any", "Long", "Error"}
)

# Multi-character punctuation, longest first so maximal munch works.
PUNCTUATION: tuple[str, ...] = (
    "...", "**", "==", "!=", "<=", ">=", "&&", "||",
    "->", "=>", "::", "..", "++", "--", "+=", "-=", "*=", "/=", "%=", "<<", ">>",
    "+", "-", "*", "/", "%", "!", "=", "&", "|", "^", "~", "<", ">", "$",
    "(", ")", "[", "]", "{", "}", ":", ";", ",", "@", "#", ".", "?",
)

#: Human readable names used by diagnostics ("expected ')' but found newline").
_KIND_NAMES: dict[str, str] = {
    "INT": "integer literal",
    "LONG": "long integer literal",
    "FLOAT": "float literal",
    "STR": "string literal",
    "CHAR": "character literal",
    "IDENT": "identifier",
    "NEWLINE": "end of line",
    "EOF": "end of file",
    "DOC_COMMENT": "documentation comment",
    "COMMENT": "comment",
}


@dataclass(slots=True)
class Token:
    """A lexical token.

    Attributes:
        kind: Token kind (keyword/operator spelling or an upper-case category).
        text: Exact source text of the token.
        value: Decoded literal value for ``INT``/``FLOAT``/``STR``/``CHAR``,
            ``None`` otherwise.
        span: Source location.
        leading_newlines: Number of ``NEWLINE`` tokens emitted since the
            previous non-newline token (used by the formatter).
    """

    kind: str
    text: str
    value: Any
    span: Span
    leading_newlines: int = 0

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Token({self.kind!r}, {self.text!r}, {self.span})"

    def is_kind(self, *kinds: str) -> bool:
        return self.kind in kinds


def is_keyword(kind: str) -> bool:
    return kind in KEYWORDS


def is_type_keyword(kind: str) -> bool:
    return kind in TYPE_KEYWORDS


def describe_kind(kind: str) -> str:
    """Return an English description of a token kind for diagnostics."""
    if kind in _KIND_NAMES:
        return _KIND_NAMES[kind]
    if kind in KEYWORDS or kind in TYPE_KEYWORDS:
        return f"keyword `{kind}`"
    if kind == "NEWLINE":
        return "end of line"
    return f"`{kind}`"

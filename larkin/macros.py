"""Inner attributes and declarative token macros for Larkin v0.2.

The preprocessor runs before the lexer:

* ``#![allow(...)]`` / ``#![deny(...)]`` / ``#![warn(...)]`` record diagnostic
  levels for the file;
* ``#![cfg("key")]`` and ``#![entry("name")]`` are recognised file attributes;
* ``#![macro name(params) { body }]`` declares a token macro.  Parameters are
  referenced as ``$name`` and invocations use ``name!(...)``.  Expansion is
  token based, file scoped and depth limited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .diag import DiagnosticBag
from .span import Span
from .tokens import Token

__all__ = ["InnerAttributes", "MacroDef", "preprocess", "expand_tokens"]

_ATTR_START = "#!["
_MACRO_RE = re.compile(r"macro\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(([^)]*)\)\s*\{", re.S)
_MAX_EXPANSION_DEPTH = 32


@dataclass
class MacroDef:
    name: str
    params: list[str]
    body: list[Token] = field(default_factory=list)


@dataclass
class InnerAttributes:
    allow: list[str] = field(default_factory=list)
    deny: list[str] = field(default_factory=list)
    warn: list[str] = field(default_factory=list)
    cfg: list[str] = field(default_factory=list)
    entry: str | None = None
    macros: dict[str, MacroDef] = field(default_factory=dict)


def _blank(text: str, start: int, end: int) -> str:
    """Replace ``text[start:end]`` with spaces, preserving newlines."""
    chunk = text[start:end]
    replaced = "".join("\n" if ch == "\n" else " " for ch in chunk)
    return text[:start] + replaced + text[end:]


def _match_bracket(source: str, start: int) -> int:
    """Index of the ``]`` matching ``[`` at ``start`` (or -1)."""
    depth = 0
    index = start
    in_string = False
    quote = ""
    while index < len(source):
        ch = source[index]
        if in_string:
            if ch == "\\":
                index += 2
                continue
            if ch == quote:
                in_string = False
            index += 1
            continue
        if ch in ("'", '"'):
            in_string = True
            quote = ch
            index += 1
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    return -1


def _split_codes(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def _parse_attribute(
    content: str, attrs: InnerAttributes, file: str, line: int, bag: DiagnosticBag
) -> None:
    text = content.strip()
    match = re.match(r"(\w+)\s*\((.*)\)\s*$", text, re.S)
    if match is None:
        if text.startswith("macro"):
            return  # handled separately
        bag.add("E0910", Span(file, line, 1, line, 1, 0, 0), name=text)
        return
    name, args = match.group(1), match.group(2).strip()
    if name in ("allow", "deny", "warn"):
        codes = _split_codes(args)
        getattr(attrs, name).extend(codes)
        return
    if name == "cfg":
        key = args.strip().strip('"')
        if not key:
            bag.add("E0910", Span(file, line, 1, line, 1, 0, 0), name=name)
        else:
            attrs.cfg.append(key)
        return
    if name == "entry":
        value = args.strip().strip('"')
        if value:
            attrs.entry = value
        return
    # Unknown inner attributes are rejected (no silent acceptance).
    bag.add("E0910", Span(file, line, 1, line, 1, 0, 0), name=name)


def preprocess(
    source: str, file: str, bag: DiagnosticBag | None = None
) -> tuple[str, InnerAttributes]:
    """Strip leading ``#![...]`` attributes/macros from ``source``.

    The returned source keeps line/column positions stable (removed characters
    become spaces) so ordinary diagnostics still point at the right place.
    """
    bag = bag if bag is not None else DiagnosticBag()
    attrs = InnerAttributes()
    text = source
    # A shebang may precede attributes.
    position = 0
    if text.startswith("#!") and not text.startswith("#!["):
        newline = text.find("\n")
        position = len(text) if newline < 0 else newline + 1
    while True:
        while position < len(text) and text[position] in " \t\r\n":
            position += 1
        if not text.startswith(_ATTR_START, position):
            break
        open_bracket = position + 2
        close_bracket = _match_bracket(text, open_bracket)
        line = text.count("\n", 0, position) + 1
        if close_bracket < 0:
            bag.add("E0910", Span(file, line, 1, line, 1, 0, 0), name="#![")
            break
        content = text[open_bracket + 1:close_bracket]
        macro = _MACRO_RE.match(content.strip())
        if macro is not None:
            macro_name = macro.group(1)
            params = [p.strip() for p in macro.group(2).split(",") if p.strip()]
            # Body: find the matching closing brace after the opening brace.
            body_start = open_bracket + 1 + content.index("{", macro.start())
            depth = 0
            index = body_start
            in_string = False
            quote = ""
            while index < len(text):
                ch = text[index]
                if in_string:
                    if ch == "\\":
                        index += 2
                        continue
                    if ch == quote:
                        in_string = False
                    index += 1
                    continue
                if ch in ("'", '"'):
                    in_string = True
                    quote = ch
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        break
                index += 1
            body_text = text[body_start + 1:index]
            from .lexer import tokenize

            body_tokens = tokenize(body_text, file, bag)
            body_tokens = [tok for tok in body_tokens if tok.kind != "EOF"]
            if macro_name in attrs.macros:
                bag.add("E0901", Span(file, line, 1, line, 1, 0, 0), name=macro_name)
            else:
                attrs.macros[macro_name] = MacroDef(macro_name, params, body_tokens)
        else:
            _parse_attribute(content, attrs, file, line, bag)
        text = _blank(text, position, close_bracket + 1)
        position = close_bracket + 1
    return text, attrs


def _matching_paren(tokens: list[Token], start: int) -> int:
    depth = 0
    for index in range(start, len(tokens)):
        kind = tokens[index].kind
        if kind == "(":
            depth += 1
        elif kind == ")":
            depth -= 1
            if depth == 0:
                return index
    return -1


def _split_arguments(tokens: list[Token]) -> list[list[Token]]:
    if not tokens:
        return []
    parts: list[list[Token]] = []
    current: list[Token] = []
    depth = 0
    for token in tokens:
        if token.kind in ("(", "[", "{"):
            depth += 1
        elif token.kind in (")", "]", "}"):
            depth -= 1
        if token.kind == "," and depth == 0:
            parts.append(current)
            current = []
            continue
        current.append(token)
    parts.append(current)
    return parts


def _substitute(body: list[Token], params: dict[str, list[Token]]) -> list[Token]:
    result: list[Token] = []
    index = 0
    while index < len(body):
        token = body[index]
        if (
            token.kind == "$"
            and index + 1 < len(body)
            and body[index + 1].kind == "IDENT"
        ):
            name = body[index + 1].text
            if name in params:
                result.extend(params[name])
                index += 2
                continue
        result.append(token)
        index += 1
    return result


def expand_tokens(
    tokens: list[Token],
    macros: dict[str, MacroDef],
    bag: DiagnosticBag,
    file: str,
    *,
    _depth: int = 0,
) -> list[Token]:
    """Expand ``name!(...)`` invocations in ``tokens`` (file scoped)."""
    if not macros or _depth > _MAX_EXPANSION_DEPTH:
        return tokens
    output: list[Token] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if (
            token.kind == "IDENT"
            and token.text in macros
            and index + 2 < len(tokens)
            and tokens[index + 1].kind == "!"
            and tokens[index + 2].kind == "("
        ):
            macro = macros[token.text]
            close = _matching_paren(tokens, index + 2)
            if close < 0:
                bag.add("E0901", token.span, name=token.text)
                output.append(token)
                index += 1
                continue
            args = _split_arguments(tokens[index + 3:close])
            if len(args) != len(macro.params):
                bag.add("E0901", token.span, name=token.text)
            mapping = {
                name: arg for name, arg in zip(macro.params, args)
            }
            body = _substitute(macro.body, mapping)
            expanded = expand_tokens(
                body, macros, bag, file, _depth=_depth + 1
            )
            output.extend(expanded)
            index = close + 1
            continue
        output.append(token)
        index += 1
    return output

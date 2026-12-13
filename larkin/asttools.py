"""Standard-library AST utilities (``std::ast``) built on the real front end."""

from __future__ import annotations

import json
from typing import Any

from .diag import DiagnosticBag
from .i18n import I18n
from .fmt import format_source
from .lexer import tokenize
from .parser import parse_source
from .project import FormatOptions

__all__ = [
    "diagnostics_json",
    "format_text",
    "symbols_json",
    "tokens_json",
    "validate_source",
]


def _parse(source: str) -> tuple[Any, DiagnosticBag]:
    bag = DiagnosticBag()
    module = parse_source(source, "<ast>", "ast", bag)
    return module, bag


def _token_value(token: Any) -> Any:
    value = getattr(token, "value", None)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return repr(value)


def tokens_json(source: str) -> str:
    """Return the token stream as JSON (lexical errors still produce tokens)."""
    bag = DiagnosticBag()
    tokens = tokenize(source, "<ast>", bag)
    payload = [
        {
            "kind": token.kind,
            "text": token.text,
            "value": _token_value(token),
            "line": token.span.start_line,
            "column": token.span.start_col,
        }
        for token in tokens
    ]
    return json.dumps({"tokens": payload, "ok": not bag.has_errors})


def diagnostics_json(source: str) -> str:
    """Return lexical/parser diagnostics as JSON."""
    _module, bag = _parse(source)
    i18n = I18n("en")
    errors = [
        {
            "code": diagnostic.code,
            "line": diagnostic.span.start_line,
            "column": diagnostic.span.start_col,
            "message": i18n.get(f"{diagnostic.code}.title", diagnostic.args),
        }
        for diagnostic in bag.diagnostics
    ]
    return json.dumps({"ok": not errors, "diagnostics": errors})


def validate_source(source: str) -> bool:
    """Return ``True`` when the source lexes and parses without errors."""
    _module, bag = _parse(source)
    return not bag.has_errors


def format_text(source: str) -> str:
    """Format Larkin source with the formatter; invalid input is unchanged."""
    result = format_source(source, "<ast>", FormatOptions())
    return result.text


def _decl_symbol(decl: Any) -> dict[str, Any] | None:
    kind = type(decl).__name__
    name = getattr(decl, "name", None)
    if not isinstance(name, str):
        return None
    if kind == "FnDecl":
        params = getattr(decl, "params", []) or []
        return {
            "kind": "function",
            "name": name,
            "params": len(params),
            "exported": bool(getattr(decl, "exported", False)),
        }
    if kind in ("StructDecl", "EnumDecl", "ClassDecl", "TraitDecl"):
        return {
            "kind": kind.removesuffix("Decl").lower(),
            "name": name,
            "exported": bool(getattr(decl, "exported", False)),
        }
    if kind in ("TypeAlias", "NewtypeDecl"):
        return {"kind": "type", "name": name}
    if kind == "ImportDecl":
        return {"kind": "import", "name": name}
    return None


def symbols_json(source: str) -> str:
    """Return the top-level declaration outline as JSON."""
    module, bag = _parse(source)
    symbols = [
        symbol
        for decl in getattr(module, "decls", []) or []
        for symbol in [_decl_symbol(decl)]
        if symbol is not None
    ]
    return json.dumps({"symbols": symbols, "ok": not bag.has_errors})

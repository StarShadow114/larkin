"""Stable, JSON-able view of the Larkin syntax tree.

Used by ``larkin dump-ast FILE`` (see ARCHITECTURE section 10).  The shape is::

    {"kind": "Module",
     "span": {"file": "src/main.lk", "start_line": 1, ...},
     "module_path": "main",
     "decls": [...],
     "doc": "..."}

* every node becomes an object with its concrete class name in ``kind``;
* the node's source ``span`` is always emitted (unless a node has no span);
* dataclass fields are emitted in declaration order, ``None`` fields are
  omitted, literal values (``IntLit.value`` …) are included as-is;
* dynamic parser annotations that are not dataclass fields but are part of the
  documented output (``directives`` on declarations, ``type_args`` on generic
  paths) are included when present.

The representation is deterministic: it only depends on the source file, so it
is safe to use in golden tests.
"""

from __future__ import annotations

import dataclasses
import json
import math
from typing import Any

from . import ast
from .span import Span

__all__ = ["ast_to_json", "dump_ast_json"]

#: Dynamic attributes written by the parser that are part of the dump.
_EXTRA_ATTRIBUTES: tuple[str, ...] = ("directives", "type_args")


def _span_to_json(span: Span) -> dict[str, Any]:
    return {
        "file": span.file,
        "start_line": span.start_line,
        "start_col": span.start_col,
        "end_line": span.end_line,
        "end_col": span.end_col,
        "start_offset": span.start_offset,
        "end_offset": span.end_offset,
    }


def _encode(value: Any) -> Any:
    if isinstance(value, ast.Node):
        return _node_to_json(value)
    if isinstance(value, Span):
        return _span_to_json(value)
    if isinstance(value, list):
        return [_encode(item) for item in value]
    if isinstance(value, tuple):
        return [_encode(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _encode(item) for key, item in value.items()}
    if isinstance(value, float):
        if not math.isfinite(value):
            return str(value)
        return value
    if value is None or isinstance(value, (str, int, bool)):
        return value
    # Defensive: keep the output JSON-able even for unexpected annotation
    # objects rather than crashing `dump-ast`.
    return repr(value)


def _node_to_json(node: ast.Node) -> dict[str, Any]:
    if not dataclasses.is_dataclass(node):
        data: dict[str, Any] = {"kind": type(node).__name__}
        span = getattr(node, "span", None)
        if isinstance(span, Span):
            data["span"] = _span_to_json(span)
        for name, value in vars(node).items():
            if name == "span" or value is None:
                continue
            data[name] = _encode(value)
        return data
    data = {"kind": type(node).__name__}
    span = getattr(node, "span", None)
    if isinstance(span, Span):
        data["span"] = _span_to_json(span)
    field_names: set[str] = set()
    for field in dataclasses.fields(node):
        field_names.add(field.name)
        if field.name == "span":
            continue
        value = getattr(node, field.name)
        if value is None:
            continue
        if field.name == "kind" and isinstance(node, ast.ImportDecl):
            # `ImportDecl.kind` is the import flavour (path/names), not the
            # node kind; keep `kind` as the class name.
            data["import_kind"] = _encode(value)
            continue
        data[field.name] = _encode(value)
    for extra in _EXTRA_ATTRIBUTES:
        if extra in field_names:
            continue
        value = getattr(node, extra, None)
        if value is None:
            continue
        if isinstance(value, list) and not value:
            continue
        data[extra] = _encode(value)
    return data


def ast_to_json(module: ast.Module) -> dict[str, Any]:
    """Return a stable dict representation of ``module`` (JSON-able)."""
    return _node_to_json(module)


def dump_ast_json(module: ast.Module) -> str:
    """Return the pretty-printed JSON representation of ``module``."""
    return json.dumps(
        ast_to_json(module),
        indent=2,
        ensure_ascii=False,
        allow_nan=False,
    )

"""Minimal, dependency-free YAML subset parser.

Larkin's :file:`project.yml` and the localisation tables in :file:`messages/`
are parsed with this module so that the compiler has **zero third-party
dependencies** (a hard engineering rule of the project).

Supported features
------------------
* block mappings and block sequences, nested by indentation
* plain, single-quoted and double-quoted scalars
* block scalars ``|``, ``|-``, ``|+``, ``>``, ``>-``, ``>+``
* comments (``#`` at line start or after whitespace, outside quotes)
* blank lines and document marker ``---``
* scalar type inference: ``int``/``float``/``bool``/``null``/``str``
  (quoted scalars always stay strings)
* single-line flow collections: ``[]``, ``[1, 2]``, ``{}``, ``{a: 1, b: x}``,
  including nesting and quoted scalars

Explicitly **not** supported: multi-line flow collections, anchors/aliases,
multiple documents, tags.  When they appear a :class:`YamlError` with a line,
column and YAML path is raised.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = ["YamlError", "parse_yaml", "dump_scalar", "dump_yaml"]

_INT_RE = re.compile(r"^[+-]?(0|[1-9][0-9_]*)$")
_FLOAT_RE = re.compile(
    r"^[+-]?((0|[1-9][0-9_]*)\.[0-9]+([eE][+-]?[0-9]+)?|[0-9]+[eE][+-]?[0-9]+)$"
)
_BOOL_VALUES = {"true": True, "false": False, "yes": True, "no": False,
                "on": True, "off": False}
_NULL_VALUES = {"null", "~", "Null", "NULL", ""}


class YamlError(Exception):
    """A YAML syntax error with source position and YAML path."""

    def __init__(self, message: str, line: int, col: int, path: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.col = col
        self.path = path or "<root>"

    def __str__(self) -> str:  # pragma: no cover - simple formatting
        return f"{self.message} (line {self.line}, column {self.col}, path {self.path})"


@dataclass(slots=True)
class _Line:
    number: int
    indent: int
    text: str  # comment-stripped, right-stripped
    raw: str


def _strip_comment(raw: str) -> str:
    """Remove a trailing ``#`` comment, respecting quotes."""
    in_single = in_double = False
    prev = " "
    for i, ch in enumerate(raw):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double and prev in " \t":
            return raw[:i]
        prev = ch
    return raw


def _parse_quoted(text: str, line_no: int, col: int, path: str) -> tuple[Any, str]:
    """Parse a quoted scalar at the start of ``text``; return (value, rest)."""
    quote = text[0]
    i = 1
    out: list[str] = []
    if quote == "'":
        while i < len(text):
            ch = text[i]
            if ch == "'":
                if i + 1 < len(text) and text[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), text[i + 1:]
            out.append(ch)
            i += 1
        raise YamlError("unterminated single-quoted string", line_no, col, path)
    escapes = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", '"': '"',
               "0": "\0", "b": "\b", "/": "/"}
    while i < len(text):
        ch = text[i]
        if ch == '"':
            return "".join(out), text[i + 1:]
        if ch == "\\":
            if i + 1 >= len(text):
                raise YamlError("dangling escape in double-quoted string",
                                line_no, col, path)
            nxt = text[i + 1]
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            if nxt in "uU":
                width = 4 if nxt == "u" else 8
                hexpart = text[i + 2:i + 2 + width]
                if len(hexpart) != width or not re.fullmatch(r"[0-9a-fA-F]+", hexpart):
                    raise YamlError("invalid unicode escape", line_no, col, path)
                out.append(chr(int(hexpart, 16)))
                i += 2 + width
                continue
            raise YamlError(f"unsupported escape `\\{nxt}`", line_no, col, path)
        out.append(ch)
        i += 1
    raise YamlError("unterminated double-quoted string", line_no, col, path)


def _parse_plain(text: str, line_no: int, col: int, path: str) -> Any:
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "'\"":
        value, rest = _parse_quoted(text, line_no, col, path)
        if rest.strip():
            raise YamlError("unexpected trailing characters after quoted scalar",
                            line_no, col, path)
        return value
    if text[:1] in ("'", '"'):
        value, rest = _parse_quoted(text, line_no, col, path)
        if rest.strip():
            raise YamlError("unexpected trailing characters after quoted scalar",
                            line_no, col, path)
        return value
    if text in _NULL_VALUES:
        return None
    lowered = text.lower()
    if lowered in _BOOL_VALUES:
        return _BOOL_VALUES[lowered]
    if _INT_RE.match(text):
        try:
            return int(text.replace("_", ""))
        except ValueError:  # pragma: no cover - regex guarantees this
            return text
    if _FLOAT_RE.match(text):
        return float(text.replace("_", ""))
    if text[:1] in ("{", "["):
        value, next_index = _parse_flow(text, 0, line_no, col, path)
        if text[next_index:].strip():
            raise YamlError(
                "unexpected trailing characters after flow collection",
                line_no, col, path,
            )
        return value
    if text[:1] == "&" or text[:1] == "*":
        raise YamlError("anchors and aliases are not supported", line_no, col, path)
    if text.startswith("!"):
        raise YamlError("tags are not supported", line_no, col, path)
    return text


def _skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos] in " \t":
        pos += 1
    return pos


def _parse_flow(
    text: str, pos: int, line_no: int, col: int, path: str
) -> tuple[Any, int]:
    """Parse a single-line YAML flow collection starting at ``text[pos]``.

    Returns ``(value, next_index)`` so callers can check for trailing garbage.
    """
    pos = _skip_ws(text, pos)
    if pos >= len(text):
        raise YamlError("expected a flow collection", line_no, col + pos, path)
    ch = text[pos]
    if ch == "[":
        items: list[Any] = []
        pos += 1
        while True:
            pos = _skip_ws(text, pos)
            if pos >= len(text):
                raise YamlError("unterminated flow sequence", line_no, col, path)
            if text[pos] == "]":
                return items, pos + 1
            value, pos = _parse_flow(text, pos, line_no, col, path)
            items.append(value)
            pos = _skip_ws(text, pos)
            if pos < len(text) and text[pos] == ",":
                pos += 1
                continue
            if pos < len(text) and text[pos] == "]":
                return items, pos + 1
            if pos >= len(text):
                raise YamlError("unterminated flow sequence", line_no, col, path)
            raise YamlError("expected `,` or `]` in flow sequence",
                            line_no, col + pos, path)
    if ch == "{":
        mapping: dict[str, Any] = {}
        pos += 1
        while True:
            pos = _skip_ws(text, pos)
            if pos >= len(text):
                raise YamlError("unterminated flow mapping", line_no, col, path)
            if text[pos] == "}":
                return mapping, pos + 1
            key, pos = _parse_flow_scalar(text, pos, line_no, col, path, flow_key=True)
            key_text = str(key)
            pos = _skip_ws(text, pos)
            if pos >= len(text) or text[pos] != ":":
                raise YamlError("expected `:` in flow mapping", line_no,
                                col + pos, path)
            pos += 1
            value, pos = _parse_flow(text, pos, line_no, col, path)
            if key_text in mapping:
                raise YamlError(f"duplicate key `{key_text}`", line_no,
                                col + pos, path)
            mapping[key_text] = value
            pos = _skip_ws(text, pos)
            if pos < len(text) and text[pos] == ",":
                pos += 1
                continue
            if pos < len(text) and text[pos] == "}":
                return mapping, pos + 1
            if pos >= len(text):
                raise YamlError("unterminated flow mapping", line_no, col, path)
            raise YamlError("expected `,` or `}` in flow mapping",
                            line_no, col + pos, path)
    return _parse_flow_scalar(text, pos, line_no, col, path)


def _parse_flow_scalar(
    text: str,
    pos: int,
    line_no: int,
    col: int,
    path: str,
    *,
    flow_key: bool = False,
) -> tuple[Any, int]:
    pos = _skip_ws(text, pos)
    if pos >= len(text):
        raise YamlError("expected a value in flow collection", line_no,
                        col + pos, path)
    ch = text[pos]
    if ch in "'\"":
        value, rest = _parse_quoted(text[pos:], line_no, col + pos, path)
        consumed = len(text) - pos - len(rest)
        return value, pos + consumed
    start = pos
    while pos < len(text):
        ch = text[pos]
        if ch in ",]}":
            break
        if ch == ":" and flow_key:
            break
        pos += 1
    raw = text[start:pos].strip()
    if raw[:1] in ("{", "["):
        return _parse_flow(text, start, line_no, col, path)
    if not raw:
        raise YamlError("expected a value in flow collection", line_no,
                        col + start, path)
    return _parse_plain(raw, line_no, col + start, path), pos


def _split_key(text: str, line_no: int, path: str) -> tuple[str, str] | None:
    """Split ``key: value`` returning (key, rest) or ``None`` if not a mapping line."""
    if not text:
        return None
    if text[0] in "'\"":
        try:
            key, rest = _parse_quoted(text, line_no, 1, path)
        except YamlError:
            return None
        if rest.startswith(":"):
            return str(key), rest[1:].strip()
        return None
    # Find a ':' followed by end-of-line or whitespace, outside quotes.
    in_single = in_double = False
    for i, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if i + 1 == len(text) or text[i + 1] in " \t":
                key = text[:i].strip()
                if not key:
                    return None
                return key, text[i + 1:].strip()
    return None


class _Parser:
    def __init__(self, source: str) -> None:
        self.raw_lines = source.splitlines()
        self.lines: list[_Line] = []
        for idx, raw in enumerate(self.raw_lines, start=1):
            stripped = _strip_comment(raw).rstrip()
            if not stripped.strip():
                continue
            if stripped.strip() in ("---", "..."):
                continue
            indent = len(stripped) - len(stripped.lstrip(" "))
            if "\t" in stripped[:indent]:
                raise YamlError("tabs are not allowed for indentation", idx, 1, "")
            self.lines.append(_Line(idx, indent, stripped[indent:], raw))
        self.pos = 0

    # -- helpers -------------------------------------------------------
    def _peek(self) -> _Line | None:
        return self.lines[self.pos] if self.pos < len(self.lines) else None

    def _path_join(self, path: str, key: str) -> str:
        return f"{path}.{key}" if path else key

    def parse(self) -> Any:
        if not self.lines:
            return {}
        value = self._parse_node(0, "")
        if self.pos < len(self.lines):
            line = self.lines[self.pos]
            raise YamlError("unexpected content after document root",
                            line.number, line.indent + 1, "")
        return value

    def _parse_node(self, indent: int, path: str) -> Any:
        line = self._peek()
        if line is None:
            return None
        if line.text.startswith("- ") or line.text == "-":
            return self._parse_sequence(indent, path)
        return self._parse_mapping(indent, path)

    def _parse_sequence(self, indent: int, path: str) -> list:
        items: list = []
        while True:
            line = self._peek()
            if line is None or line.indent < indent:
                break
            if line.indent > indent:
                raise YamlError("unexpected indentation in sequence",
                                line.number, line.indent + 1, path)
            if not (line.text.startswith("- ") or line.text == "-"):
                break
            rest = line.text[1:].lstrip() if line.text != "-" else ""
            item_path = f"{path}[{len(items)}]" if path else f"[{len(items)}]"
            self.pos += 1
            if not rest:
                nxt = self._peek()
                if nxt is not None and nxt.indent > indent:
                    items.append(self._parse_node(nxt.indent, item_path))
                else:
                    items.append(None)
                continue
            split = _split_key(rest, line.number, item_path)
            if split is not None:
                # inline mapping start on the dash line, e.g. "- name: x"
                key, value_text = split
                mapping: dict = {}
                child_indent = indent + 2
                if value_text:
                    mapping[key] = self._parse_plain_or_block(
                        value_text, line, child_indent, self._path_join(item_path, key))
                else:
                    nxt = self._peek()
                    if nxt is not None and nxt.indent > child_indent:
                        mapping[key] = self._parse_node(nxt.indent,
                                                        self._path_join(item_path, key))
                    elif nxt is not None and nxt.indent == child_indent and not (
                        nxt.text.startswith("- ") or nxt.text == "-"
                    ):
                        mapping[key] = self._parse_node(child_indent,
                                                        self._path_join(item_path, key))
                    else:
                        mapping[key] = None
                # Continue the mapping with following lines at child_indent.
                while True:
                    nxt = self._peek()
                    if nxt is None or nxt.indent < child_indent:
                        break
                    if nxt.indent > child_indent:
                        raise YamlError("unexpected indentation after sequence item",
                                        nxt.number, nxt.indent + 1, item_path)
                    if nxt.text.startswith("- ") or nxt.text == "-":
                        break
                    split2 = _split_key(nxt.text, nxt.number, item_path)
                    if split2 is None:
                        raise YamlError("expected `key: value` in sequence item mapping",
                                        nxt.number, nxt.indent + 1, item_path)
                    key2, value2 = split2
                    self.pos += 1
                    mapping[key2] = self._parse_plain_or_block(
                        value2, nxt, child_indent,
                        self._path_join(item_path, key2))
                items.append(mapping)
                continue
            items.append(_parse_plain(rest, line.number, line.indent + 3, item_path))
        return items

    def _parse_mapping(self, indent: int, path: str) -> dict:
        mapping: dict = {}
        while True:
            line = self._peek()
            if line is None or line.indent < indent:
                break
            if line.indent > indent:
                raise YamlError("unexpected indentation", line.number,
                                line.indent + 1, path)
            if line.text.startswith("- ") or line.text == "-":
                break
            split = _split_key(line.text, line.number, path)
            if split is None:
                raise YamlError("expected `key: value` mapping entry",
                                line.number, line.indent + 1, path)
            key, value_text = split
            if not key:
                raise YamlError("empty mapping key", line.number, line.indent + 1, path)
            self.pos += 1
            child_path = self._path_join(path, key)
            if key in mapping:
                raise YamlError(f"duplicate key `{key}`", line.number,
                                line.indent + 1, path)
            mapping[key] = self._parse_plain_or_block(value_text, line, indent, child_path)
        return mapping

    def _parse_plain_or_block(self, text: str, line: _Line, indent: int, path: str) -> Any:
        text = text.strip()
        if text in ("|", "|-", "|+", ">", ">-", ">+"):
            return self._parse_block_scalar(text, indent, path)
        if text in ("|2", ">"):
            return self._parse_block_scalar(text, indent, path)
        if text[:1] in ("{", "["):
            value, next_index = _parse_flow(
                text, 0, line.number, line.indent + 1, path
            )
            if text[next_index:].strip():
                raise YamlError(
                    "unexpected trailing characters after flow collection",
                    line.number, line.indent + 1, path,
                )
            return value
        if not text:
            nxt = self._peek()
            if nxt is not None and nxt.indent > indent:
                return self._parse_node(nxt.indent, path)
            if nxt is not None and nxt.indent == indent and (
                nxt.text.startswith("- ") or nxt.text == "-"
            ):
                return self._parse_sequence(indent, path)
            return None
        return _parse_plain(text, line.number, line.indent + 1, path)

    def _parse_block_scalar(self, header: str, parent_indent: int, path: str) -> str:
        style = header[0]
        chomp = ""
        if len(header) > 1 and header[1] in "-+":
            chomp = header[1]
        lines: list[str] = []
        block_indent: int | None = None
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if line.indent <= parent_indent:
                break
            if block_indent is None:
                block_indent = line.indent
            content = line.raw[block_indent:] if len(line.raw) >= block_indent else ""
            lines.append(content)
            self.pos += 1
        if style == "|":
            text = "\n".join(lines)
        else:
            # Folded style: single newlines become spaces, blank lines preserved.
            out = []
            previous_blank = True
            for content in lines:
                if content == "":
                    out.append("\n")
                    previous_blank = True
                else:
                    if not previous_blank:
                        out.append(" ")
                    out.append(content)
                    previous_blank = False
            text = "".join(out)
        if chomp == "-":
            return text.rstrip("\n")
        if chomp == "+":
            return text + "\n"
        return text.rstrip("\n") + ("\n" if text else "")


def parse_yaml(source: str) -> Any:
    """Parse a YAML document (subset) and return Python data.

    Raises:
        YamlError: on malformed input, with ``line``, ``col`` and ``path``.
    """
    return _Parser(source).parse()


def dump_scalar(value: Any) -> str:
    """Render a Python scalar as a YAML scalar (used for error messages/tests)."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if text and not any(ch in text for ch in ":#'\"\n\t") and text.strip() == text:
        return text
    escaped = (text.replace("\\", "\\\\").replace('"', '\\"')
               .replace("\n", "\\n").replace("\t", "\\t"))
    return f'"{escaped}"'


def dump_yaml(value: Any, indent: int = 2) -> str:
    """Serialise Python data as the YAML subset understood by :func:`parse_yaml`.

    Mappings and sequences use block style with ``indent`` spaces per level;
    scalars go through :func:`dump_scalar`.  Keys are stringified.  Empty
    collections use the ``{}`` / ``[]`` flow forms.  The result is always a
    single document ending in a newline (empty input yields ``"null\n"``).
    """
    lines: list[str] = []

    def emit(node: Any, level: int) -> None:
        pad = " " * level
        if isinstance(node, dict):
            if not node:
                lines.append(pad + "{}")
                return
            for key, item in node.items():
                name = dump_scalar(str(key))
                if isinstance(item, (dict, list)) and item:
                    lines.append(f"{pad}{name}:")
                    emit(item, level + indent)
                elif isinstance(item, dict):
                    lines.append(f"{pad}{name}: {{}}")
                elif isinstance(item, list):
                    lines.append(f"{pad}{name}: []")
                else:
                    lines.append(f"{pad}{name}: {dump_scalar(item)}")
            return
        if isinstance(node, list):
            if not node:
                lines.append(pad + "[]")
                return
            for item in node:
                if isinstance(item, (dict, list)) and item:
                    lines.append(pad + "-")
                    emit(item, level + indent)
                elif isinstance(item, dict):
                    lines.append(pad + "- {}")
                elif isinstance(item, list):
                    lines.append(pad + "- []")
                else:
                    lines.append(f"{pad}- {dump_scalar(item)}")
            return
        lines.append(pad + dump_scalar(node))

    emit(value, 0)
    return "\n".join(lines) + "\n"

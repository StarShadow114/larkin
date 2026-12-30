"""The Larkin configuration DSL: ``.config.lk`` / ``.lkc`` / ``.config.lks``.

0.2.5-Snapshot2 gives Larkin its own configuration language instead of only
borrowing YAML for ``project.yml``.  0.3.1-Snapshot1-Phase7 rebuilds it:
``.config.lk`` is now the project-root single source of truth, and
``project.yml`` is generated from it by ``tools/gen-config-spec.py``.  The
same small, declarative DSL is used by four spellings:

* ``.config.lk`` — the project-root config (Larkin source flavour, authoritative);
* ``<name>.lkc`` or ``<name>.lkconfig`` — a Larkin config file ("lkc(onfig)");
* ``.config.lks`` — the legacy project-root config script (Larkin-script flavour).

Grammar (whitespace and ``#`` / ``//`` / ``/* */`` comments are free-form)::

    file        := item*
    item        := "config" "{" item* "}"
                 | IDENT ( "=" | ":" ) value
                 | IDENT "{" item* "}"
                 | "task" IDENT ( ( "=" | ":" ) value | "{" item* "}" )
                 | "task" "{" task_item* "}"
    task_item   := IDENT ( ( "=" | ":" ) value | "{" item* "}" )
    value       := STRING | NUMBER | "true" | "false" | "nil"
                 | "[" [ value ( "," value )* ] "]"
                 | "{" [ IDENT ( "=" | ":" ) value ( "," ... )* ] "}"

Items are separated by newlines or ``;`` (both optional).  A ``task`` item
builds the ``task:`` mapping of ``project.yml``; every other block becomes a
mapping section (``compiler``, ``incremental``, ``packages``, ...).  The result
is a plain dictionary in exactly the shape ``project.yml`` uses, so the normal
``_ConfigValidator`` supplies defaults, validation and all E060x/W0601
diagnostics — the DSL is a *front-end*, not a second configuration model.

No third-party dependencies and no execution of Larkin code: the parser only
accepts literal values, so a config file can never run arbitrary commands.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .yamlparse import dump_yaml

__all__ = [
    "CONFIG_FILE_NAME",
    "CONFIG_SCRIPT_NAME",
    "LKC_SUFFIXES",
    "ConfigIssue",
    "ConfigSyntaxError",
    "config_file_candidates",
    "edit_lkc_packages",
    "find_config_file",
    "parse_config_packages",
    "is_lkc_path",
    "lkc_to_yaml",
    "parse_lkc",
    "section_help",
    "top_level_keys",
]

# `.config.lk` is a *suffix*, not a fixed filename: any file whose name ends
# in `.config.lk` (for example `larkin.config.lk` or `osdev.config.lk`) is an
# authoritative project root config. Kept as CONFIG_FILE_NAME for callers.
CONFIG_SUFFIX = ".config.lk"
CONFIG_FILE_NAME = CONFIG_SUFFIX
CONFIG_SCRIPT_NAME = ".config.lks"
LKC_SUFFIXES = (".lkc", ".lkconfig")
_CONFIG_YAML = "project.yml"

#: Key tables are generated from spec/config-schema.yml (single source).
#: Never hand-edit them here: run tools/gen-config-spec.py instead.
from .config_keys_gen import CONFIG_KEYS as _KEYS, SECTION_KEYS as _SECTION_KEYS


@dataclass(frozen=True)
class ConfigIssue:
    """One syntax problem in a config DSL file."""

    message: str
    line: int
    col: int
    path: str = "<root>"


class ConfigSyntaxError(Exception):
    """Raised with the first :class:`ConfigIssue` of a malformed file."""

    def __init__(self, issue: ConfigIssue) -> None:
        super().__init__(issue.message)
        self.issue = issue


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    line: int
    col: int


_NUMBER_RE = re.compile(r"^[+-]?(0[xX][0-9a-fA-F_]+|0[bB][01_]+|[0-9][0-9_]*(\.[0-9][0-9_]*)?([eE][+-]?[0-9]+)?)$")


def is_lkc_path(path: Path | str | None) -> bool:
    """True for ``*.config.lk`` / ``.lkc`` / ``.lkconfig`` / ``.config.lks``."""
    if path is None:
        return False
    text = str(path)
    lowered = text.lower()
    return (lowered.endswith(LKC_SUFFIXES)
            or lowered.endswith(CONFIG_SCRIPT_NAME)
            or lowered.endswith(CONFIG_FILE_NAME))


def config_file_candidates(root: Path) -> list[Path]:
    """Config files in ``root``, in the order the loader searches them.

    ``*.config.lk`` is a suffix, not a filename: every matching file in the
    directory is authoritative, taken in name order. ``project.yml`` is the
    generated compatibility view and is only used when no such file exists.
    """
    candidates: list[Path] = []
    try:
        authoritative = sorted(
            (child for child in root.iterdir()
             if child.is_file() and child.name.lower().endswith(CONFIG_SUFFIX)),
            key=lambda item: item.name,
        )
    except OSError:  # pragma: no cover - defensive
        authoritative = []
    candidates.extend(authoritative)
    yaml = root / _CONFIG_YAML
    if yaml.is_file():
        candidates.append(yaml)
    script = root / CONFIG_SCRIPT_NAME
    if script.is_file():
        candidates.append(script)
    try:
        extras = sorted(
            (child for child in root.iterdir()
             if child.is_file() and is_lkc_path(child)),
            key=lambda item: item.name,
        )
    except OSError:  # pragma: no cover - defensive
        extras = []
    for path in extras:
        if path not in candidates:
            candidates.append(path)
    return candidates


def find_config_file(root: Path) -> Path | None:
    """First config file that governs ``root``, or ``None``."""
    candidates = config_file_candidates(root)
    return candidates[0] if candidates else None


def top_level_keys() -> dict[str, str]:
    """Copy of the known top-level keys and their help text."""
    return dict(_KEYS)


def section_help(section: str) -> str:
    """Help text for a config key or ``section.key`` path."""
    if "." in section:
        parent, key = section.split(".", 1)
        if key in _SECTION_KEYS.get(parent, ()):
            return f"`{key}` in the `{parent}` section of the Larkin config."
    return _KEYS.get(section, "")


def _tokenize(source: str) -> list[_Token]:
    tokens: list[_Token] = []
    index, line, col = 0, 1, 1
    length = len(source)

    def advance(text: str) -> None:
        nonlocal index, line, col
        for char in text:
            if char == "\n":
                line += 1
                col = 1
            else:
                col += 1
        index += len(text)

    while index < length:
        char = source[index]
        if char in " \t\r\n":
            advance(char)
            continue
        if source.startswith("//", index) or char == "#":
            end = source.find("\n", index)
            advance(source[index:] if end < 0 else source[index:end])
            continue
        if source.startswith("/*", index):
            end = source.find("*/", index + 2)
            if end < 0:
                raise ConfigSyntaxError(ConfigIssue("unterminated block comment", line, col))
            advance(source[index:end + 2])
            continue
        start_line, start_col = line, col
        if char in '{}[]=:,;':
            advance(char)
            # ';' and ',' are separators, not tokens (arrays handle ',' below).
            if char == ";":
                continue
            tokens.append(_Token(char, char, start_line, start_col))
            continue
        if char in "\"'":
            quote = char
            cursor = index + 1
            value_chars: list[str] = []
            while cursor < length and source[cursor] != quote:
                if source[cursor] == "\\" and cursor + 1 < length:
                    escapes = {"n": "\n", "t": "\t", "r": "\r", "0": "\0"}
                    following = source[cursor + 1]
                    value_chars.append(escapes.get(following, following))
                    cursor += 2
                    continue
                if source[cursor] == "\n":
                    raise ConfigSyntaxError(
                        ConfigIssue("unterminated string literal", start_line, start_col)
                    )
                value_chars.append(source[cursor])
                cursor += 1
            if cursor >= length:
                raise ConfigSyntaxError(
                    ConfigIssue("unterminated string literal", start_line, start_col)
                )
            raw = source[index:cursor + 1]
            advance(raw)
            tokens.append(_Token("string", "".join(value_chars), start_line, start_col))
            continue
        match = re.match(r"[A-Za-z_][A-Za-z0-9_\.\-]*|[-+]?[0-9][A-Za-z0-9_\.]*", source[index:])
        if match is None:
            raise ConfigSyntaxError(
                ConfigIssue(f"unexpected character {char!r}", start_line, start_col)
            )
        word = match.group(0)
        advance(word)
        tokens.append(_Token("word", word, start_line, start_col))
    tokens.append(_Token("eof", "", line, col))
    return tokens


def _scalar(token: _Token) -> Any:
    word = token.value
    if word == "true":
        return True
    if word == "false":
        return False
    if word in ("nil", "null"):
        return None
    if _NUMBER_RE.match(word):
        cleaned = word.replace("_", "")
        try:
            if cleaned.lower().startswith(("0x", "+0x", "-0x")):
                return int(cleaned, 16)
            if cleaned.lower().startswith(("0b", "+0b", "-0b")):
                return int(cleaned, 2)
            if any(marker in cleaned for marker in (".", "e", "E")):
                return float(cleaned)
            return int(cleaned)
        except ValueError:  # pragma: no cover - defensive
            pass
    return word


class _Parser:
    def __init__(self, tokens: list[_Token]) -> None:
        self.tokens = tokens
        self.index = 0
        self.issues: list[ConfigIssue] = []

    @property
    def current(self) -> _Token:
        return self.tokens[self.index]

    def take(self) -> _Token:
        token = self.current
        self.index += 1
        return token

    def accept(self, value: str) -> bool:
        if self.current.value == value and self.current.kind != "eof":
            self.index += 1
            return True
        return False

    def error(self, message: str, token: _Token | None = None) -> ConfigSyntaxError:
        token = token or self.current
        return ConfigSyntaxError(ConfigIssue(message, token.line, token.col))

    def expect(self, value: str) -> _Token:
        token = self.current
        if not self.accept(value):
            raise self.error(f"expected `{value}`, found `{token.value or 'end of file'}`", token)
        return token

    def value(self) -> Any:
        token = self.current
        if token.kind == "string":
            self.take()
            return token.value
        if token.kind == "word":
            self.take()
            return _scalar(token)
        if self.accept("["):
            items: list[Any] = []
            while not self.accept("]"):
                if self.current.kind == "eof":
                    raise self.error("unterminated array literal")
                items.append(self.value())
                if not self.accept(","):
                    break
            self.expect("]")
            return items
        if self.accept("{"):
            mapping = self.mapping_body("}")
            return mapping
        raise self.error(f"expected a literal value, found `{token.value or 'end of file'}`", token)

    def mapping_body(self, closer: str) -> dict[str, Any]:
        result: dict[str, Any] = {}
        while not self.accept(closer):
            if self.current.kind == "eof":
                raise self.error(f"unterminated block (expected `{closer}`)")
            if self.current.value in (",", ";"):
                self.take()
                continue
            key = self.take()
            if key.kind != "word":
                raise self.error("expected a config key", key)
            if self.accept("{"):
                result[key.value] = self.mapping_body("}")
                self.accept(",")
                self.accept(";")
                continue
            if not (self.accept("=") or self.accept(":")):
                raise self.error(f"expected `=`, `:` or `{{` after `{key.value}`")
            result[key.value] = self.value()
            self.accept(",")
            self.accept(";")
        return result

    def task_body(self, name: str) -> dict[str, Any]:
        if self.current.value == "{":
            self.take()
            body = self.mapping_body("}")
        else:
            if not (self.accept("=") or self.accept(":")):
                raise self.error(f"expected `=` or `:` after task `{name}`")
            body = {"command": self.value()}
        if "command" not in body:
            raise self.error(f"task `{name}` needs a `command`")
        return body

    def item(self, result: dict[str, Any]) -> None:
        token = self.current
        if token.kind != "word":
            raise self.error("expected a config key or block name", token)
        self.take()
        name = token.value
        if name == "config" and self.current.value == "{":
            self.take()
            self.items(result, "}")
            return
        if name == "task":
            tasks = result.setdefault("task", {})
            if not isinstance(tasks, dict):
                raise self.error("`task` must be a mapping", token)
            if self.current.value == "{":
                self.take()
                while not self.accept("}"):
                    if self.current.kind == "eof":
                        raise self.error("unterminated task block")
                    if self.current.value in (",", ";"):
                        self.take()
                        continue
                    task_token = self.take()
                    if task_token.kind != "word":
                        raise self.error("expected a task name", task_token)
                    tasks[task_token.value] = self.task_body(task_token.value)
                return
            task_token = self.take()
            if task_token.kind != "word":
                raise self.error("expected a task name", task_token)
            tasks[task_token.value] = self.task_body(task_token.value)
            return
        if self.accept("{"):
            section = self.mapping_body("}")
            existing = result.get(name)
            if isinstance(existing, dict):
                existing.update(section)
            else:
                result[name] = section
            return
        if not (self.accept("=") or self.accept(":")):
            raise self.error(f"expected `=`, `:` or `{{` after `{name}`")
        result[name] = self.value()
        self.accept(";")
        self.accept(",")

    def items(self, result: dict[str, Any], closer: str | None = None) -> None:
        while self.current.kind != "eof":
            if self.current.value == (closer or ""):
                self.take()
                return
            if self.current.value in (";", ","):
                self.take()
                continue
            self.item(result)
        if closer is not None:
            raise self.error(f"unterminated block (expected `{closer}`)")


def parse_lkc(source: str, filename: str = "<config>") -> tuple[dict[str, Any], list[ConfigIssue]]:
    """Parse a config DSL file into a ``project.yml``-shaped dictionary.

    Returns ``(data, issues)``; on a syntax error ``data`` holds the prefix
    parsed so far and ``issues`` carries the first problem.  ``filename`` is
    used only in exception messages.
    """
    try:
        tokens = _tokenize(source)
    except ConfigSyntaxError as error:
        return {}, [error.issue]
    parser = _Parser(tokens)
    result: dict[str, Any] = {}
    try:
        parser.items(result)
    except ConfigSyntaxError as error:
        return result, [error.issue]
    return result, parser.issues


def lkc_to_yaml(data: dict[str, Any]) -> str:
    """Render a parsed config dictionary as ``project.yml``-compatible YAML."""
    return dump_yaml(data)


def config_keys_for_path(path: str, data: dict[str, Any] | None = None) -> Iterable[str]:
    """Completion keys for a dotted config path (used by the language server)."""
    if not path:
        return list(_KEYS)
    head = path.split(".")[0]
    if head == "task" and data is not None:
        tasks = data.get("task")
        if isinstance(tasks, dict):
            return [f"task.{name}" for name in tasks]
    return list(_SECTION_KEYS.get(head, ()))


# --- Phase 7: editing the authoritative `.config.lk` ----------------------

def parse_config_packages(path: Path | str) -> dict[str, Any]:
    """Read the ``packages`` mapping from a config file of either flavour."""
    from pathlib import Path as _Path
    from .yamlparse import parse_yaml as _parse_yaml
    p = _Path(path)
    text = p.read_text(encoding="utf-8")
    if is_lkc_path(p):
        data, issues = parse_lkc(text, str(p))
        if issues:
            raise ValueError(f"{p.name}: {issues[0].message} "
                             f"(line {issues[0].line}, column {issues[0].col})")
        raw = data.get("packages", {})
        if not isinstance(raw, dict):
            raise ValueError(f"{p.name}: `packages` must be a mapping")
        return raw
    data = _parse_yaml(text)
    raw = data.get("packages", {}) if isinstance(data, dict) else {}
    if not isinstance(raw, dict):
        raise ValueError(f"{p.name}: `packages` must be a mapping")
    return raw


def edit_lkc_packages(path: Path | str,
                      packages: dict[str, Any]) -> str:
    """Rewrite the ``packages`` block of a `.config.lk` file in place-safe form.

    Returns the new text; the caller writes it atomically. Packaging entries
    may be plain requirements (``"*"``) or nested mappings with ``version``
    and ``registry`` keys. Everything outside the block is preserved byte for
    byte, including comments and the `config { ... }` wrapper.
    """
    from pathlib import Path as _Path
    import json as _json
    p = _Path(path)
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines(keepends=True)
    start = None
    for i, line in enumerate(lines):
        if line.strip().startswith("packages") and (
                line.strip() == "packages {" or
                line.strip().startswith("packages {")):
            start = i
            break
    if not packages:
        block = ["packages {}\n"]
    else:
        block = ["packages {\n"]
        for name in sorted(packages):
            value = packages[name]
            if isinstance(value, dict):
                version = value.get("version", "")
                registry = value.get("registry")
                block.append(f"    {name} {{\n")
                block.append(f"        version = {_json.dumps(str(version), ensure_ascii=False)}\n")
                if registry is not None:
                    block.append(f"        registry = {_json.dumps(str(registry), ensure_ascii=False)}\n")
                block.append("    }\n")
            else:
                block.append(f"    {name} = {_json.dumps(str(value), ensure_ascii=False)}\n")
        block.append("}\n")
    if start is None:
        new_text = text.rstrip() + "\n" + "".join("    " + b for b in block)
        # A top-level `config { ... }` wrapper must contain the new block.
        if "config {" in text:
            closing = text.rstrip().rfind("}")
            if closing >= 0:
                new_text = (text[:closing].rstrip() + "\n"
                            + "".join("    " + b for b in block)
                            + "}\n")
    else:
        end = start + 1
        depth = 1
        while end < len(lines) and depth > 0:
            depth += lines[end].count("{") - lines[end].count("}")
            end += 1
        indent = lines[start][:len(lines[start]) - len(lines[start].lstrip())]
        block = [indent + b for b in block] if indent else block
        new_text = "".join(lines[:start]) + "".join(block) + "".join(lines[end:])
    data, issues = parse_lkc(new_text, str(p))
    if issues:
        raise ValueError(f"edited config is invalid: {issues[0].message}")
    got = data.get("packages", {})
    want = {k: (dict(v) if isinstance(v, dict) else v)
            for k, v in packages.items()}
    if got != want:
        raise ValueError("edited config does not round-trip `packages`")
    return new_text

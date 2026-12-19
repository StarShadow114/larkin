"""The Larkin configuration DSL: ``.lkc`` / ``.lkconfig`` / ``.config.lks``.

0.2.5-Snapshot2 gives Larkin its own configuration language instead of only
borrowing YAML for ``project.yml``.  The same small, declarative DSL is used by
three spellings:

* ``<name>.lkc`` or ``<name>.lkconfig`` — a Larkin config file ("lkc(onfig)");
* ``.config.lks`` — the project-root config script (Larkin-script flavour).

Grammar (whitespace and ``#`` / ``//`` / ``/* */`` comments are free-form)::

    file        := item*
    item        := "config" "{" item* "}"
                 | IDENT ( "=" | ":" ) value
                 | IDENT "{" item* "}"
                 | "task" IDENT ( ( "=" | ":" ) value | "{" item* "}" )
                 | "task" "{" item* "}"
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
    "CONFIG_SCRIPT_NAME",
    "LKC_SUFFIXES",
    "ConfigIssue",
    "ConfigSyntaxError",
    "config_file_candidates",
    "find_config_file",
    "is_lkc_path",
    "lkc_to_yaml",
    "parse_lkc",
    "section_help",
    "top_level_keys",
]

CONFIG_SCRIPT_NAME = ".config.lks"
LKC_SUFFIXES = (".lkc", ".lkconfig")
_CONFIG_YAML = "project.yml"

#: Top-level keys accepted by the project schema, with short help for hover and
#: completion.  Mirrors ``larkin/project.py`` and ``docs/*/project-config.md``.
_KEYS: dict[str, str] = {
    "name": "Project name (defaults to the directory name).",
    "version": "Free-form version string recorded in generated artefacts.",
    "authors": "Sequence of author names (metadata only).",
    "description": "Free-form project description.",
    "lang": "Diagnostic language: `en` or `zh`.",
    "entry": "Root module, usually `src/main.lk` (may be a `.lks` script).",
    "output": "Output path, relative to the project root.",
    "dependencies": "External source dependencies (`path` or `git` + `tag`).",
    "packages": "Third-party `lmm` packages (`name: version`).",
    "lmm": "Package-manager settings (registry, venv, timeout).",
    "compiler": "Code generation options (optimization, debug_info, target...).",
    "incremental": "Cache behaviour (enabled, cache_dir, lock_timeout_ms).",
    "nestle": "Obfuscator settings (output, encrypt, strip_debug, ...).",
    "format": "Formatter settings (indent, max_width, trailing_comma).",
    "test": "Test discovery (dir, pattern).",
    "task": "Named shell tasks run with `larkin task <name>`.",
    "extra_source_roots": "Extra directories scanned for modules.",
}

_SECTION_KEYS: dict[str, tuple[str, ...]] = {
    "compiler": ("optimization", "debug_info", "warnings_as_errors", "target"),
    "incremental": ("enabled", "cache_dir", "lock_timeout_ms"),
    "format": ("indent", "max_width", "trailing_comma"),
    "test": ("dir", "pattern"),
    "nestle": ("output", "encrypt", "strip_debug", "mangle", "junk", "junk_count"),
    "lmm": ("registry", "venv", "timeout"),
    "task": ("command", "description"),
    "dependencies": ("path", "git", "tag"),
}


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
    """True for ``.lkc`` / ``.lkconfig`` / ``.config.lks`` files."""
    if path is None:
        return False
    text = str(path)
    lowered = text.lower()
    return lowered.endswith(LKC_SUFFIXES) or lowered.endswith(CONFIG_SCRIPT_NAME)


def config_file_candidates(root: Path) -> list[Path]:
    """Config files in ``root``, in the order the loader searches them."""
    candidates: list[Path] = []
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
            if not (self.accept("=") or self.accept(":")):
                raise self.error(f"expected `=` or `:` after `{key.value}`")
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
                nested = self.mapping_body("}")
                for task_name, command in nested.items():
                    tasks[task_name] = ({"command": command}
                                        if not isinstance(command, dict) else command)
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

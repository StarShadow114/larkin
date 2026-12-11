"""Localisation for Larkin diagnostics.

Message tables live in ``messages/en.yml`` and ``messages/zh.yml`` at the
repository root.  Every diagnostic code (``E0001`` … ``R0xxx``) and every
label/note key must exist in both files; the CI job ``ci/check-messages.py``
enforces coverage.

Language selection priority (highest first), as required by the specification:

1. ``--lang`` command line flag
2. ``lang:`` in ``project.yml``
3. ``LARKIN_LANG`` environment variable
4. system locale (``LC_ALL`` / ``LC_MESSAGES`` / ``LANG``)
5. fallback: ``en``
"""

from __future__ import annotations

import locale
import os
import re
import sys
from pathlib import Path
from typing import Any

from .yamlparse import YamlError, parse_yaml

__all__ = [
    "SUPPORTED_LANGS",
    "LANGUAGE_NAMES",
    "I18n",
    "resolve_language",
    "messages_dir",
    "format_message",
]

SUPPORTED_LANGS: tuple[str, ...] = ("en", "zh")
LANGUAGE_NAMES: dict[str, str] = {"en": "English", "zh": "中文"}


def _installed_message_candidates() -> list[Path]:
    """Message directories for pip-installed / vendored distributions."""
    package = Path(__file__).resolve().parent
    candidates = [
        package / "messages",  # messages shipped inside the package
        package.parent / "messages",  # repository checkout layout
        package.parent / "share" / "larkin" / "messages",
        package.parent.parent / "share" / "larkin" / "messages",
        Path(sys.prefix) / "share" / "larkin" / "messages",
        Path("/usr/local/share/larkin/messages"),
        Path("/usr/share/larkin/messages"),
    ]
    for entry in sys.path:
        try:
            base = Path(entry or ".").resolve()
        except OSError:  # pragma: no cover - unusual sys.path entries
            continue
        candidates.append(base / "share" / "larkin" / "messages")
        candidates.append(base.parent / "share" / "larkin" / "messages")
    return candidates


def messages_dir() -> Path:
    """Directory containing ``en.yml`` and ``zh.yml``.

    Search order: ``LARKIN_MESSAGES_DIR``; next to the package (checkout);
    inside the package; and the usual ``share/larkin/messages`` locations of a
    pip installation.  The repository layout is returned as a fallback so error
    messages stay meaningful even when no table is found.
    """
    override = os.environ.get("LARKIN_MESSAGES_DIR")
    if override:
        return Path(override).expanduser()
    for candidate in _installed_message_candidates():
        if (candidate / "en.yml").is_file():
            return candidate
    return Path(__file__).resolve().parent.parent / "messages"


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:  # pragma: no cover - defensive
        return "{" + key + "}"


_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def format_message(template: str, args: dict[str, Any] | None = None) -> str:
    """Substitute known ``{placeholders}`` and leave everything else intact.

    Diagnostic bodies embed code examples that legitimately contain braces
    (``if x { ... }``), so Python's ``format`` machinery is deliberately not
    used: only placeholders that name an argument are replaced, and unknown
    names or stray braces are preserved verbatim.
    """
    if not template:
        return ""
    if not args:
        return template

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in args:
            return str(args[name])
        return match.group(0)

    return _PLACEHOLDER_RE.sub(replace, template)


def _normalise_lang(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip().lower().replace("_", "-")
    if value.startswith("zh"):
        return "zh"
    if value.startswith("en"):
        return "en"
    return None


def resolve_language(
    cli_lang: str | None = None,
    project_lang: str | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """Resolve the diagnostic language using the documented priority order."""
    env_map = env if env is not None else os.environ
    if cli_lang:
        normalised = _normalise_lang(cli_lang)
        if normalised:
            return normalised
        raise ValueError(
            f"unsupported language `{cli_lang}`; supported: {', '.join(SUPPORTED_LANGS)}"
        )
    if project_lang:
        normalised = _normalise_lang(project_lang)
        if normalised:
            return normalised
    if env_map.get("LARKIN_LANG"):
        normalised = _normalise_lang(env_map.get("LARKIN_LANG"))
        if normalised:
            return normalised
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        locale_value = env_map.get(key)
        if locale_value:
            normalised = _normalise_lang(locale_value)
            if normalised:
                return normalised
    try:  # last resort: the process locale
        locale_value = locale.setlocale(locale.LC_MESSAGES)
    except (locale.Error, AttributeError):  # pragma: no cover - platform specific
        locale_value = ""
    return _normalise_lang(locale_value) or "en"


class I18n:
    """Loaded message tables with English fallback.

    Args:
        lang: Requested language (``en`` or ``zh``).
        directory: Message directory; defaults to :func:`messages_dir`.
        warn_stream: Where the one-line missing-translation notice is printed.
    """

    def __init__(
        self,
        lang: str,
        directory: Path | None = None,
        warn_stream: Any = None,
    ) -> None:
        self.lang = lang if lang in SUPPORTED_LANGS else "en"
        self.directory = directory or messages_dir()
        self._warn_stream = warn_stream if warn_stream is not None else sys.stderr
        self._tables: dict[str, dict[str, Any]] = {}
        self._missing_reported: set[str] = set()
        self._load()

    @classmethod
    def from_tables(
        cls,
        lang: str,
        tables: dict[str, dict[str, Any]],
        warn_stream: Any = None,
    ) -> "I18n":
        """Build an :class:`I18n` from in-memory tables.

        Used by self-contained executables produced by ``larkin build`` with
        ``target: native``, which embed the message tables in the archive
        instead of shipping a ``messages/`` directory.
        """
        instance = cls.__new__(cls)
        instance.lang = lang if lang in SUPPORTED_LANGS else "en"
        instance.directory = Path(".")
        instance._warn_stream = warn_stream if warn_stream is not None else sys.stderr
        instance._tables = {
            key: value for key, value in tables.items() if isinstance(value, dict)
        }
        instance._missing_reported = set()
        if instance.lang not in instance._tables and "en" in instance._tables:
            instance._tables.setdefault("en", {})
        return instance

    # -- loading -------------------------------------------------------
    def _load(self) -> None:
        for language in dict.fromkeys((self.lang, "en")):
            path = self.directory / f"{language}.yml"
            if not path.exists():
                self._tables[language] = {}
                continue
            try:
                data = parse_yaml(path.read_text(encoding="utf-8"))
            except (YamlError, OSError) as exc:  # pragma: no cover - corrupted install
                print(f"[larkin] failed to load messages/{language}.yml: {exc}",
                      file=self._warn_stream)
                data = {}
            self._tables[language] = data if isinstance(data, dict) else {}

    # -- lookup --------------------------------------------------------
    def _raw(self, key: str, language: str) -> Any:
        table = self._tables.get(language, {})
        if key in table:
            return table[key]
        # Nested lookup for keys such as "labels.defined_here".
        node: Any = table
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return None
            node = node[part]
        return node

    def has(self, key: str, language: str | None = None) -> bool:
        return self._raw(key, language or self.lang) is not None

    def get(self, key: str, args: dict[str, Any] | None = None) -> str:
        """Return a formatted message, falling back to English when missing."""
        value = self._raw(key, self.lang)
        if value is None and self.lang != "en":
            self._report_missing(key)
            value = self._raw(key, "en")
        if value is None:
            if key not in ("labels",):
                self._report_missing(key)
            return ""
        if isinstance(value, dict):  # e.g. accidentally asked for a section
            return ""
        return format_message(str(value), args)

    def _report_missing(self, key: str) -> None:
        marker = f"{self.lang}:{key}"
        if marker in self._missing_reported:
            return
        self._missing_reported.add(marker)
        print(
            f"[larkin] missing translation `{key}` for language `{self.lang}`; "
            f"falling back to English",
            file=self._warn_stream,
        )

    def code_info(self, code: str) -> dict[str, str]:
        """Return ``{title, explain, help}`` for a diagnostic code."""
        info: dict[str, str] = {}
        for field in ("title", "explain", "help"):
            info[field] = self.get(f"{code}.{field}")
        return info

    def label(self, key: str, args: dict[str, Any] | None = None) -> str:
        """Look up a secondary-label / note message by key.

        ``key`` may be a bare name (``defined_here``) or fully qualified
        (``labels.defined_here``); both ``labels.*`` and ``notes.*`` sections
        are consulted.  Unknown keys degrade to the readable key text instead
        of leaking YAML paths into user-facing output.
        """
        if key.startswith("labels.") or key.startswith("notes."):
            text = self.get(key, args)
            if text:
                return text
            short = key.split(".", 1)[1]
        else:
            short = key
        for section in ("labels", "notes"):
            text = self.get(f"{section}.{short}", args)
            if text:
                return text
        return short.replace("_", " ")

    def all_codes(self, language: str | None = None) -> set[str]:
        """All diagnostic-code keys present in a message table."""
        table = self._tables.get(language or self.lang, {})
        return {
            key
            for key in table
            if isinstance(key, str)
            and len(key) >= 5
            and key[0] in "EWR"
            and key[1:].isdigit()
        }

    def coverage(self) -> dict[str, set[str]]:
        """Return raw code sets per loaded language (CI coverage helper)."""
        return {lang: self.all_codes(lang) for lang in self._tables}

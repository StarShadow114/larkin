#!/usr/bin/env python3
"""Validate the Larkin diagnostic message tables.

Checks that ``messages/en.yml`` and ``messages/zh.yml``:

* parse with Larkin's own dependency-free YAML subset parser,
* contain **every** diagnostic code from the catalog in
  ``docs/ARCHITECTURE.md`` section 9,
* agree on the code set (no code present in one language only),
* provide non-empty string ``title``, ``explain`` and ``help`` for each code,
* use the same ``{placeholder}`` names in the English and Chinese titles,
* provide every required ``labels.*`` key,
* provide ``footer.errors`` and ``footer.warnings``,
* contain no tab characters (tabs break the YAML subset parser).

Run from anywhere::

    python3 ci/check-messages.py
    python3 ci/check-messages.py path/to/messages

Exit status: 0 when everything is valid, 1 when the report contains errors,
2 when the message directory itself is unusable.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# The catalog — keep in sync with docs/ARCHITECTURE.md section 9.
# ---------------------------------------------------------------------------

CODE_RANGES: dict[str, list[tuple[int, int]]] = {
    "E": [
        (1, 9),        # lexical
        (1001, 1016),  # syntax
        (201, 201),    # entry point (phase 2)
        (2001, 2017),  # name resolution
        (2019, 2020),  # guard / defer (v0.2.3)
        (2021, 2024),  # static class calls / team / together (v0.2.4 pre-release)
        (3001, 3032),  # type checking (v0.2.3 E3028-E3029; PR1 E3030-E3032)
        (4001, 4006),  # borrow checker / ownership (v0.2.4)
        (501, 504),    # module/import resolution (phase 2)
        (701, 702),    # header definitions (phase 2)
        (710, 711),    # type subcategories (phase 2)
        (801, 802),    # lazy initialization (phase 2)
        (901, 901),    # v0.2 macro expansion
        (910, 910),    # v0.2 inner attributes
        (5001, 5007),  # modules
        (601, 605),    # project.yml
        (610, 611),    # incremental cache / build
        (1201, 1206),  # lmm package manager (v0.2.4)
    ],
    "W": [
        (1, 8),        # warnings
        (601, 603),    # project.yml warnings
        (610, 612),    # cache warnings
        (701, 702),    # header definition warnings (phase 2)
    ],
    "R": [
        (1, 17),       # runtime (v0.2 adds R0009-R0015; v0.2.2 adds R0016-R0017)
    ],
}


def _range_codes(prefix: str, first: int, last: int) -> list[str]:
    """Expand a numeric range into zero-padded four-digit codes."""
    return [f"{prefix}{number:04d}" for number in range(first, last + 1)]


REQUIRED_CODES: list[str] = []
for _prefix, _ranges in CODE_RANGES.items():
    for _first, _last in _ranges:
        REQUIRED_CODES.extend(_range_codes(_prefix, _first, _last))
REQUIRED_CODES = sorted(set(REQUIRED_CODES))

REQUIRED_FIELDS = ("title", "explain", "help")
REQUIRED_LABELS = (
    "defined_here",
    "declared_here",
    "previous_definition",
    "first_used_here",
    "expected_because",
    "imported_here",
    "method_declared_here",
    "trait_declared_here",
    "parameter_declared_here",
    "type_declared_here",
    "variant_declared_here",
    "unreachable_here",
    "condition_here",
)
REQUIRED_FOOTER = ("errors", "warnings")
CODE_KEY_RE = re.compile(r"^[EWR][0-9]{4}$")
PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")

# Minimum explanation length (characters) to catch stub messages.
MIN_EXPLAIN = {"en": 80, "zh": 30}

LANGS = ("en", "zh")


class Report:
    """Collects errors and warnings and prints a readable report."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def load_table(path: Path, report: Report):
    """Parse one YAML table; return a dict or ``None`` on failure."""
    if not path.exists():
        report.error(f"{path}: file is missing")
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        report.error(f"{path}: cannot read as UTF-8: {exc}")
        return None
    if "\t" in raw:
        line = raw.count("\n", 0, raw.index("\t")) + 1
        report.error(f"{path}: tab character on line {line}; the YAML subset "
                     f"parser rejects tabs")
    try:
        data = parse_yaml(raw)
    except YamlError as exc:
        report.error(f"{path}: YAML parse error: {exc}")
        return None
    if not isinstance(data, dict):
        report.error(f"{path}: top level must be a mapping, got "
                     f"{type(data).__name__}")
        return None
    return data


def check_codes(path: Path, table: dict, lang: str, report: Report) -> set[str]:
    """Per-language structural checks; return the set of codes present."""
    found: set[str] = set()
    for key in table:
        if not isinstance(key, str):
            report.error(f"{path}: non-string top-level key {key!r}")
            continue
        if CODE_KEY_RE.match(key):
            found.add(key)
        elif key not in ("labels", "footer"):
            report.error(
                f"{path}: unknown top-level key `{key}`; expected a diagnostic "
                f"code like E0001 or one of `labels`, `footer`"
            )
    for code in sorted(found):
        entry = table[code]
        if not isinstance(entry, dict):
            report.error(f"{path}: `{code}` must be a mapping with "
                         f"{', '.join(REQUIRED_FIELDS)}")
            continue
        for field in REQUIRED_FIELDS:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                report.error(f"{path}: `{code}.{field}` is missing or empty")
        explain = entry.get("explain")
        if isinstance(explain, str):
            minimum = MIN_EXPLAIN[lang]
            if len(explain.strip()) < minimum:
                report.error(
                    f"{path}: `{code}.explain` is too short "
                    f"({len(explain.strip())} chars, need >= {minimum})"
                )
        title = entry.get("title")
        if isinstance(title, str) and title.count("\n"):
            report.error(f"{path}: `{code}.title` must be a single line")
    return found


def check_labels_footer(path: Path, table: dict, lang: str,
                        report: Report) -> frozenset[str]:
    labels = table.get("labels")
    if not isinstance(labels, dict):
        report.error(f"{path}: missing `labels:` mapping")
        return frozenset()
    for key in REQUIRED_LABELS:
        value = labels.get(key)
        if not isinstance(value, str) or not value.strip():
            report.error(f"{path}: `labels.{key}` is missing or empty")
    for key in labels:
        if not isinstance(key, str):
            report.error(f"{path}: non-string label key {key!r}")
        elif not isinstance(labels[key], str):
            report.error(f"{path}: `labels.{key}` must be a string")
    footer = table.get("footer")
    if not isinstance(footer, dict):
        report.error(f"{path}: missing `footer:` mapping")
    else:
        for key in REQUIRED_FOOTER:
            value = footer.get(key)
            if not isinstance(value, str) or not value.strip():
                report.error(f"{path}: `footer.{key}` is missing or empty")
            elif "{n}" not in value:
                report.error(f"{path}: `footer.{key}` must contain the `{{n}}` "
                             f"placeholder")
    return frozenset(labels)


def check_placeholders(tables: dict[str, dict], report: Report) -> None:
    """English and Chinese titles must use the same placeholder names."""
    for code in REQUIRED_CODES:
        titles: dict[str, set[str]] = {}
        for lang in LANGS:
            entry = tables[lang].get(code)
            if not isinstance(entry, dict):
                continue
            title = entry.get("title")
            if not isinstance(title, str):
                continue
            titles[lang] = set(PLACEHOLDER_RE.findall(title))
        if len(titles) == len(LANGS) and titles["en"] != titles["zh"]:
            report.error(
                f"`{code}.title` placeholders differ between languages: "
                f"en={sorted(titles['en'])} zh={sorted(titles['zh'])}"
            )


def main(argv: list[str]) -> int:
    global parse_yaml, YamlError
    repo_root = Path(__file__).resolve().parent.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    try:
        from larkin.yamlparse import YamlError as _YamlError
        from larkin.yamlparse import parse_yaml as _parse_yaml
    except ImportError as exc:  # pragma: no cover - broken checkout
        print(f"check-messages: cannot import larkin.yamlparse: {exc}",
              file=sys.stderr)
        return 2
    parse_yaml, YamlError = _parse_yaml, _YamlError

    if len(argv) > 1:
        messages_dir = Path(argv[1])
    else:
        messages_dir = repo_root / "messages"
    if not messages_dir.is_dir():
        print(f"check-messages: not a directory: {messages_dir}", file=sys.stderr)
        return 2

    report = Report()
    tables: dict[str, dict] = {}
    for lang in LANGS:
        path = messages_dir / f"{lang}.yml"
        table = load_table(path, report)
        if table is None:
            continue
        tables[lang] = table
        check_codes(path, table, lang, report)
        check_labels_footer(path, table, lang, report)

    if len(tables) == len(LANGS):
        sets = {lang: set() for lang in LANGS}
        for lang, table in tables.items():
            sets[lang] = {
                key for key in table
                if isinstance(key, str) and CODE_KEY_RE.match(key)
            }
        required = set(REQUIRED_CODES)
        for lang in LANGS:
            missing = required - sets[lang]
            if missing:
                report.error(
                    f"messages/{lang}.yml: missing {len(missing)} required "
                    f"code(s): {', '.join(sorted(missing))}"
                )
            extra = sets[lang] - required
            if extra:
                report.error(
                    f"messages/{lang}.yml: code(s) outside the catalog: "
                    f"{', '.join(sorted(extra))}"
                )
        asymmetric = sets["en"] ^ sets["zh"]
        if asymmetric:
            report.error(
                f"code sets differ between languages: "
                f"{', '.join(sorted(asymmetric))}"
            )
        # Labels must exist in both languages and stay symmetric.
        label_sets = {
            lang: frozenset(
                key for key in (tables[lang].get("labels") or {})
                if isinstance(key, str)
            )
            for lang in LANGS
        }
        if label_sets["en"] != label_sets["zh"]:
            report.error(
                "label sets differ between languages: "
                f"{', '.join(sorted(label_sets['en'] ^ label_sets['zh']))}"
            )
        check_placeholders(tables, report)

    # -- report -------------------------------------------------------
    en_codes = {k for k in tables.get("en", {}) if CODE_KEY_RE.match(k)}
    zh_codes = {k for k in tables.get("zh", {}) if CODE_KEY_RE.match(k)}
    print("Larkin message-table check")
    print(f"  catalog codes required : {len(REQUIRED_CODES)}")
    print(f"  messages/en.yml        : {len(en_codes)} codes")
    print(f"  messages/zh.yml        : {len(zh_codes)} codes")
    for lang in LANGS:
        labels = (tables.get(lang, {}).get("labels") or {})
        print(f"  labels/{lang}           : {len(labels)} keys")
    print()

    if report.errors:
        print(f"FAIL: {len(report.errors)} problem(s) found")
        for message in report.errors:
            print(f"  error: {message}")
        if report.warnings:
            for message in report.warnings:
                print(f"  warning: {message}")
        return 1
    print("OK: all codes, fields, labels and footers are present and symmetric.")
    for message in report.warnings:
        print(f"  warning: {message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

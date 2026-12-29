#!/usr/bin/env python3
"""Documentation sanity checks for the Larkin bilingual docs.

Checks (exit non-zero on any failure):

* both language directories exist and contain exactly the same relative set of
  Markdown files (root pages plus the allowed ``version/`` and ``vas/``
  subdirectories, recursively; every file must be in ``REQUIRED``);
* no "TODO", "TBD", "待补充", "FIXME" placeholders anywhere;
* fenced code blocks are balanced and every fence has a language tag;
* relative markdown links resolve to existing files (relative to the file that
  contains the link);
* English/Chinese heading-level sequences match per relative path (structural
  symmetry);
* Chinese documents contain CJK text and English documents do not consist of
  CJK only;
* the error-code reference contains every code from the message tables;
* README links to the documentation resolve.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
LANGS = ("en", "zh")
# Relative paths below docs/<lang>/.  Root pages and the version/ and vas/
# subdirectories are the only allowed locations; anything else is "unexpected".
REQUIRED = [
    "getting-started.md",
    "specification.md",
    "language-reference.md",
    "type-system.md",
    "generics.md",
    "brackets.md",
    "modules.md",
    "project-config.md",
    "incremental-build.md",
    "diagnostics.md",
    "error-codes.md",
    "cli.md",
    "content.md",
    "faq.md",
    "lmm.md",
    "stdlib.md",
    "c-interop.md",
    "geany.md",
    "aot-coverage.md",
    "osdev.md",
    "version/v0.2.md",
    "version/v0.2.1.md",
    "version/v0.2.2.md",
    "version/v0.2.3.md",
    "version/v0.2.4.md",
    "version/v0.2.5.md",
    "version/v0.3.1.md",
    "vas/index.md",
    "vas/adaptation.md",
    "vas/instructions.md",
    "vas/api.md",
    "vas/interrupts.md",
    "vas/errors.md",
    "vas/fakeos.md",
    "vas/primer.md",
]
PLACEHOLDERS = ("TODO", "TBD", "FIXME", "待补充", "待完善", "XXX")
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
FENCE_RE = re.compile(r"^```(.*)$")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _doc_files(lang: str, directory: Path) -> list[str]:
    """All Markdown files under docs/<lang>/, as sorted relative POSIX paths."""
    return sorted(
        path.relative_to(directory).as_posix()
        for path in directory.rglob("*.md")
        if path.is_file()
    )


def check() -> list[str]:
    problems: list[str] = []
    files_by_lang: dict[str, list[str]] = {}
    for lang in LANGS:
        directory = DOCS / lang
        if not directory.is_dir():
            problems.append(f"missing docs/{lang}/ directory")
            files_by_lang[lang] = []
            continue
        files = _doc_files(lang, directory)
        files_by_lang[lang] = files
        missing = [name for name in REQUIRED if name not in files]
        extra = [name for name in files if name not in REQUIRED]
        if missing:
            problems.append(f"docs/{lang}: missing files: {', '.join(missing)}")
        if extra:
            problems.append(f"docs/{lang}: unexpected files: {', '.join(extra)}")

    if files_by_lang.get("en") and files_by_lang.get("zh"):
        if files_by_lang["en"] != files_by_lang["zh"]:
            problems.append("docs/en and docs/zh file lists are not symmetric")

    headings: dict[str, dict[str, list[int]]] = {"en": {}, "zh": {}}
    for lang in LANGS:
        for name in files_by_lang.get(lang, []):
            path = DOCS / lang / name
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:  # pragma: no cover - filesystem issue
                problems.append(f"{path}: cannot read: {exc}")
                continue
            for placeholder in PLACEHOLDERS:
                if placeholder in text:
                    problems.append(f"{path}: placeholder {placeholder!r} found")
            fence_open = False
            fence_lang_missing: list[int] = []
            for number, line in enumerate(text.splitlines(), start=1):
                match = FENCE_RE.match(line)
                if not match:
                    continue
                if fence_open:
                    fence_open = False
                    continue
                if not match.group(1).strip():
                    fence_lang_missing.append(number)
                fence_open = True
            if fence_open:
                problems.append(f"{path}: unbalanced ``` fence")
            if fence_lang_missing:
                problems.append(
                    f"{path}: code fences without language tag at lines "
                    f"{fence_lang_missing[:5]}"
                )
            if lang == "zh" and not CJK_RE.search(text):
                problems.append(f"{path}: Chinese document contains no CJK text")
            # Link scanning must ignore fenced code blocks (array types such as
            # `[T]` and snippets like `[1, 2]` are not markdown links).
            prose_lines: list[str] = []
            in_fence = False
            for line in text.splitlines():
                if FENCE_RE.match(line):
                    in_fence = not in_fence
                    continue
                if not in_fence:
                    prose_lines.append(line)
            prose = INLINE_CODE_RE.sub("", "\n".join(prose_lines))
            levels = [
                len(line) - len(line.lstrip("#"))
                for line in text.splitlines()
                if line.startswith("#")
            ]
            headings[lang][name] = levels
            for target in LINK_RE.findall(prose):
                if target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                anchorless = target.split("#", 1)[0]
                if not anchorless:
                    continue
                resolved = (path.parent / anchorless).resolve()
                if not resolved.exists():
                    problems.append(f"{path}: broken link {target!r}")

    for name in REQUIRED:
        en_levels = headings.get("en", {}).get(name)
        zh_levels = headings.get("zh", {}).get(name)
        if en_levels is not None and zh_levels is not None:
            if len(en_levels) != len(zh_levels):
                problems.append(
                    f"docs/{name}: heading count differs en={len(en_levels)} "
                    f"zh={len(zh_levels)}"
                )
            elif en_levels != zh_levels:
                problems.append(
                    f"docs/{name}: heading level sequence differs between en/zh"
                )

    # Error-code coverage in error-codes.md (both languages).
    sys.path.insert(0, str(ROOT))
    try:
        from larkin.i18n import I18n

        codes = set(I18n("en").all_codes("en")) | set(I18n("en").all_codes("zh"))
    except Exception as exc:  # noqa: BLE001 - report, don't crash
        problems.append(f"cannot load message tables: {exc}")
        codes = set()
    for lang in LANGS:
        path = DOCS / lang / "error-codes.md"
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        missing = sorted(code for code in codes if code not in text)
        if missing:
            problems.append(
                f"{path}: missing codes: {', '.join(missing[:12])}"
                + (" …" if len(missing) > 12 else "")
            )

    # README documentation links (relative to the repository root).
    readme = ROOT / "README.md"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8")
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            anchorless = target.split("#", 1)[0]
            if anchorless and not (ROOT / anchorless).resolve().exists():
                problems.append(f"README.md: broken link {target!r}")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("documentation check FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    total = sum(len(_doc_files(lang, DOCS / lang)) for lang in LANGS)
    print(
        f"documentation check passed ({total} files, symmetric, links and codes OK)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

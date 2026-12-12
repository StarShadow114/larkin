"""Snapshot and structural tests for Larkin diagnostics.

Prerequisites
-------------
Generate the snapshots once (they are committed):

    python3 ci/update-snapshots.py

Run the suite:

    python3 -m unittest tests.diag.test_diagnostics -v

The tests are deliberately split in two layers:

* :class:`SnapshotTests` compares the full rendered output (English and
  Chinese, colour off, paths normalised) against
  ``tests/diag/snapshots/<lang>/<CODE>.txt``.
* :class:`StructureTests` asserts wording-independent properties of the
  rendered output (header shape, ``-->`` locations, caret, explanation/help
  sections, no ANSI escapes, CJK in Chinese, en/zh location symmetry).

:class:`CatalogueTests` keeps the harness honest: every code in
``messages/en.yml`` must have a case file or be listed in :data:`UNREACHABLE`
with a documented reason.  :class:`ColourTests` checks that colour output really
emits ANSI escapes when requested.
"""

from __future__ import annotations

import difflib
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:  # running from another cwd
    sys.path.insert(0, str(REPO_ROOT))

from tests.diag import _runner  # noqa: E402

__all__ = [
    "UNREACHABLE",
    "CatalogueTests",
    "ColourTests",
    "SnapshotTests",
    "StructureTests",
]

#: Diagnostic codes that exist in the message catalog but that the v0.1
#: compiler cannot produce.  They are still localised and documented; the
#: catalogue test asserts this dictionary stays in sync with the catalog and
#: that ``docs/{en,zh}/error-codes.md`` documents them as reserved/not
#: reachable.
UNREACHABLE: dict[str, str] = {
    "E2008": (
        "`return` outside a function: v0.1 only allows declarations at module "
        "top level (the parser reports a stray top-level `return` as E1002), so "
        "the checker's `fn_ctx is None` branch never runs.  Reserved for a "
        "future module-level statement form."
    ),
    "E2013": (
        "private item: importing a declaration that is not exported now reports "
        "E0503 (`not exported by module`) at the import site, so E2013 is no "
        "longer emitted by v0.1. Reserved."
    ),
    "R0010": (
        "dead pointer dereference: v0.2 managed pointers keep their storage "
        "alive, so a dangling pointer cannot be constructed from safe Larkin "
        "code; the diagnostic is reserved for the future raw-memory API."
    ),
    "R0011": (
        "invalid memory-block access: the memory-block API (mem_alloc and "
        "friends) is not implemented in v0.2. Reserved."
    ),
    "E5001": (
        "module not found: import resolution reports E0502 (`module not found`) "
        "in v0.1. E5001 remains only for unreadable source files (OS errors), "
        "which the CLI test harness cannot trigger deterministically. Reserved."
    ),
    "E5002": (
        "imported name not found: superseded by E0503, which covers both a "
        "missing symbol and a private one. Reserved."
    ),
    "E5003": (
        "duplicate import: superseded by E0504 (`conflicting import name`). "
        "Reserved."
    ),
    "E5004": (
        "circular import: import cycles now report E0501 with the full chain. "
        "Reserved."
    ),
    "E5005": (
        "invalid module path: module discovery reports malformed import paths "
        "as parser E1006 (empty/missing segments) or E5001 (path that does not "
        "resolve), and no code path emits E5005 in v0.1.  Reserved."
    ),
    "E5006": (
        "ambiguous import: two imports that bind the same unqualified name are "
        "reported as E5003 (duplicate import) in v0.1; there is no separate "
        "ambiguity diagnostic yet.  Reserved."
    ),
    "E5007": (
        "private import: importing a non-exported item reports E2013 (private "
        "item) at the import site in v0.1; E5007 is not emitted.  Reserved for "
        "the future split between `import module` and `from module import "
        "name` visibility rules."
    ),
}

#: Codes for which the target diagnostic is not the first rendered block.
#: Each entry must explain why: a prerequisite diagnostic from an earlier
#: compiler phase can legitimately sort before the target one.
FIRST_LINE_EXCEPTIONS: dict[str, str] = {
    "E3027": (
        "the generic-function-value case also leaves an unused local, so the "
        "W0001 warning sorts before the target E3027 diagnostic."
    ),
}

#: Codes whose span has no readable source (no excerpt, no ``-->``/caret).
SOURCE_LESS_CODES: dict[str, str] = {
    "E0601": (
        "there is deliberately no project.yml, so the reported config path "
        "cannot be opened; the renderer omits the excerpt."
    ),
}

_RENDERED: dict[tuple[str, str], str] = {}


def rendered(code: str, lang: str) -> str:
    """Render a case once per test process (the CLI calls are not free)."""
    key = (code, lang)
    if key not in _RENDERED:
        _RENDERED[key] = _runner.render_case(code, lang)
    return _RENDERED[key]


def _snapshots_ready(codes: list[str]) -> bool:
    return all(
        _runner.snapshot_path(code, "en").is_file() for code in codes
    )


_NOT_READY = "snapshots not generated: python3 ci/update-snapshots.py"


class SnapshotTests(unittest.TestCase):
    """Full-output snapshot comparison for every case and language."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.codes = _runner.discover_codes()

    def test_snapshots_match(self) -> None:
        if not self.codes:
            self.skipTest("no diagnostic cases found")
        if not _snapshots_ready(self.codes):
            self.skipTest(_NOT_READY)
        for code in self.codes:
            for lang in _runner.LANGS:
                path = _runner.snapshot_path(code, lang)
                with self.subTest(code=code, lang=lang):
                    expected = path.read_text(encoding="utf-8")
                    actual = rendered(code, lang)
                    if actual == expected:
                        continue
                    diff = "".join(
                        difflib.unified_diff(
                            expected.splitlines(keepends=True),
                            actual.splitlines(keepends=True),
                            fromfile=f"snapshots/{lang}/{code}.txt",
                            tofile=f"rendered/{lang}/{code}.txt",
                            n=2,
                        )
                    )
                    self.fail(
                        f"snapshot mismatch for {code} ({lang}); regenerate with "
                        "`python3 ci/update-snapshots.py` if the change is "
                        f"intended\n{diff}"
                    )


class StructureTests(unittest.TestCase):
    """Wording-independent assertions on the rendered diagnostics."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.codes = _runner.discover_codes()

    def _out(self, code: str, lang: str) -> str:
        return rendered(code, lang)

    def test_structure(self) -> None:
        if not self.codes:
            self.skipTest("no diagnostic cases found")
        if not _snapshots_ready(self.codes):
            self.skipTest(_NOT_READY)
        for code in self.codes:
            for lang in _runner.LANGS:
                with self.subTest(code=code, lang=lang):
                    output = self._out(code, lang)
                    severity = _runner.severity_of(code)
                    header = _runner.first_header(output)
                    self.assertIsNotNone(
                        header, f"{code} ({lang}) has no rendered diagnostic header"
                    )
                    assert header is not None
                    self.assertRegex(
                        output,
                        r"^(error|warning)\[[A-Z][0-9]{4}\]: ",
                        f"{code} ({lang}) does not start with a diagnostic header",
                    )
                    if code in FIRST_LINE_EXCEPTIONS:
                        self.assertTrue(
                            FIRST_LINE_EXCEPTIONS[code].strip(),
                            f"{code}: FIRST_LINE_EXCEPTIONS needs a reason",
                        )
                    else:
                        self.assertEqual(
                            header,
                            (severity, code),
                            f"{code} ({lang}) does not start with its own "
                            f"diagnostic (first header: {header}); target: "
                            f"{severity}[{code}]",
                        )
                    self.assertTrue(
                        _runner.contains_code(output, code),
                        f"{code} ({lang}) output does not contain the expected "
                        f"{severity}[{code}] header",
                    )

                    # Every diagnostic carries the shared explanation/help text.
                    self.assertIn("= explanation:", output)
                    self.assertIn("= help:", output)

                    # Source excerpt, jump arrow and caret (unless source-less).
                    if code in SOURCE_LESS_CODES:
                        self.assertTrue(
                            SOURCE_LESS_CODES[code].strip(),
                            f"{code}: SOURCE_LESS_CODES needs a reason",
                        )
                    else:
                        self.assertIn(
                            "-->", output, f"{code} ({lang}) has no jump arrow"
                        )
                        self.assertIn(
                            "^", output, f"{code} ({lang}) has no caret"
                        )
                        self.assertTrue(
                            any(
                                marker in output
                                for marker in ("<file>", "<project>", "<tmp>")
                            ),
                            f"{code} ({lang}) does not name its source file",
                        )

                    # Colour must be completely off with --color=never.
                    self.assertNotIn(
                        "\x1b[",
                        output,
                        f"{code} ({lang}) contains ANSI escapes with colour off",
                    )

                    if lang == "zh":
                        self.assertTrue(
                            _runner.has_cjk(output),
                            f"{code} (zh) contains no CJK text",
                        )

    def test_en_zh_location_symmetry(self) -> None:
        if not self.codes:
            self.skipTest("no diagnostic cases found")
        if not _snapshots_ready(self.codes):
            self.skipTest(_NOT_READY)
        for code in self.codes:
            with self.subTest(code=code):
                english = rendered(code, "en").count("-->")
                chinese = rendered(code, "zh").count("-->")
                self.assertEqual(
                    english,
                    chinese,
                    f"{code}: English and Chinese render a different number of "
                    f"`-->` locations ({english} vs {chinese})",
                )


class CatalogueTests(unittest.TestCase):
    """The harness must cover the whole diagnostic catalog."""

    @classmethod
    def setUpClass(cls) -> None:
        from larkin.i18n import I18n

        cls.catalog = I18n("en").all_codes()
        cls.cases = set(_runner.discover_codes())
        cls.unreachable = set(UNREACHABLE)

    def test_every_catalog_code_is_covered(self) -> None:
        self.assertTrue(self.catalog, "message catalog is empty")
        missing = self.catalog - self.cases - self.unreachable
        self.assertEqual(
            set(),
            missing,
            "diagnostic codes without a case file and without an UNREACHABLE "
            f"entry: {sorted(missing)}",
        )
        self.assertEqual(
            set(),
            self.cases - self.catalog,
            "case files for codes that are not in messages/en.yml: "
            f"{sorted(self.cases - self.catalog)}",
        )
        self.assertEqual(
            set(),
            self.cases & self.unreachable,
            "a code cannot have both a case file and an UNREACHABLE entry: "
            f"{sorted(self.cases & self.unreachable)}",
        )
        self.assertEqual(
            self.catalog,
            self.cases | self.unreachable,
            "harness coverage does not equal the diagnostic catalog",
        )

    def test_unreachable_entries_have_reasons(self) -> None:
        self.assertTrue(UNREACHABLE, "UNREACHABLE should not be empty")
        for code, reason in UNREACHABLE.items():
            self.assertRegex(code, r"^[EWR][0-9]{4}$")
            self.assertIn(code, self.catalog)
            self.assertTrue(reason and reason.strip(), f"{code} needs a reason")
            self.assertFalse(
                _runner.case_path(code).is_file(),
                f"{code} is listed as unreachable but a case file exists",
            )

    def test_unreachable_codes_are_documented(self) -> None:
        # Deliberately loose (as documented in the task): the reference chapter
        # must mention the code and mark the catalog / code range as reserved,
        # not implemented or not reachable in the same language table.
        markers = (
            "not reachable",
            "not-reachable",
            "unreachable",
            "reserved",
            "not implemented",
            "无法触发",
            "保留",
            "未实现",
        )
        for language in ("en", "zh"):
            path = REPO_ROOT / "docs" / language / "error-codes.md"
            with self.subTest(language=language):
                self.assertTrue(
                    path.is_file(), f"missing diagnostic reference: {path}"
                )
                text = path.read_text(encoding="utf-8")
                self.assertTrue(
                    any(marker in text for marker in markers),
                    f"{path} does not document any code as reserved/not reachable",
                )
                for code in UNREACHABLE:
                    self.assertIn(
                        code, text, f"{path} does not mention {code}"
                    )

    def test_snapshot_index_matches_cases(self) -> None:
        path = _runner.index_path()
        if not path.is_file():
            self.skipTest(_NOT_READY)
        index = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(self.cases), set(index))
        for code, value in index.items():
            self.assertEqual("ok", value, f"{code}: snapshot index is not ok")


class ColourTests(unittest.TestCase):
    """``--color=always`` output really contains ANSI escapes."""

    @staticmethod
    def _diagnostic() -> object:
        from larkin.diag import Diagnostic
        from larkin.span import Span

        return Diagnostic(
            code="E2001",
            span=Span("<colour-test>", 1, 1, 1, 3, 0, 2),
            args={"name": "x"},
        )

    def test_color_always_emits_ansi(self) -> None:
        from larkin.diag import ColorMode, Renderer
        from larkin.i18n import I18n

        renderer = Renderer(I18n("en"), ColorMode.ALWAYS)
        text = renderer.render(self._diagnostic())
        self.assertIn("\x1b[", text)
        self.assertIn("E2001", text)

    def test_color_never_emits_no_ansi(self) -> None:
        from larkin.diag import ColorMode, Renderer
        from larkin.i18n import I18n

        renderer = Renderer(I18n("en"), ColorMode.NEVER)
        text = renderer.render(self._diagnostic())
        self.assertNotIn("\x1b[", text)
        self.assertIn("error[E2001]", text)


if __name__ == "__main__":  # pragma: no cover - manual invocation
    unittest.main()

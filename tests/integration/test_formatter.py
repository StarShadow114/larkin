"""End-to-end tests for ``larkin fmt`` (formatting contract, section 13)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration.util import make_project_yml, run_cli, write_files

MISFORMATTED = (
    "// keep me\n"
    "fn main() ->Void{\n"
    'println("x")\n'
    "}\n"
)

FORMATTED = (
    "// keep me\n"
    "fn main() -> Void {\n"
    '    println("x")\n'
    "}\n"
)


class FormatterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "fmt"
        write_files(
            self.root,
            {
                "project.yml": make_project_yml("fmt"),
                "src/main.lk": MISFORMATTED,
            },
        )
        self.source = self.root / "src" / "main.lk"

    def test_check_fails_on_misformatted_file(self) -> None:
        result = run_cli("fmt", ".", "--check", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("would reformat", result.stderr)
        self.assertIn("need formatting", result.stderr)
        # --check must not modify the file.
        self.assertEqual(self.source.read_text(encoding="utf-8"), MISFORMATTED)

    def test_fmt_fixes_the_file_and_check_passes(self) -> None:
        formatted = run_cli("fmt", ".", cwd=self.root)
        self.assertEqual(formatted.returncode, 0, formatted.stderr)
        self.assertIn("formatted", formatted.stdout)
        self.assertEqual(self.source.read_text(encoding="utf-8"), FORMATTED)

        check = run_cli("fmt", ".", "--check", cwd=self.root)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("format check passed", check.stdout)

    def test_formatting_preserves_semantics(self) -> None:
        run_cli("fmt", ".", cwd=self.root)
        result = run_cli("run", ".", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "x\n")

    def test_fmt_is_idempotent(self) -> None:
        run_cli("fmt", ".", cwd=self.root)
        first = self.source.read_text(encoding="utf-8")
        run_cli("fmt", ".", cwd=self.root)
        self.assertEqual(self.source.read_text(encoding="utf-8"), first)

    def test_fmt_stdout_does_not_write(self) -> None:
        result = run_cli("fmt", str(self.source), "--stdout", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, FORMATTED)
        self.assertEqual(self.source.read_text(encoding="utf-8"), MISFORMATTED)

    def test_fmt_lexical_error_is_reported(self) -> None:
        broken = self.root / "src" / "broken.lk"
        broken.write_text("fn main() -> Void { § }\n", encoding="utf-8")
        before = broken.read_text(encoding="utf-8")
        result = run_cli("fmt", ".", "--check", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0001", result.stderr)
        self.assertEqual(broken.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()

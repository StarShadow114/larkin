"""Tests for the hidden LangDebug switch and its diagnostic output."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARKIN = REPO_ROOT / "bin" / "larkin"


def _run(args: list[str], *, env_extra: dict[str, str] | None = None,
         cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT) + (
        os.pathsep + environment["PYTHONPATH"]
        if environment.get("PYTHONPATH")
        else ""
    )
    environment["LARKIN_LANG"] = "en"
    environment.pop("LARKIN_LANGDEBUG", None)
    environment.pop("LARKIN_WATCHDOG", None)
    if env_extra:
        environment.update(env_extra)
    return subprocess.run(
        [str(LARKIN), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd or REPO_ROOT),
        env=environment,
        timeout=120,
    )


class LangDebugTests(unittest.TestCase):
    def test_marker_module_and_hidden_flag_parser(self) -> None:
        from larkin import LangDebug, langdebug

        self.assertIs(langdebug.LangDebug, LangDebug)
        cleaned, enabled = langdebug.command_line(
            ["--langdebug", "build", ".", "--langdebug"]
        )
        self.assertEqual(cleaned, ["build", "."])
        self.assertTrue(enabled)
        old = os.environ.pop("LARKIN_LANGDEBUG", None)
        try:
            self.assertEqual(langdebug.command_line(["build", "."]), (["build", "."], False))
        finally:
            if old is not None:
                os.environ["LARKIN_LANGDEBUG"] = old

    def test_flag_is_not_listed_in_help(self) -> None:
        for args in (["--help"], ["build", "--help"], ["check", "-h"]):
            result = _run(args)
            self.assertNotIn("langdebug", result.stdout)
            self.assertNotIn("langdebug", result.stderr)

    def test_flag_works_for_any_subcommand_and_position(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text('fn main() -> Void { println("ok") }\n', encoding="utf-8")
            for args in (
                ["check", str(source), "--langdebug"],
                ["--langdebug", "check", str(source)],
            ):
                result = _run(args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("startup command=check", result.stderr)
                self.assertIn("discover/order", result.stderr)
                self.assertIn("unit/check-start", result.stderr)
                self.assertIn("done command=check", result.stderr)

    def test_environment_enables_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text('fn main() -> Void { println("ok") }\n', encoding="utf-8")
            result = _run(
                ["check", str(source)],
                env_extra={"LARKIN_LANGDEBUG": "1"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("startup command=check", result.stderr)

    def test_no_diagnostics_when_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text('fn main() -> Void { println("ok") }\n', encoding="utf-8")
            result = _run(["check", str(source)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("[langdebug]", result.stderr)

    def test_debug_flag_is_not_forwarded_to_the_program(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text('fn main() -> Void { println("program") }\n', encoding="utf-8")
            result = _run(["run", str(source), "--langdebug"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("program\n", result.stdout)
            self.assertNotIn("--langdebug", result.stdout)


if __name__ == "__main__":
    unittest.main()

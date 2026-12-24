"""End-to-end tests for 0.2.5-PreRelease2: contracts, syntax sugar and REPL."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.integration import util

ALL_FEATURES = '''fn f(x: Int) -> Int pre { x > 0 } post { result > 0 } { x }
fn main() -> Void {
    mut i = 0
    ++i
    --i
    ++i
    [i > 0] println("cond")
    [i > 10] println("never")
    contract_assert i == 1
    println(str(f(3)))
}
'''

EXPECTED = "cond\n3\n"


def _project(main: str) -> tempfile.TemporaryDirectory:
    tmp = tempfile.TemporaryDirectory(prefix="larkin-pr2-")
    util.write_project(Path(tmp.name), main)
    return tmp


class CompileRunTests(unittest.TestCase):
    def test_check_and_run(self) -> None:
        with _project(ALL_FEATURES) as tmp:
            check = util.run_cli("check", cwd=tmp)
            self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
            result = util.run_cli("run", cwd=tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stdout, EXPECTED)


class ContractLevelTests(unittest.TestCase):
    def test_enforce_reports_r0018(self) -> None:
        with _project("fn main() -> Void { contract_assert 1 > 2 }\n") as tmp:
            result = util.run_cli("run", "--contract-level", "enforce", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("R0018", result.stdout + result.stderr)

    def test_observe_continues(self) -> None:
        with _project("fn main() -> Void { contract_assert 1 > 2 }\n") as tmp:
            result = util.run_cli("run", "--contract-level", "observe", cwd=tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("R0018", result.stdout + result.stderr)

    def test_ignore_continues(self) -> None:
        with _project("fn main() -> Void { contract_assert 1 > 2 }\n") as tmp:
            result = util.run_cli("run", "--contract-level", "ignore", cwd=tmp)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_post_violation_on_early_return(self) -> None:
        src = (
            "fn f(x: Int) -> Int post { result > 100 } { return x }\n"
            "fn main() -> Void { println(str(f(3))) }\n"
        )
        with _project(src) as tmp:
            result = util.run_cli("run", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("post:f", result.stdout + result.stderr)


class CliDiagnosticTests(unittest.TestCase):
    def test_immutable_inc_reports_e2005(self) -> None:
        with _project("fn main() -> Void { let i = 0; ++i }\n") as tmp:
            result = util.run_cli("check", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("E2005", result.stdout + result.stderr)

    def test_bad_target_reports_e3033(self) -> None:
        with _project("fn main() -> Void { ++1 }\n") as tmp:
            result = util.run_cli("check", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("E3033", result.stdout + result.stderr)

    def test_e3034_contract_clause_statement(self) -> None:
        with _project("fn f(x: Int) -> Int pre { let y = 1 } { x }\n") as tmp:
            result = util.run_cli("check", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("E3034", result.stdout + result.stderr)

    def test_version(self) -> None:
        result = util.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn("0.2.5-PreRelease2", result.stdout)


class ReplCliTests(unittest.TestCase):
    def test_repl_session(self) -> None:
        result = subprocess.run(
            [str(util.LARKIN), "repl"],
            cwd=util.REPO_ROOT,
            env=util.cli_environment(),
            input="let x = 5\nx + 1\nfn twice(n: Int) -> Int { n * 2 }\n"
                  "twice(x)\n:history\n:quit\n",
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("6", result.stdout)
        self.assertIn("10", result.stdout)
        self.assertIn("let x = 5", result.stdout)
        self.assertIn("Larkin REPL", result.stdout)

    def test_repl_help_flag(self) -> None:
        result = util.run_cli("repl", "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--contract-level", result.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

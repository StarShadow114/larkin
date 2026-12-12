"""Integration tests for the v0.2.1 source debugger."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class DebuggerTests(unittest.TestCase):
    def run_debugger(self, source: str, commands: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "main.lk"
            path.write_text(source, encoding="utf-8")
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(REPO_ROOT)
            return subprocess.run(
                [sys.executable, "-m", "larkin", "debug", str(path)],
                input=commands,
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=environment,
                timeout=60,
            )

    def test_entry_breakpoint_and_locals(self) -> None:
        result = self.run_debugger(
            """fn main() -> Void {
    let x = 7
    println(str(x))
}
""",
            "next\ninfo locals\nprint x\ncontinue\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Paused (entry)", result.stderr)
        self.assertIn("x = 7", result.stderr)
        self.assertEqual(result.stdout, "7\n")

    def test_line_breakpoint(self) -> None:
        result = self.run_debugger(
            """fn main() -> Void {
    let a = 1
    let b = a + 2
    println(str(b))
}
""",
            "break 4\ncontinue\ninfo locals\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Paused (breakpoint)", result.stderr)
        self.assertIn("a = 1", result.stderr)
        self.assertIn("b = 3", result.stderr)

    def test_backtrace_and_function_breakpoint(self) -> None:
        result = self.run_debugger(
            """fn add(a: Int, b: Int) -> Int {
    return a + b
}

fn main() -> Void {
    println(str(add(2, 3)))
}
""",
            "break add\ncontinue\nbt\ninfo locals\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("function breakpoint", result.stderr)
        self.assertIn("add", result.stderr)
        self.assertIn("a = 2", result.stderr)
        self.assertIn("b = 3", result.stderr)


if __name__ == "__main__":
    unittest.main()

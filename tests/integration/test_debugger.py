"""Integration tests for the gdb-style source debugger."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


class DebuggerTests(unittest.TestCase):
    def run_debugger(self, source: str, commands: str,
                     *cli_args: str) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "main.lk"
            path.write_text(source, encoding="utf-8")
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(REPO_ROOT)
            return subprocess.run(
                [sys.executable, "-m", "larkin", "debug", *cli_args, str(path)],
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
        self.assertIn("main (", result.stderr)
        self.assertIn("let x = 7", result.stderr)
        self.assertIn("println(str(x))", result.stderr)
        self.assertIn("x = 7", result.stderr)
        self.assertIn("$1 = 7", result.stderr)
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
        self.assertIn("Breakpoint 1", result.stderr)
        self.assertIn("println(str(b))", result.stderr)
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
            "break add\ncontinue\nbt\ninfo args\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Breakpoint 1", result.stderr)
        self.assertIn("main::add", result.stderr)
        self.assertIn("return a + b", result.stderr)
        self.assertIn("#0  main::add", result.stderr)
        self.assertIn("a = 2", result.stderr)
        self.assertIn("b = 3", result.stderr)

    def test_source_step_enters_function_and_next_over(self) -> None:
        result = self.run_debugger(
            """fn add(a: Int, b: Int) -> Int {
    return a + b
}

fn main() -> Void {
    let x = 1
    let y = 2
    let z = add(x, y)
    println(str(z))
}
""",
            "next\nnext\nstep\ninfo args\nnext\nnext\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("let z = add(x, y)", result.stderr)
        self.assertIn("main::add", result.stderr)
        self.assertIn("return a + b", result.stderr)
        self.assertIn("a = 1", result.stderr)

    def test_restart_with_run(self) -> None:
        result = self.run_debugger(
            """fn main() -> Void {
    println("again")
}
""",
            "run\ncontinue\nquit\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Restarting program", result.stderr)
        self.assertEqual(result.stdout, "again\n")


    def test_debug_color_always_and_never(self) -> None:
        source = 'fn main() -> Void {\n    println("ok")\n}\n'
        coloured = self.run_debugger(source, "quit\n", "--color", "always")
        self.assertEqual(coloured.returncode, 0, coloured.stderr)
        self.assertIn("\x1b[", coloured.stderr)
        self.assertIn("Starting program", coloured.stderr)
        plain = self.run_debugger(source, "quit\n", "--color", "never")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertNotIn("\x1b[", plain.stderr)
        automatic = self.run_debugger(source, "quit\n")
        self.assertNotIn("\x1b[", automatic.stderr)


if __name__ == "__main__":
    unittest.main()

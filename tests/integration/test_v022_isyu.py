"""Integration tests for `.lks` scripts, std::isyu and std::thread."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARKIN = REPO_ROOT / "bin" / "larkin"


def _environment() -> dict[str, str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT)
    environment.setdefault("LARKIN_LANG", "en")
    return environment


def _run_path(path: Path, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(LARKIN), "run", str(path)],
        input=stdin,
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
        env=_environment(),
        timeout=120,
    )


class ScriptModeTests(unittest.TestCase):
    def test_lks_runs_top_down_without_main_or_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hello.lks"
            path.write_text(
                'fn greet(name: Str) -> Str { return "hi " + name }\n'
                'let who = "script"\n'
                "println(greet(who))\n"
                "for i in 0..3 { println(str(i)) }\n",
                encoding="utf-8",
            )
            result = _run_path(path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "hi script\n0\n1\n2\n")

    def test_lks_in_project_uses_project_config(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "project.yml").write_text(
                "name: scripts\nversion: 0.2.2\nlang: en\n"
                "entry: scripts/tool.lks\noutput: build/tool\n",
                encoding="utf-8",
            )
            (root / "scripts" / "tool.lks").write_text(
                'println("project script")\n', encoding="utf-8"
            )
            result = _run_path(root / "scripts" / "tool.lks")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "project script\n")


class IsyuTests(unittest.TestCase):
    def test_run_and_capture_scripts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target.lks"
            target.write_text('println("target")\n', encoding="utf-8")
            source = root / "main.lk"
            source.write_text(
                "import std::isyu\n"
                "fn main() -> Void {\n"
                f'    println("code " + str(isyu::run("{target}")))\n'
                '    println(isyu::capture_code("println(\\"inner\\")"))\n'
                "}\n",
                encoding="utf-8",
            )
            result = _run_path(source)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, "target\ncode 0\ninner\n\n")


class ThreadTests(unittest.TestCase):
    def test_threads_run_and_join(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "threads.lk"
            path.write_text(
                "import std::thread\n"
                "fn worker(n: Int) -> Void {\n"
                "    mut sum = 0\n"
                "    mut i = 0\n"
                "    while i < n { sum += i; i += 1 }\n"
                '    println("worker " + str(n) + " " + str(sum))\n'
                "}\n"
                "fn main() -> Void {\n"
                "    let a = thread::spawn(worker, [4])\n"
                "    let b = thread::spawn(worker, [6])\n"
                "    a.join()\n"
                "    b.join()\n"
                '    println("threads " + str(thread::count()))\n'
                "}\n",
                encoding="utf-8",
            )
            result = _run_path(path)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = set(result.stdout.splitlines())
            self.assertIn("worker 4 6", lines)
            self.assertIn("worker 6 15", lines)
            self.assertIn("threads 0", lines)

    def test_thread_failure_surfaces_as_r0017(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "threads.lk"
            path.write_text(
                "import std::thread\n"
                "fn fail() -> Void { panic(\"boom\") }\n"
                "fn main() -> Void {\n"
                "    let worker = thread::spawn(fail, [])\n"
                "    worker.join()\n"
                "}\n",
                encoding="utf-8",
            )
            result = _run_path(path)
            self.assertEqual(result.returncode, 1)
            self.assertIn("R0017", result.stderr)


if __name__ == "__main__":
    unittest.main()

"""Multi-process incremental-lock tests (ARCHITECTURE section 8).

The incremental cache is protected by an ``O_EXCL`` lock file.  These tests
start several real ``larkin`` processes and verify exclusive access, stale-lock
recovery, the ``E0610`` timeout path and RAII release on compilation errors.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.integration.util import LARKIN, cli_environment, run_cli, write_project

PROGRAM = (
    "fn main() -> Void {\n"
    '    println("concurrent build")\n'
    "}\n"
)

LOCK_TIMEOUT_MS = 400


def fast_lock_project(
    root: Path,
    source: str = PROGRAM,
    lock_timeout_ms: int = LOCK_TIMEOUT_MS,
) -> Path:
    """Create a project with a configurable incremental lock timeout."""
    config = (
        "name: locked\n"
        "version: 0.1.0\n"
        "authors: []\n"
        'description: "lock test"\n'
        "lang: en\n"
        "entry: src/main.lk\n"
        "output: build/locked\n"
        "compiler:\n"
        "  optimization: 2\n"
        "  debug_info: true\n"
        "  warnings_as_errors: false\n"
        "  target: vm\n"
        "dependencies: {}\n"
        "incremental:\n"
        "  enabled: true\n"
        "  cache_dir: .larkin-cache\n"
        f"  lock_timeout_ms: {lock_timeout_ms}\n"
        "format:\n"
        "  indent: 4\n"
        "  max_width: 100\n"
        "  trailing_comma: true\n"
        "test:\n"
        "  dir: tests\n"
        '  pattern: "*_test.lk"\n'
    )
    root.mkdir(parents=True, exist_ok=True)
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "project.yml").write_text(config, encoding="utf-8")
    (root / "src" / "main.lk").write_text(source, encoding="utf-8")
    return root


class LockingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = fast_lock_project(self.base / "locked")
        self.cache = self.root / ".larkin-cache"
        self.lock = self.cache / "lock"

    # -- helpers -------------------------------------------------------
    def _write_lock(self, pid: int) -> None:
        self.cache.mkdir(parents=True, exist_ok=True)
        self.lock.write_text(
            json.dumps({"pid": pid, "time": "2000-01-01T00:00:00+00:00"}),
            encoding="utf-8",
        )

    def _start_sleeper(self) -> subprocess.Popen[str]:
        sleeper = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def cleanup() -> None:
            if sleeper.poll() is None:
                sleeper.kill()
            sleeper.wait(timeout=10)

        self.addCleanup(cleanup)
        return sleeper

    # -- tests ---------------------------------------------------------
    def test_parallel_builds_all_succeed(self) -> None:
        # A generous timeout keeps the test reliable on slow machines: the
        # point is exclusive access, not the timeout path.
        parallel_root = fast_lock_project(
            self.base / "parallel", lock_timeout_ms=10000
        )
        processes = [
            subprocess.Popen(
                [str(LARKIN), "build", "."],
                cwd=str(parallel_root),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=cli_environment(),
            )
            for _ in range(6)
        ]
        for index, process in enumerate(processes):
            stdout, stderr = process.communicate(timeout=180)
            self.assertEqual(
                process.returncode, 0, f"build #{index} failed:\n{stderr}"
            )
            self.assertIn("built ", stdout)
        self.assertTrue((parallel_root / "build" / "locked").is_file())
        self.assertFalse(
            (parallel_root / ".larkin-cache" / "lock").exists(),
            "the lock must be released",
        )

    def test_held_lock_times_out_with_e0610(self) -> None:
        sleeper = self._start_sleeper()
        self._write_lock(sleeper.pid)
        result = run_cli("build", ".", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0610", result.stderr)
        self.assertIn("lock timeout", result.stderr.lower())
        # The lock belongs to the live process, so it is not removed.
        self.assertTrue(self.lock.exists())

    def test_stale_lock_is_removed_with_w0610(self) -> None:
        self._write_lock(999999)
        result = run_cli("build", ".", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("W0610", result.stderr)
        self.assertIn("built ", result.stdout)
        self.assertFalse(self.lock.exists())
        self.assertTrue((self.root / "build" / "locked").is_file())

    def test_lock_released_when_compilation_fails(self) -> None:
        broken = fast_lock_project(
            self.base / "broken",
            'fn main() -> Void {\n    let value: Int = "text"\n}\n',
        )
        lock = broken / ".larkin-cache" / "lock"
        result = run_cli("build", ".", cwd=broken)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E3001", result.stderr)
        self.assertFalse(lock.exists(), "the lock must be released on error")

    def test_lock_is_released_before_the_process_exits(self) -> None:
        first = run_cli("build", ".", cwd=self.root)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertFalse(self.lock.exists())
        second = run_cli("build", ".", "--verbose", cwd=self.root)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("[hit ]", second.stderr)


if __name__ == "__main__":
    unittest.main()

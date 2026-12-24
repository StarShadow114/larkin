"""End-to-end tests for 0.2.5-Snapshot4.

Drives the real CLI on the two conformance example projects and on a small
program that combines `async`/`await`, `std::sched` and `std::thread`.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.integration import util

CONCURRENCY = '''import std::future
import std::sched
import std::thread

fn work(n: Int) -> Int { return n * 3 }

fn main() -> Void {
    let a = async work(2)
    let b = async work(4)
    println(str(future::wait(a)))
    println(str(future::wait(b)))
    println(str(future::poll(a)))
    println(str(future::stats()[2]))

    let scheduler = sched::create(2)
    let pid = scheduler.spawn("kernel", 4, 0)
    println(str(scheduler.grant() == pid))
    println(str(scheduler.state(pid)))
    scheduler.finish(pid)
    println(str(scheduler.stats()[4]))

    let atom = thread::atomic(1)
    println(str(atom.add(9)))
    let mutex = thread::new_mutex()
    mutex.lock()
    println(str(mutex.try_lock()))
    mutex.unlock()
    let channel = thread::channel(1)
    channel.send("packet")
    println(str(channel.try_recv()))
}
'''

EXPECTED = "6\n12\ntrue\n2\ntrue\n1\n1\n10\nfalse\npacket\n"


class Snapshot2ExampleTests(unittest.TestCase):
    def _check_example(self, name: str) -> None:
        project = util.REPO_ROOT / "examples" / name
        expected = (project / "expected.txt").read_text(encoding="utf-8")
        build = util.run_cli("build", str(project), "--target", "vm")
        self.assertEqual(build.returncode, 0, build.stderr)
        run = util.run_cli("run", str(project))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, expected)

    def test_syntax_all_conformance(self) -> None:
        self._check_example("syntax-all")

    def test_network_all_conformance(self) -> None:
        self._check_example("network-all")

    def test_version_string(self) -> None:
        result = util.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn("0.2.5-PreRelease2", result.stdout)


class Snapshot2ConcurrencyTest(unittest.TestCase):
    def test_async_sched_thread_together(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src" / "main.lk").write_text(CONCURRENCY, encoding="utf-8")
            # The 0.2.5 config DSL doubles as the project file here.
            (root / ".config.lks").write_text(
                'config {\n    name = "concurrency"\n'
                '    entry = "src/main.lk"\n}\n', encoding="utf-8"
            )
            check = util.run_cli("check", ".", cwd=root)
            self.assertEqual(check.returncode, 0, check.stderr)
            run = util.run_cli("run", ".", cwd=root)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, EXPECTED)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

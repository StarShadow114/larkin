"""Unit tests for 0.2.5-Snapshot4.

Covers the new `async`/`await` syntax (keywords, AST, checker and codegen),
the deterministic scheduler backend, the enhanced thread backend, the async
runtime, LSP/editor registrations and the generated standards-style
specification.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from larkin import ast, async_backend, bytecode, checker, codegen, config_dsl, lsp
from larkin import parser, sched_backend, thread_backend
from larkin.diag import DiagnosticBag
from larkin.tokens import KEYWORDS

_ROOT = Path(__file__).resolve().parents[2]
_EDITOR = _ROOT / "editors" / "lazyvim"


class AsyncSyntaxTests(unittest.TestCase):
    def test_keywords_reserved(self) -> None:
        self.assertIn("async", KEYWORDS)
        self.assertIn("await", KEYWORDS)

    def test_ast_nodes(self) -> None:
        bag = DiagnosticBag()
        module = parser.parse_source(
            "fn main() -> Void { let t = async work(1); await t }",
            "<test>.lk", "main", bag,
        )
        self.assertFalse([d for d in bag.diagnostics if d.code.startswith("E10")])
        body = module.decls[-1].body.items
        let_stmt = body[0]
        self.assertIsInstance(let_stmt.init, ast.AsyncExpr)
        self.assertIsInstance(let_stmt.init.operand, ast.Call)
        self.assertIsInstance(body[1], ast.AwaitExpr)

    def test_async_requires_call(self) -> None:
        bag = DiagnosticBag()
        parser.parse_source(
            "fn main() -> Void { let t = async 1 }", "<test>.lk", "main", bag
        )
        self.assertIn("E1002", [d.code for d in bag.diagnostics])

    def test_checker_and_codegen(self) -> None:
        source = """fn work(n: Int) -> Int { return n * 2 }
fn main() -> Void { let t = async work(2); println(str(await t)) }
"""
        bag = DiagnosticBag()
        module = parser.parse_source(source, "<test>.lk", "main", bag)
        self.assertFalse([d for d in bag.diagnostics if d.severity == "error"])
        interface = checker.check_module(module, {}, bag)
        self.assertFalse([d for d in bag.diagnostics if d.severity == "error"])
        let_stmt = module.decls[-1].body.items[0]
        self.assertEqual(let_stmt.init.target_name, "main::work")
        unit = codegen.compile_module(module, interface)
        ops = [
            bytecode.OPCODE_NAMES.get(instr[0], instr[0])
            for function in unit.functions for instr in function.code
        ]
        self.assertIn("MAKE_ARRAY", ops)
        self.assertIn("CALL", ops)


class SchedulerBackendTests(unittest.TestCase):
    def test_priority_and_round_robin(self) -> None:
        backend = sched_backend.SchedulerBackend()
        sid = backend.create(2)
        low = backend.spawn(sid, "low", 0)
        high = backend.spawn(sid, "high", 5)
        self.assertEqual(backend.grant(sid), high)
        self.assertEqual(sid, 1)
        backend.finish(sid, high)
        self.assertEqual(backend.grant(sid), low)
        self.assertEqual(backend.state(sid, low), sched_backend.RUNNING)

    def test_ticks_and_quantum_expiry(self) -> None:
        backend = sched_backend.SchedulerBackend()
        sid = backend.create(1)
        a = backend.spawn(sid, "a", 0)
        b = backend.spawn(sid, "b", 0)
        self.assertEqual(backend.tick(sid), a)
        self.assertEqual(backend.tick(sid), b)
        self.assertEqual(backend.tick(sid), a)
        self.assertEqual(backend.stats(sid)[5], 3)

    def test_block_wake_finish_and_task_stats(self) -> None:
        backend = sched_backend.SchedulerBackend()
        sid = backend.create(4)
        pid = backend.spawn(sid, "task", 1)
        self.assertEqual(backend.block(sid, pid), -1)
        self.assertEqual(backend.state(sid, pid), sched_backend.BLOCKED)
        self.assertEqual(backend.wake(sid, pid), pid)
        self.assertEqual(backend.finish(sid, pid), -1)
        stats = backend.task_stats(sid, pid)
        self.assertEqual(stats[0], sched_backend.DONE)
        self.assertEqual(backend.stats(sid)[4], 1)

    def test_default_scheduler_is_reserved(self) -> None:
        backend = sched_backend.SchedulerBackend()
        default = backend.default()
        created = backend.create(3)
        self.assertNotEqual(default, created)
        backend.spawn(default, "future", 0)
        backend.spawn(created, "kernel", 9)
        self.assertEqual(backend.stats(default)[0], 1)
        self.assertEqual(backend.stats(created)[0], 1)
        backend.finish(default, 1)
        self.assertEqual(backend.grant(default), -1)
        self.assertEqual(backend.grant(created), 1)
        self.assertEqual(backend.stats(created)[3], 0)


class ThreadBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = thread_backend.ThreadBackend()

    def test_mutex_channel_atomic(self) -> None:
        mutex = self.backend.mutex_new()
        self.assertTrue(self.backend.mutex_try_lock(mutex))
        self.assertFalse(self.backend.mutex_try_lock(mutex))
        self.backend.mutex_unlock(mutex)
        channel = self.backend.channel_new(2)
        self.backend.channel_send(channel, "hello")
        self.assertEqual(self.backend.channel_recv(channel, -1), "hello")
        self.assertTrue(self.backend.is_channel_sentinel(
            self.backend.channel_try_recv(channel)))
        self.backend.channel_close(channel)
        atom = self.backend.atomic_new(5)
        self.assertEqual(self.backend.atomic_add(atom, 3), 8)
        self.assertEqual(self.backend.atomic_load(atom), 8)

    def test_spawn_result_join_timeout_detach(self) -> None:
        handle = self.backend.spawn(lambda: 42)
        self.assertTrue(self.backend.join(handle, 5000))
        self.assertEqual(self.backend.result(handle), 42)
        self.backend.detach(handle)
        with self.assertRaises(ValueError):
            self.backend.is_alive(handle)

    def test_tls_is_per_thread(self) -> None:
        self.backend.tls_set("key", "main")
        values: list[str] = []

        def worker() -> None:
            self.backend.tls_set("key", "worker")
            values.append(self.backend.tls_get("key"))

        handle = self.backend.spawn(worker)
        self.backend.join(handle)
        self.assertEqual(values, ["worker"])
        self.assertEqual(self.backend.tls_get("key"), "main")


class AsyncRuntimeTests(unittest.TestCase):
    def test_spawn_await_poll_and_stats(self) -> None:
        scheduler = sched_backend.SchedulerBackend()
        runtime = async_backend.AsyncRuntime(scheduler)
        tid = runtime.spawn("work", lambda: 21 * 2)
        self.assertGreaterEqual(tid, 1)
        self.assertEqual(runtime.await_(tid, 5000), 42)
        self.assertTrue(runtime.poll(tid))
        stats = runtime.stats()
        self.assertEqual(stats[0], 1)
        self.assertEqual(stats[2], 1)
        self.assertEqual(runtime.pending_count(), 0)

    def test_sleep_all_race_cancel(self) -> None:
        runtime = async_backend.AsyncRuntime()
        slow = runtime.sleep(20)
        fast = runtime.spawn("fast", lambda: "done", priority=5)
        self.assertEqual(runtime.race([slow, fast]), fast)
        self.assertEqual(runtime.all([fast]), ["done"])
        later = runtime.sleep(100)
        self.assertTrue(runtime.cancel(later))
        self.assertEqual(runtime.state(later), async_backend.ASYNC_CANCELLED)


class RegistrationTests(unittest.TestCase):
    def test_builtin_tables(self) -> None:
        for name in ("_async_spawn", "_async_await", "_sched_tick",
                     "_mutex_new", "_channel_send", "_atomic_add"):
            self.assertIn(name, checker._BUILTIN_NAMES)
            self.assertIn(name, bytecode.BUILTIN_SHORT_NAMES)
            self.assertIn(name, bytecode.BUILTIN_ARITIES)

    def test_lsp_keywords_and_modules(self) -> None:
        self.assertIn("async", lsp._KEYWORDS)
        self.assertIn("await", lsp._KEYWORDS)
        self.assertIn("std::future", lsp._STDLIB_HELP)
        self.assertIn("std::sched", lsp._STDLIB_HELP)

    def test_editor_assets(self) -> None:
        syntax = (_EDITOR / "syntax" / "larkin.vim").read_text(encoding="utf-8")
        self.assertIn("larkinAsync", syntax)
        self.assertRegex(syntax, r"hi def link larkinAsync\s+\S+")
        omni = (_EDITOR / "autoload" / "larkin" / "omni.vim").read_text(encoding="utf-8")
        self.assertIn("'std::future'", omni)
        self.assertIn("'std::sched'", omni)
        self.assertIn("'async'", omni)
        queries = (_EDITOR / "queries" / "larkin" / "highlights.scm").read_text(encoding="utf-8")
        self.assertIn("(async_expression", queries)
        self.assertIn("(await_expression", queries)


class SpecificationTests(unittest.TestCase):
    def test_exists_and_symmetric(self) -> None:
        from tools import gen_specification

        en = (_ROOT / "docs" / "en" / "specification.md").read_text(encoding="utf-8")
        zh = (_ROOT / "docs" / "zh" / "specification.md").read_text(encoding="utf-8")
        self.assertIn("ISO/IEC", en)
        self.assertIn("ISO/IEC", zh)
        self.assertIn("0.2.5-PreRelease1", en)
        self.assertIn("0.2.5-PreRelease1", zh)
        levels_en = [len(x) - len(x.lstrip("#")) for x in en.splitlines() if x.startswith("#")]
        levels_zh = [len(x) - len(x.lstrip("#")) for x in zh.splitlines() if x.startswith("#")]
        self.assertEqual(levels_en, levels_zh)
        self.assertEqual(len(gen_specification.S), len(levels_en))
        self.assertIn("specification.md",
                      (_ROOT / "tools" / "check-docs.py").read_text(encoding="utf-8"))

    def test_config_dsl_unchanged(self) -> None:
        data, issues = config_dsl.parse_lkc('name = "x"\n')
        self.assertEqual(issues, [])
        self.assertEqual(data["name"], "x")


if __name__ == "__main__":
    unittest.main()

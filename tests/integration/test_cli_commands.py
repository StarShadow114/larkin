"""End-to-end tests for the command line interface (build/run/check/...)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.integration.util import (
    LARKIN,
    PYTHON,
    REPO_ROOT,
    assert_no_ansi,
    has_ansi,
    make_project_yml,
    run_cli,
    strip_ansi,
    write_files,
    write_project,
)

HELLO_PROGRAM = 'fn main() -> Void {\n    println("hello from the cli")\n}\n'


class CommandBasicsTests(unittest.TestCase):
    """Version, help, usage errors and the build/run/check trio."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_version(self) -> None:
        result = run_cli("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("larkin 0.2.5-PreRelease2", result.stdout)

    def test_help(self) -> None:
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in (
            "build",
            "run",
            "check",
            "fmt",
            "test",
            "new",
            "dump-tokens",
            "dump-ast",
        ):
            self.assertIn(command, result.stdout)

    def test_usage_error_exits_two(self) -> None:
        result = run_cli("no-such-command")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr)

    def test_unknown_flag_exits_two(self) -> None:
        result = run_cli("build", "--definitely-not-a-flag")
        self.assertEqual(result.returncode, 2)

    def test_build_run_check(self) -> None:
        root = write_project(self.base / "demo", HELLO_PROGRAM)
        check = run_cli("check", ".", cwd=root)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn("check passed: 1 module(s)", check.stdout)

        build = run_cli("build", ".", cwd=root)
        self.assertEqual(build.returncode, 0, build.stderr)
        self.assertIn("built ", build.stdout)
        bundle = root / "build" / "demo"
        self.assertTrue(bundle.is_file(), f"missing build artefact {bundle}")
        json.loads(bundle.read_text(encoding="utf-8"))  # valid JSON bundle

        run = run_cli("run", ".", cwd=root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "hello from the cli\n")

    def test_build_from_path_argument(self) -> None:
        root = write_project(self.base / "demo", HELLO_PROGRAM)
        result = run_cli("build", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((root / "build" / "demo").is_file())

    def test_build_verbose_reports_hit_and_miss(self) -> None:
        root = write_project(self.base / "demo", HELLO_PROGRAM)
        first = run_cli("build", ".", "--verbose", cwd=root)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("[miss]", first.stderr)
        self.assertIn("main", first.stderr)

        second = run_cli("build", ".", "--verbose", cwd=root)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("[hit ]", second.stderr)
        self.assertNotIn("[miss]", second.stderr)

    def test_build_release(self) -> None:
        root = write_project(self.base / "demo", HELLO_PROGRAM)
        result = run_cli("build", ".", "--release", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("built ", result.stdout)

    def test_native_target_is_a_runnable_executable(self) -> None:
        root = write_project(self.base / "demo", HELLO_PROGRAM)
        build = run_cli("build", ".", "--target", "native", cwd=root)
        self.assertEqual(build.returncode, 0, build.stderr)
        executable = root / "build" / "demo"
        self.assertTrue(executable.is_file())
        result = subprocess.run(
            [str(executable)], capture_output=True, text=True, timeout=120
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "hello from the cli\n")

    def test_run_single_file(self) -> None:
        root = self.base / "single"
        write_files(
            root,
            {
                "project.yml": make_project_yml(
                    "single", entry="src/other.lk"
                ),
                "src/other.lk": 'fn main() -> Void { println("other") }\n',
                "src/main.lk": 'fn main() -> Void { println("single file") }\n',
            },
        )
        result = run_cli("run", "src/main.lk", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "single file\n")

    def test_check_single_file(self) -> None:
        root = self.base / "single"
        write_files(
            root,
            {
                "project.yml": make_project_yml(
                    "single", entry="src/other.lk"
                ),
                "src/other.lk": "fn main() -> Void {\n}\n",
                "src/main.lk": "fn main() -> Void {\n}\n",
            },
        )
        result = run_cli("check", "src/main.lk", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_new_creates_a_runnable_project(self) -> None:
        created = run_cli("new", "fresh", "--dir", str(self.base))
        self.assertEqual(created.returncode, 0, created.stderr)
        root = self.base / "fresh"
        self.assertTrue((root / "project.yml").is_file())
        self.assertTrue((root / "src" / "main.lk").is_file())
        run = run_cli("run", ".", cwd=root)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "Hello, Larkin!\n")

    def test_new_rejects_invalid_name(self) -> None:
        result = run_cli("new", "a/b", "--dir", str(self.base))
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid project name", result.stderr)

    def test_dump_tokens(self) -> None:
        source = self.base / "tokens.lk"
        source.write_text("fn main() -> Void { let total = 1 }\n", encoding="utf-8")
        result = run_cli("dump-tokens", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("KIND", result.stdout)
        self.assertIn("fn", result.stdout)
        self.assertIn("IDENT", result.stdout)

    def test_dump_ast_is_json(self) -> None:
        source = self.base / "ast.lk"
        source.write_text("fn main() -> Void { }\n", encoding="utf-8")
        result = run_cli("dump-ast", str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        tree = json.loads(result.stdout)
        self.assertIsInstance(tree, dict)
        self.assertIn("decls", tree)

    def test_missing_input_file_is_reported(self) -> None:
        result = run_cli("dump-tokens", str(self.base / "nope.lk"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("cannot read", result.stderr)

    def test_test_command_runs_atest_functions(self) -> None:
        root = self.base / "tested"
        write_files(
            root,
            {
                "project.yml": make_project_yml("tested"),
                "src/main.lk": "fn main() -> Void {\n}\n",
                "tests/sample_test.lk": (
                    "@test\n"
                    "fn one_plus_one() -> Void {\n"
                    '    assert(1 + 1 == 2, "arithmetic")\n'
                    "}\n"
                ),
            },
        )
        result = run_cli("test", ".", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok   sample_test.lk::one_plus_one", result.stdout)
        self.assertIn("1/1 tests passed", result.stdout)

    def test_test_command_reports_failures(self) -> None:
        root = self.base / "failing"
        write_files(
            root,
            {
                "project.yml": make_project_yml("failing"),
                "src/main.lk": "fn main() -> Void {\n}\n",
                "tests/bad_test.lk": (
                    "@test\n"
                    "fn fails() -> Void {\n"
                    '    assert(false, "expected failure")\n'
                    "}\n"
                ),
            },
        )
        result = run_cli("test", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("0/1 tests passed", result.stdout)

    def test_test_command_without_test_files_fails(self) -> None:
        root = write_project(self.base / "empty-tests", HELLO_PROGRAM)
        result = run_cli("test", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("no test files matched", result.stderr)

    def test_check_reports_compiler_version(self) -> None:
        # `larkin --version` must agree with larkin/__init__.py
        from larkin import __version__

        result = run_cli("--version")
        self.assertIn(f"larkin {__version__}", result.stdout)

    def test_repository_examples_are_available(self) -> None:
        # Sanity check that the shared filesystem layout is what tests expect.
        self.assertTrue(LARKIN.is_file())
        self.assertTrue((REPO_ROOT / "examples" / "hello" / "src" / "main.lk").is_file())


class DiagnosticOutputTests(unittest.TestCase):
    """Localisation, colours and warning policy."""

    BAD_PROGRAM = "fn main() -> Void {\n    let value: Int = \"text\"\n}\n"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = write_project(self.base / "bad", self.BAD_PROGRAM)

    def test_english_diagnostics(self) -> None:
        result = run_cli("check", ".", "--lang", "en", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E3001", result.stderr)
        self.assertIn("Type mismatch", result.stderr)
        self.assertIn("= explanation:", result.stderr)
        self.assertIn("= help:", result.stderr)

    def test_chinese_diagnostics(self) -> None:
        result = run_cli("check", ".", "--lang", "zh", cwd=self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E3001", result.stderr)
        self.assertTrue(
            any("\u4e00" <= character <= "\u9fff" for character in result.stderr),
            "expected CJK characters in Chinese diagnostics",
        )

    def test_project_language_is_used(self) -> None:
        root = write_project(self.base / "zh-project", self.BAD_PROGRAM, lang="zh")
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(
            any("\u4e00" <= character <= "\u9fff" for character in result.stderr)
        )

    def test_color_never_has_no_ansi(self) -> None:
        result = run_cli("check", ".", "--color", "never", cwd=self.root)
        assert_no_ansi(self, result.stderr + result.stdout)

    def test_color_always_has_ansi(self) -> None:
        result = run_cli("check", ".", "--color", "always", cwd=self.root)
        self.assertTrue(has_ansi(result.stderr), "expected ANSI colour escapes")

    def test_no_color_environment_variable(self) -> None:
        result = run_cli(
            "check", ".", "--color", "auto", "--lang", "en", cwd=self.root,
            extra_env={"NO_COLOR": "1"},
        )
        assert_no_ansi(self, result.stderr)

    def test_warnings_are_reported_but_do_not_fail(self) -> None:
        root = write_project(
            self.base / "warn",
            "fn main() -> Void {\n    let unused = 1\n}\n",
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("W0001", result.stderr)

    def test_warnings_as_errors_exit_one(self) -> None:
        root = write_project(
            self.base / "warn-error",
            "fn main() -> Void {\n    let unused = 1\n}\n",
            warnings_as_errors=True,
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("W0001", result.stderr)
        self.assertIn("warnings are treated as errors", result.stderr)

    def test_missing_project_yml(self) -> None:
        empty = self.base / "empty"
        empty.mkdir()
        result = run_cli("check", ".", cwd=empty)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0601", strip_ansi(result.stderr))

    def test_invalid_config_type(self) -> None:
        root = self.base / "bad-config"
        write_files(
            root,
            {
                "project.yml": (
                    "name: bad-config\n"
                    "incremental:\n"
                    '  enabled: "yes"\n'
                    "entry: src/main.lk\n"
                ),
                "src/main.lk": "fn main() -> Void {\n}\n",
            },
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0602", result.stderr)

    def test_invalid_config_value(self) -> None:
        root = self.base / "bad-value"
        write_files(
            root,
            {
                "project.yml": "name: bad-value\nlang: klingon\nentry: src/main.lk\n",
                "src/main.lk": "fn main() -> Void {\n}\n",
            },
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0603", result.stderr)

    def test_missing_entry_file(self) -> None:
        root = self.base / "missing-entry"
        write_files(
            root,
            {
                "project.yml": (
                    "name: missing-entry\nentry: src/nope.lk\n"
                    "output: build/missing-entry\n"
                ),
            },
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0604", result.stderr)

    def test_invalid_yaml(self) -> None:
        root = self.base / "bad-yaml"
        write_files(
            root,
            {
                "project.yml": "name: [unterminated\n",
                "src/main.lk": "fn main() -> Void {\n}\n",
            },
        )
        result = run_cli("check", ".", cwd=root)
        self.assertEqual(result.returncode, 1)
        self.assertIn("E0611", result.stderr)


class RuntimeErrorTests(unittest.TestCase):
    """Runtime failures exit 1 and carry a rendered stack trace."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def _run(self, name: str, source: str) -> subprocess.CompletedProcess[str]:
        root = write_project(self.base / name, source)
        return run_cli("run", ".", cwd=root)

    def test_unwrap_nil(self) -> None:
        result = self._run(
            "r0001",
            "fn main() -> Void {\n"
            "    let value: Int? = nil\n"
            "    println(str(value!))\n"
            "}\n",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0001", result.stderr)
        self.assertIn("stack trace:", result.stderr)

    def test_index_out_of_bounds(self) -> None:
        result = self._run(
            "r0002",
            "fn main() -> Void {\n"
            "    let items = [1, 2, 3]\n"
            "    println(str(items[5]))\n"
            "}\n",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0002", result.stderr)
        self.assertIn("stack trace:", result.stderr)

    def test_division_by_zero(self) -> None:
        result = self._run(
            "r0003",
            "fn main() -> Void {\n"
            "    let divisor = 0\n"
            "    println(str(10 / divisor))\n"
            "}\n",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0003", result.stderr)
        self.assertIn("stack trace:", result.stderr)

    def test_panic(self) -> None:
        result = self._run(
            "r0006",
            'fn main() -> Void {\n    panic("boom")\n}\n',
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0006", result.stderr)
        self.assertIn("stack trace:", result.stderr)

    def test_assertion_failure(self) -> None:
        result = self._run(
            "r0005",
            'fn main() -> Void {\n    assert(false, "expected")\n}\n',
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0005", result.stderr)
        self.assertIn("stack trace:", result.stderr)
        self.assertIn("expected", strip_ansi(result.stderr))

    def test_slice_bounds(self) -> None:
        result = self._run(
            "r0007",
            "fn main() -> Void {\n"
            "    let items = [1, 2]\n"
            "    println(str(len(items[1..5])))\n"
            "}\n",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("R0007", result.stderr)
        self.assertIn("stack trace:", result.stderr)

    def test_partial_stdout_is_flushed_before_the_panic(self) -> None:
        result = self._run(
            "partial",
            'fn main() -> Void {\n    println("before")\n    panic("after")\n}\n',
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "before\n")
        self.assertIn("R0006", result.stderr)


class TaskCommandTests(unittest.TestCase):
    """``larkin task`` reads the ``task:`` block of project.yml."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "demo"
        config = make_project_yml(
            extra=(
                "task:\n"
                "  hello: echo hello-from-task\n"
                "  described:\n"
                "    command: echo described-task\n"
                "    description: a described task\n"
                "  fail: exit 7\n"
            )
        )
        write_project(self.root, HELLO_PROGRAM, project_yml_text=config)

    def _task(self, *args: str):
        return run_cli("task", *args, cwd=self.root)

    def test_list_tasks(self) -> None:
        result = self._task("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Available tasks:", result.stdout)
        self.assertIn("hello", result.stdout)
        self.assertIn("described  # a described task", result.stdout)

    def test_run_string_task(self) -> None:
        result = self._task("hello")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "hello-from-task")

    def test_run_mapping_task_and_extra_arguments(self) -> None:
        result = self._task("described", "extra")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "described-task extra")

    def test_exit_status_is_propagated(self) -> None:
        result = self._task("fail")
        self.assertEqual(result.returncode, 7)

    def test_unknown_task(self) -> None:
        result = self._task("missing")
        self.assertEqual(result.returncode, 1)
        self.assertIn("unknown task 'missing'", result.stderr)

    def test_no_project_yml(self) -> None:
        empty = Path(self._tmp.name) / "empty"
        empty.mkdir()
        result = run_cli("task", "hello", cwd=empty)
        self.assertEqual(result.returncode, 1)
        self.assertIn("no project config found", result.stderr)


if __name__ == "__main__":
    unittest.main()

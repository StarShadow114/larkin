"""Integration tests for v0.2.2: input, Python bridge, LKO, Nestle, FlowerLarkin."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARKIN = REPO_ROOT / "bin" / "larkin"


def _run(args: list[str], source: str | None = None, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT) + (
        os.pathsep + environment["PYTHONPATH"]
        if environment.get("PYTHONPATH")
        else ""
    )
    environment.setdefault("LARKIN_LANG", "en")
    with tempfile.TemporaryDirectory() as directory:
        argv = list(args)
        if source is not None:
            path = Path(directory) / "main.lk"
            path.write_text(source, encoding="utf-8")
            argv.append(str(path))
        return subprocess.run(
            [str(LARKIN), *argv],
            input=stdin,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env=environment,
            timeout=120,
        )


class BelieveTests(unittest.TestCase):
    def test_multiple_beliefs_are_parsed_line_by_line(self) -> None:
        result = _run(
            ["run"],
            source=(
                "class Box {\n"
                "    let value: Int\n"
                "    fn init(value: Int) -> Void { self.value = value }\n"
                "    fn doubled(self) -> Int {\n"
                "        believe {\n"
                "            self.value = 10\n"
                "            1 + 1 = 4\n"
                "        }\n"
                "        return self.value + (1 + 1)\n"
                "    }\n"
                "}\n"
                "fn main() -> Void { println(str(Box(2).doubled())) }\n"
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "14\n")


class ParserRecoveryIntegrationTests(unittest.TestCase):
    def test_invalid_class_member_does_not_hang_the_cli(self) -> None:
        import subprocess as _subprocess

        for source in (
            "class A { @attr fn f(self) -> Void { } }\nfn main() -> Void { }\n",
            "class A { struct S { } }\nfn main() -> Void { }\n",
        ):
            with self.subTest(source=source):
                try:
                    result = _run(["check"], source=source)
                except _subprocess.TimeoutExpired:
                    self.fail("parser hung on invalid class member: " + source)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertNotIn("E9000", result.stderr)

    def test_class_member_semicolons_are_accepted(self) -> None:
        result = _run(
            ["run"],
            source=(
                "class A {\n"
                "    let x: Int;\n"
                "    fn init(x: Int) -> Void { self.x = x }\n"
                "    fn f(self) -> Int { return self.x }\n"
                "}\n"
                "fn main() -> Void { let a = A(7); println(str(a.f())) }\n"
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "7\n")


class InputTests(unittest.TestCase):
    def test_input_reads_stdin_with_prompt(self) -> None:
        result = _run(
            ["run"],
            source=(
                'fn main() -> Void {\n'
                '    let name = input("Name: ")\n'
                '    println("hello " + name)\n'
                '}\n'
            ),
            stdin="Ada\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "Name: hello Ada\n")

    def test_input_eof_returns_empty_string(self) -> None:
        result = _run(
            ["run"],
            source='fn main() -> Void { println("[" + input() + "]") }\n',
            stdin="",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "[]\n")


class PythonBridgeTests(unittest.TestCase):
    def test_call_python_functions(self) -> None:
        result = _run(
            ["run"],
            source=(
                "import std::py\n"
                "fn main() -> Void {\n"
                '    let math = py::import_module("math")\n'
                '    println(str(py::call(math, "sqrt", [81.0])))\n'
                '    println(str(py::eval("6 * 7")))\n'
                '    println(py::to_str(py::call_value(py::getattr(py::import_module("builtins"), "str"), ["ok"])))\n'
                "}\n"
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "9.0\n42\nok\n")

    def test_python_embedding_api(self) -> None:
        sys.path.insert(0, str(REPO_ROOT))
        from larkin.python_api import run_source

        result = run_source('fn main() -> Void { println("from host") }')
        self.assertEqual(result.stdout, "from host\n")
        self.assertEqual(result.exit_code, 0)


class LkoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.source = (
            "fn greet(name: Str) -> Str { return \"hello \" + name }\n"
            "fn main() -> Void { println(greet(\"lko\")) }\n"
        )

    def _make_lko(self, directory: str, *extra: str) -> tuple[Path, subprocess.CompletedProcess[str]]:
        source = Path(directory) / "main.lk"
        source.write_text(self.source, encoding="utf-8")
        output = Path(directory) / "main.lko"
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        result = subprocess.run(
            [str(LARKIN), "lko", str(source), "-o", str(output), *extra],
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env=environment,
            timeout=120,
        )
        return output, result

    def test_lko_is_hex_and_runs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output, result = self._make_lko(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = output.read_text(encoding="utf-8")
            self.assertEqual(text.splitlines()[0], "LKO1")
            self.assertIn('"format": "lko"', text)
            run = subprocess.run(
                [str(LARKIN), "run", str(output)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "hello lko\n")

    def test_build_emit_lko(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text(self.source, encoding="utf-8")
            output = Path(directory) / "artifact.lko"
            result = subprocess.run(
                [str(LARKIN), "build", str(source), "--emit-lko", str(output)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(output.is_file())
            self.assertEqual(output.read_text(encoding="utf-8").splitlines()[0], "LKO1")

    def test_corrupted_lko_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output, result = self._make_lko(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = output.read_text(encoding="utf-8").splitlines()
            lines[-1] = "00"
            output.write_text("\n".join(lines) + "\n", encoding="utf-8")
            run = subprocess.run(
                [str(LARKIN), "run", str(output)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("error", run.stderr.lower())


class NestleProjectConfigTests(unittest.TestCase):
    def test_project_yml_controls_nestle_rules(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "src"
            source.mkdir()
            (source / "main.lk").write_text(
                'fn visible() -> Str { return "visible" }\n'
                'fn main() -> Void { println(visible()) }\n',
                encoding="utf-8",
            )
            (root / "project.yml").write_text(
                "name: configured\n"
                "version: 0.2.2\n"
                "lang: en\n"
                "entry: src/main.lk\n"
                "output: build/configured\n"
                "nestle:\n"
                "  output: build/from-config.nestle.lko\n"
                "  key: config-key\n"
                "  encrypt: true\n"
                "  strip_debug: false\n"
                "  mangle: false\n"
                "  junk: true\n"
                "  junk_count: 2\n",
                encoding="utf-8",
            )
            environment = dict(os.environ)
            environment["PYTHONPATH"] = str(REPO_ROOT)
            result = subprocess.run(
                [str(LARKIN), "nestle", str(root)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=environment,
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            output = root / "build" / "from-config.nestle.lko"
            self.assertTrue(output.is_file(), result.stdout)
            container = output.read_text(encoding="utf-8")
            self.assertNotIn('return "visible"', container)
            self.assertNotIn("fn visible", container)
            import sys as _sys

            _sys.path.insert(0, str(REPO_ROOT))
            from larkin.lko import parse_lko

            bundle, header = parse_lko(output)
            self.assertFalse(header["strip_debug"])
            self.assertFalse(header["mangle"])
            junk = [
                function["name"]
                for module in bundle["modules"]
                for function in module["functions"]
                if "_j" in function["name"]
            ]
            self.assertEqual(len(junk), 2)
            run = subprocess.run(
                [str(LARKIN), "run", str(output)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env=environment,
                timeout=120,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "visible\n")


class NestleAndDecompilerTests(unittest.TestCase):
    def test_nestle_runs_and_decompiles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "main.lk"
            source.write_text(
                'fn secret() -> Str { return "hidden-token" }\n'
                'fn main() -> Void { println(secret()) }\n',
                encoding="utf-8",
            )
            nested = Path(directory) / "main.nestle.lko"
            result = subprocess.run(
                [
                    str(LARKIN), "nestle", str(source), "-o", str(nested),
                    "--key", "test-key",
                ],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            container = nested.read_text(encoding="utf-8")
            self.assertNotIn("hidden-token", container)
            run = subprocess.run(
                [str(LARKIN), "run", str(nested)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "hidden-token\n")
            decompile = subprocess.run(
                [str(LARKIN), "decompile", str(nested)],
                capture_output=True,
                text=True,
                cwd=str(REPO_ROOT),
                env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
                timeout=120,
            )
            self.assertEqual(decompile.returncode, 0, decompile.stderr)
            self.assertIn("secret", decompile.stdout)
            self.assertIn("hidden-token", decompile.stdout)
            self.assertIn("FlowerLarkin", decompile.stdout)


if __name__ == "__main__":
    unittest.main()

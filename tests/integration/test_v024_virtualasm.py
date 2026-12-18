"""End-to-end tests for VirtualASM (Larkin 0.2.4-PreRelease1).

The real package under ``libraries/VirtualASM`` (lmm package ``vas``, display
name VirtualASM) is packed into a ``.lm`` archive, published to a temporary
local registry and installed into throw-away consumer projects (via
``larkin lmm`` and via auto-install during ``larkin run``).  Consumer programs
``import vas`` and exercise the public ``vas::`` API (assemble, disassemble,
load/run/exec/step, export + CALL_LK, errors).  The local registry is deleted
before the offline-reuse check, so the suite needs no network access at all.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from larkin import lmm
from larkin.diag import DiagnosticBag
from tests.integration import util

LIBRARY_ROOT = util.REPO_ROOT / "libraries" / "VirtualASM"

ARCHIVE_FILES = ["LICENSE", "README.md", "docs/ASM-PRIMER.md", "src/mod.lk"]

SIMPLE_MAIN = (
    "import vas\n"
    "\n"
    "fn main() -> Void {\n"
    '    let result = vas::exec("MOVI r0, 6\\nMOVI r1, 7\\nMUL r2, r0, r1\\nHALT\\n")\n'
    '    println("halted=" + str(result.halted))\n'
    '    println("r2=" + str(vas::reg_read(2)))\n'
    "}\n"
)


class VirtualAsmIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.registry = self.base / "registry"
        self.archive = self.base / "dist" / "vas-1.0.0.lm"
        self.env = util.cli_environment()
        for key in list(self.env):
            if key.startswith("LMM_"):
                self.env.pop(key)
        self._build_registry()

    # -- helpers -------------------------------------------------------
    def _build_registry(self) -> None:
        self.archive.parent.mkdir(parents=True, exist_ok=True)
        bag = DiagnosticBag()
        packed = lmm.pack_project(LIBRARY_ROOT, self.archive, bag=bag)
        self.assertIsNotNone(packed, [d.message for d in bag.diagnostics])
        published = lmm.publish_package(packed, str(self.registry), bag=bag)
        self.assertIsNotNone(published, [d.message for d in bag.diagnostics])
        self.assertFalse(bag.has_errors, [d.message for d in bag.diagnostics])

    def _run_larkin(self, *args: str, cwd: Path | str | None = None, timeout: int = 180):
        return subprocess.run(
            [str(util.LARKIN), *args],
            cwd=str(cwd if cwd is not None else util.REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=self.env,
        )

    def _consumer_project(
        self,
        name: str,
        main: str,
        *,
        packages=None,
        registry=None,
    ) -> Path:
        root = self.base / name
        extra = ""
        if packages:
            extra += "packages:\n"
            for dep_name in sorted(packages):
                extra += f"  {dep_name}: {json.dumps(packages[dep_name])}\n"
        else:
            extra += "packages: {}\n"
        if registry is not None:
            extra += "lmm:\n"
            extra += f"  registry: {json.dumps(str(registry))}\n"
        config_text = util.make_project_yml(name="consumer", extra=extra)
        util.write_project(root, main, name="consumer", project_yml_text=config_text)
        return root

    def _run_consumer(self, name: str, main: str):
        consumer = self._consumer_project(
            name, main, packages={"vas": "1.0.0"}, registry=self.registry
        )
        result = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(result.returncode, 0, result.stderr)
        return consumer, result

    # -- package archive, install and docs -----------------------------
    def test_package_archive_layout_and_docs(self) -> None:
        manifest = lmm.read_package_manifest(self.archive)
        self.assertEqual(manifest["format"], "larkin-lm")
        self.assertEqual(manifest["format_version"], 1)
        self.assertEqual(manifest["name"], "vas")
        self.assertEqual(manifest["version"], "1.0.0")
        self.assertIn("VirtualASM", manifest["description"])
        self.assertIn("FakeOS", manifest["description"])
        self.assertEqual(manifest["authors"], ["Larkin Contributors"])
        self.assertTrue(manifest["larkin"].startswith("0.2.4"))
        self.assertEqual(manifest["dependencies"], {})
        self.assertEqual(manifest["files"], ARCHIVE_FILES)

        with zipfile.ZipFile(self.archive) as archive:
            names = sorted(archive.namelist())
            self.assertEqual(
                names,
                [
                    "LICENSE",
                    "README.md",
                    "docs/ASM-PRIMER.md",
                    "larkin-package.json",
                    "src/mod.lk",
                ],
            )
            readme = archive.read("README.md").decode("utf-8")
            primer = archive.read("docs/ASM-PRIMER.md").decode("utf-8")
            module_source = archive.read("src/mod.lk").decode("utf-8")

        # README documents purpose, install, API, instructions, interrupts,
        # errors, thread safety and the FakeOS pattern.
        readme_flat = " ".join(readme.split())
        self.assertIn("larkin lmm add vas@1.0.0", readme)
        self.assertIn("not a general-purpose programming interface", readme_flat)
        self.assertIn("no sandbox isolation guarantee", readme_flat)
        self.assertIn("CALL_LK", readme)
        self.assertIn("vas::runvasfile", readme)
        self.assertIn("VASM210", readme)
        self.assertIn("VASM212", readme)
        self.assertIn("65536", readme)
        self.assertIn("1,000,000", readme)
        self.assertIn("docs/ASM-PRIMER.md", readme)
        self.assertIn("不是线程安全的", readme)

        # The Chinese ASM crash course is packed and non-trivial.
        self.assertIn("VirtualASM", primer)
        self.assertIn("CALL_LK", primer)
        self.assertIn("INT", primer)
        self.assertIn("IRET", primer)
        self.assertIn("VASM", primer)
        self.assertGreater(len(primer), 4000)

        # src/mod.lk is the public `vas` module (wraps _vas_* builtins and
        # must not import itself).
        self.assertNotIn("import vas", module_source)
        self.assertIn("import std::io", module_source)
        self.assertIn("_vas_assemble", module_source)
        self.assertIn("export class Program", module_source)
        self.assertIn("export class StepResult", module_source)
        for marker in (
            "export fn assemble(",
            "export fn disassemble(",
            "export fn load(",
            "export fn run(",
            "export fn exec(",
            "export fn runvasfile(",
            "export fn step(",
            "export fn resume(",
            "export fn inject_interrupt(",
            "export fn set_interrupt_handler(",
            "export fn export(",
            "export fn call_larkin(",
            "export fn set_sp(",
            "export fn get_sp(",
            "export fn set_pc(",
            "export fn get_pc(",
            "export fn set_privileged(",
            "export fn is_privileged(",
            "export fn halt(",
            "export fn mem_read(",
            "export fn mem_write(",
            "export fn reg_read(",
            "export fn reg_write(",
            "export fn configure(",
            "export fn memory_size(",
            "export fn register_count(",
            "export fn step_limit(",
        ):
            self.assertIn(marker, module_source)

    def test_larkin_lmm_install_extracts_vas_and_docs(self) -> None:
        consumer = self._consumer_project(
            "consumer_install",
            SIMPLE_MAIN,
            packages={"vas": "1.0.0"},
            registry=self.registry,
        )
        installed = self._run_larkin("lmm", "install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("installed vas 1.0.0", installed.stdout)

        venv = consumer / ".larkin-venv"
        package_dir = venv / "packages" / "vas"
        self.assertTrue((package_dir / "larkin-package.json").is_file())
        self.assertTrue((package_dir / "src" / "mod.lk").is_file())
        self.assertTrue((package_dir / "README.md").is_file())
        self.assertTrue((package_dir / "docs" / "ASM-PRIMER.md").is_file())
        self.assertEqual(
            (package_dir / "docs" / "ASM-PRIMER.md").read_text(encoding="utf-8"),
            (LIBRARY_ROOT / "docs" / "ASM-PRIMER.md").read_text(encoding="utf-8"),
        )
        database = json.loads((venv / "packages.json").read_text(encoding="utf-8"))
        self.assertEqual(database["format"], lmm.VENV_FORMAT)
        self.assertEqual(database["packages"]["vas"]["version"], "1.0.0")

        listed = self._run_larkin("lmm", "list", "-C", str(consumer))
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("vas 1.0.0", listed.stdout)

        ran = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "halted=true\nr2=42\n")

    def test_auto_install_then_offline_run(self) -> None:
        consumer = self._consumer_project(
            "consumer_auto",
            SIMPLE_MAIN,
            packages={"vas": "1.0.0"},
            registry=self.registry,
        )
        self.assertFalse((consumer / ".larkin-venv").exists())
        first = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, "halted=true\nr2=42\n")
        self.assertTrue(
            (
                consumer
                / ".larkin-venv"
                / "packages"
                / "vas"
                / "docs"
                / "ASM-PRIMER.md"
            ).is_file()
        )
        self.assertFalse((consumer / ".larkin-venv" / "lock").exists())

        # An up-to-date environment must not need the registry.
        shutil.rmtree(self.registry)
        second = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, "halted=true\nr2=42\n")

    def test_add_remove_via_larkin_lmm(self) -> None:
        consumer = self._consumer_project(
            "consumer_add", SIMPLE_MAIN, packages=None, registry=None
        )
        added = self._run_larkin(
            "lmm",
            "add",
            "vas@1.0.0",
            "--registry",
            str(self.registry),
            "-C",
            str(consumer),
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("added vas 1.0.0", added.stdout)
        self.assertIn("installed vas 1.0.0", added.stdout)
        config_text = (consumer / "project.yml").read_text(encoding="utf-8")
        self.assertIn('version: "1.0.0"', config_text)
        self.assertIn(str(self.registry), config_text)

        ran = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout, "halted=true\nr2=42\n")

        removed = self._run_larkin("lmm", "remove", "vas", "-C", str(consumer))
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertIn("removed vas", removed.stdout)
        self.assertFalse((consumer / ".larkin-venv" / "packages" / "vas").exists())
        listed = self._run_larkin("lmm", "list", "-C", str(consumer))
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("no packages installed", listed.stdout)

    # -- Larkin `vas::` API end to end ---------------------------------
    def test_runvasfile_assembles_and_runs_a_vas_file(self) -> None:
        boot_source = "MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n"
        main = (
            "import std::io\n"
            "import vas\n"
            "\n"
            "fn main() -> Void {\n"
            '    let result = vas::runvasfile("boot.vas")\n'
            '    println("file: halted=" + str(result.halted) + " steps=" + str(result.steps))\n'
            '    println("file: r2=" + str(vas::reg_read(2)))\n'
            '    let equivalent = vas::exec(io::read_file("boot.vas"))\n'
            '    println("exec: halted=" + str(equivalent.halted) + " steps=" + str(equivalent.steps))\n'
            '    println("exec: r2=" + str(vas::reg_read(2)))\n'
            "}\n"
        )
        consumer = self._consumer_project(
            "consumer_runvasfile",
            main,
            packages={"vas": "1.0.0"},
            registry=self.registry,
        )
        (consumer / "boot.vas").write_text(boot_source, encoding="utf-8")
        result = self._run_larkin("run", ".", cwd=consumer)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "file: halted=true steps=4\n"
            "file: r2=42\n"
            "exec: halted=true steps=4\n"
            "exec: r2=42\n",
        )

    def test_fakeos_boot_kernel_pattern_and_error_catch(self) -> None:
        main = (
            "import vas\n"
            "\n"
            "export fn kernel_main() -> Void {\n"
            "    let arg = vas::reg_read(0)\n"
            "    let mail = vas::mem_read(0x20)\n"
            '    println("kernel: arg=" + str(arg) + " mail=" + str(mail))\n'
            "    vas::halt()\n"
            "}\n"
            "\n"
            "fn main() -> Void {\n"
            '    vas::export("kernel_main", kernel_main)\n'
            '    let boot = "MOVI r0, 7\\nMOVI r1, 0x20\\nMOVI r2, 123\\nSTORE [r1], r2\\nSET_SP 0x100\\nPRIV_ON\\nCALL_LK kernel_main\\nHALT\\n"\n'
            "    let program = vas::assemble(boot)\n"
            '    println("boot_ops=" + str(len(program.ops)))\n'
            "    let result = vas::run(program)\n"
            '    println("halted=" + str(result.halted))\n'
            "    try {\n"
            '        let bad = vas::assemble("MOVI r0, 1\\nFROB\\nHALT\\n")\n'
            '        println("unexpected size=" + str(bad.size))\n'
            '    } except CustomError(E, "VASM102") as err {\n'
            '        println("caught=" + str(err.code))\n'
            '        println("msg=" + err.message)\n'
            "    }\n"
            "    try {\n"
            '        let r = vas::exec("MOVI r0, 1\\nMOVI r1, 0\\nDIV r2, r0, r1\\nHALT\\n")\n'
            '        println("unexpected halted=" + str(r.halted))\n'
            '    } except CustomError(E, "VASM202") as err {\n'
            '        println("runtime=" + str(err.code))\n'
            '        println("rmsg=" + err.message)\n'
            "    }\n"
            "}\n"
        )
        _consumer, result = self._run_consumer("consumer_fakeos", main)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "boot_ops=8")
        self.assertEqual(lines[1], "kernel: arg=7 mail=123")
        self.assertEqual(lines[2], "halted=true")
        self.assertEqual(lines[3], "caught=VASM102")
        self.assertTrue(
            lines[4].startswith("msg=line 2:"),
            f"expected 'msg=line 2:...', got {lines[4]!r}",
        )
        self.assertEqual(lines[5], "runtime=VASM202")
        self.assertTrue(
            lines[6].startswith("rmsg=line 3:"),
            f"expected 'rmsg=line 3:...', got {lines[6]!r}",
        )
        self.assertEqual(len(lines), 7)

    def test_step_disassemble_and_program_fields(self) -> None:
        main = (
            "import vas\n"
            "\n"
            "fn main() -> Void {\n"
            '    let program = vas::assemble("MOVI r0, 6\\nMOVI r1, 7\\nMUL r2, r0, r1\\nHALT\\n")\n'
            '    println("size=" + str(program.size))\n'
            '    println("op2=" + program.ops[2])\n'
            "    let text = vas::disassemble(program)\n"
            '    println("disasm_ok=" + str(text == "MOVI r0, 6\\nMOVI r1, 7\\nMUL r2, r0, r1\\nHALT"))\n'
            "    vas::load(program)\n"
            "    let s1 = vas::step()\n"
            '    println("1: pc=" + str(s1.pc) + " steps=" + str(s1.steps) + " r0=" + str(vas::reg_read(0)))\n'
            "    vas::step()\n"
            "    vas::step()\n"
            '    println("3: r2=" + str(vas::reg_read(2)))\n'
            "    let s4 = vas::step()\n"
            '    println("4: halted=" + str(s4.halted) + " steps=" + str(s4.steps) + " pc=" + str(s4.pc))\n'
            "}\n"
        )
        _consumer, result = self._run_consumer("consumer_step", main)
        self.assertEqual(
            result.stdout,
            "size=4\n"
            "op2=MUL\n"
            "disasm_ok=true\n"
            "1: pc=1 steps=1 r0=6\n"
            "3: r2=42\n"
            "4: halted=true steps=4 pc=4\n",
        )

    def test_memory_and_register_primitives(self) -> None:
        main = (
            "import vas\n"
            "\n"
            "fn main() -> Void {\n"
            '    let result = vas::exec("MOVI r0, 42\\nMOVI r1, 0x20\\nSTORE [r1], r0\\nLOAD r2, [r1]\\nADD r3, r2, r2\\nHALT\\n")\n'
            '    println("halted=" + str(result.halted) + " steps=" + str(result.steps))\n'
            '    println("mem20=" + str(vas::mem_read(0x20)))\n'
            '    println("r2=" + str(vas::reg_read(2)) + " r3=" + str(vas::reg_read(3)))\n'
            "    vas::mem_write(0x21, -7)\n"
            '    println("mem21=" + str(vas::mem_read(0x21)))\n'
            "    vas::reg_write(4, 99)\n"
            '    println("r4=" + str(vas::reg_read(4)))\n'
            "}\n"
        )
        _consumer, result = self._run_consumer("consumer_mem", main)
        self.assertEqual(
            result.stdout,
            "halted=true steps=6\nmem20=42\nr2=42 r3=84\nmem21=-7\nr4=99\n",
        )

    # -- Python `larkin.vas` engine smoke test (demo path) -------------
    def test_python_engine_demo_path(self) -> None:
        from larkin.vas import VasError, VM, assemble, disassemble

        source = "MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n"
        program = assemble(source)
        self.assertEqual(program.size, 4)
        self.assertEqual(program.ops, ["MOVI", "MOVI", "MUL", "HALT"])
        self.assertEqual(disassemble(program), source.rstrip("\n"))

        vm = VM()
        self.assertEqual(len(vm.memory), 65536)
        self.assertEqual(len(vm.registers), 16)
        result = vm.run(program)
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 4)
        self.assertEqual(vm.reg_read(2), 42)
        self.assertEqual(vm.mem_read(0x20), 0)

        # FakeOS-style CALL_LK callback registered from Python: an int return
        # value is written to r0.
        calls = []

        def kernel_tick():
            calls.append(1)
            return 5

        vm2 = VM()
        vm2.export("kernel_tick", kernel_tick)
        result2 = vm2.run(assemble("MOVI r0, 1\nCALL_LK kernel_tick\nHALT\n"))
        self.assertTrue(result2.halted)
        self.assertEqual(calls, [1])
        self.assertEqual(vm2.reg_read(0), 5)

        # Errors carry VASM codes and a stable "line N: " prefix.
        with self.assertRaises(VasError) as caught:
            assemble("MOVI r0, 1\nFROB\nHALT\n")
        self.assertEqual(caught.exception.code, "VASM102")
        self.assertEqual(caught.exception.line, 2)
        self.assertTrue(str(caught.exception).startswith("line 2: "))
        with self.assertRaises(VasError) as runtime:
            VM().run(assemble("MOVI r0, 1\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n"))
        self.assertEqual(runtime.exception.code, "VASM202")
        self.assertEqual(runtime.exception.line, 3)
        self.assertTrue(str(runtime.exception).startswith("line 3: "))


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()

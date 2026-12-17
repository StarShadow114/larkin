"""Tests for the embedded compiler payload used by the ELF launchers."""

from __future__ import annotations

import importlib.util
import io
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "tools" / "build-compiler-elf.py"


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_compiler_elf", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class CompilerElfPayloadTests(unittest.TestCase):
    def test_payload_contains_compiler_stdlib_and_messages(self) -> None:
        builder = _load_builder()
        payload = builder.build_payload()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            names = set(archive.namelist())
            self.assertIn("__main__.py", names)
            for required in (
                "larkin/cli.py",
                "larkin/langdebug.py",
                "larkin/build.py",
                "stdlib/std/io.lk",
                "stdlib/std/thread.lk",
                "messages/en.yml",
                "messages/zh.yml",
                "larkin/VERSION",
            ):
                self.assertIn(required, names)
            bootstrap = archive.read("__main__.py").decode("utf-8")
            self.assertIn("LARKIN_ELF_CACHE", bootstrap)
            self.assertIn("larkin.cli", bootstrap)
            self.assertIn("larkin.cli import main", bootstrap)

    def test_payload_is_deterministic(self) -> None:
        builder = _load_builder()
        self.assertEqual(builder.build_payload(), builder.build_payload())

    def test_four_targets_are_configured(self) -> None:
        builder = _load_builder()
        self.assertEqual(set(builder.ARCHES), {"arm64", "arm32", "amd64", "i386"})


class CompilerElfLauncherTests(unittest.TestCase):
    """Compile the launcher for the host and run it with real Python."""

    @staticmethod
    def _host_arch() -> str | None:
        machine = platform.machine().lower()
        if machine in ("aarch64", "arm64"):
            return "arm64"
        if machine in ("x86_64", "amd64"):
            return "amd64"
        if machine in ("i686", "i386", "x86"):
            return "i386"
        if machine.startswith("armv7") or machine == "armv8l":
            return "arm32"
        return None

    def test_launcher_exits_cleanly_with_python_override(self) -> None:
        arch = self._host_arch()
        compiler = shutil.which("gcc")
        if arch is None or compiler is None:
            self.skipTest("host compiler or supported architecture unavailable")
        builder = _load_builder()
        with tempfile.TemporaryDirectory(prefix="larkin-elf-test-") as tmp:
            root = Path(tmp)
            output = root / "larkin"
            builder.build_elf(
                arch, builder.build_payload(), output, compiler, static=False
            )
            base_env = dict(os.environ)
            base_env["TMPDIR"] = tmp
            base_env["LARKIN_ELF_CACHE"] = str(root / "cache")
            base_env.pop("LARKIN_PYTHON", None)
            for override in (sys.executable, "python3"):
                with self.subTest(override=override):
                    env = dict(base_env, LARKIN_PYTHON=override)
                    if override == "python3" and shutil.which("python3") is None:
                        continue
                    result = subprocess.run(
                        [str(output), "--version"],
                        capture_output=True,
                        text=True,
                        env=env,
                        timeout=60,
                    )
                    self.assertEqual(
                        result.returncode,
                        0,
                        f"stderr: {result.stderr}",
                    )
                    self.assertIn("larkin", result.stdout)
                    self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()

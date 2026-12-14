"""Tests for the embedded compiler payload used by the ELF launchers."""

from __future__ import annotations

import importlib.util
import io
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


if __name__ == "__main__":
    unittest.main()

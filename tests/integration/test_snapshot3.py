"""End-to-end tests for 0.2.5-Snapshot3.

Drives the real CLI for `std::zip`, the `larkin doc` subcommand and the
`LARKIN_ROOT` / `LARKIN_PROJECT` environment-selected locations from a
different working directory. No network access and no third-party packages.
"""

from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tests.integration import util

ZIP_MAIN = '''import std::zip
import std::base64

fn main() -> Void {
    let path = "__PATH__"
    zip::write(path, "hello.txt", "hello, larkin")
    zip::write(path, "nested/data.txt", "nested value")
    zip::write_b64(path, "bin.dat", base64::encode("bytes!"))
    println("has=" + str(zip::has(path, "hello.txt")))
    println("read=" + zip::read(path, "nested/data.txt"))
    println("b64=" + zip::read_b64(path, "bin.dat"))
    let names = zip::entries(path)
    println("count=" + str(len(names)))
    println("first=" + names[0])
    let out = zip::extract(path, "__OUT__")
    println("extracted=" + str(len(out)))
}
'''

EXPECTED = "has=true\nread=nested value\nb64=Ynl0ZXMh\ncount=3\nfirst=hello.txt\nextracted=3\n"


def _project(root: Path, main: str) -> None:
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "project.yml").write_text(
        f'name: probe\nversion: "0.1.0"\nlang: en\nentry: src/main.lk\npackages: {{}}\n',
        encoding="utf-8",
    )
    (root / "src" / "main.lk").write_text(main, encoding="utf-8")


class Snapshot3IntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)

    def test_std_zip_end_to_end(self) -> None:
        root = self.base / "zipproj"
        archive = self.base / "out.zip"
        extracted = self.base / "extracted"
        _project(root, ZIP_MAIN.replace("__PATH__", str(archive)).replace("__OUT__", str(extracted)))
        result = util.run_cli("run", str(root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)
        with zipfile.ZipFile(archive) as handle:
            self.assertEqual(sorted(handle.namelist()),
                             ["bin.dat", "hello.txt", "nested/data.txt"])
            self.assertEqual(handle.read("nested/data.txt"), b"nested value")
        self.assertEqual((extracted / "hello.txt").read_text(encoding="utf-8"),
                         "hello, larkin")
        self.assertEqual((extracted / "bin.dat").read_bytes(), b"bytes!")

    def test_larkin_project_from_any_working_directory(self) -> None:
        root = self.base / "envproj"
        _project(root, 'fn main() -> Void { println("from env") }\n')
        # cwd is deliberately outside the project (the temp parent).
        env = {"LARKIN_PROJECT": str(root)}
        check = util.run_cli("check", cwd=self.base, extra_env=env)
        self.assertEqual(check.returncode, 0, check.stderr)
        run = util.run_cli("run", cwd=self.base, extra_env=env)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout, "from env\n")
        config = util.run_cli("config", "--check", cwd=self.base, extra_env=env)
        self.assertEqual(config.returncode, 0, config.stderr)
        self.assertIn("config ok: probe", config.stdout)
        # An explicit path always wins over LARKIN_PROJECT.
        other = self.base / "other"
        _project(other, 'fn main() -> Void { println("explicit") }\n')
        explicit = util.run_cli("run", str(other), cwd=self.base, extra_env=env)
        self.assertEqual(explicit.returncode, 0, explicit.stderr)
        self.assertEqual(explicit.stdout, "explicit\n")

    def test_larkin_root_selects_the_toolchain(self) -> None:
        root = self.base / "rootproj"
        _project(root, 'fn main() -> Void { println("toolchain env") }\n')
        env = {"LARKIN_ROOT": str(util.REPO_ROOT)}
        result = util.run_cli("run", str(root), cwd=self.base, extra_env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "toolchain env\n")

    def test_larkin_doc_end_to_end(self) -> None:
        root = self.base / "docproj"
        _project(root, 'fn main() -> Void {}\n')
        env = {"LARKIN_PROJECT": str(root)}
        # --check reports the plan without creating docs/.
        plan = util.run_cli("doc", "--check", "--json", cwd=self.base,
                            extra_env=env)
        self.assertEqual(plan.returncode, 0, plan.stderr)
        items = json.loads(plan.stdout)
        self.assertEqual([item["link"] for item in items], ["docs/larkin-docs"])
        self.assertFalse((root / "docs").exists())

        applied = util.run_cli("doc", cwd=self.base, extra_env=env)
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertIn("linked: docs/larkin-docs", applied.stdout)
        docs_link = root / "docs" / "larkin-docs"
        self.assertTrue(docs_link.is_symlink())
        self.assertTrue((docs_link / "en" / "stdlib.md").is_file())

        again = util.run_cli("doc", cwd=self.base, extra_env=env)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("unchanged: docs/larkin-docs", again.stdout)

        # Installed-package docs are linked under larkin-mod-docs/<name>.
        venv = root / ".larkin-venv"
        package = venv / "packages" / "vas"
        (package / "src").mkdir(parents=True)
        (package / "src" / "mod.lk").write_text("export fn x() -> Void {}\n",
                                                encoding="utf-8")
        (package / "README.md").write_text("# vas\n", encoding="utf-8")
        (venv / "packages.json").write_text(json.dumps({
            "format": "larkin-venv", "format_version": 1,
            "packages": {"vas": {"version": "1.0.1", "dependencies": {}}},
        }), encoding="utf-8")
        with_pkg = util.run_cli("doc", "--json", cwd=self.base, extra_env=env)
        self.assertEqual(with_pkg.returncode, 0, with_pkg.stderr)
        names = [item["link"] for item in json.loads(with_pkg.stdout)]
        self.assertIn("docs/larkin-mod-docs/vas", names)
        self.assertTrue((root / "docs" / "larkin-mod-docs" / "vas" /
                         "README.md").is_file())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

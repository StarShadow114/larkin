"""End-to-end tests for v0.2.4-PreRelease1: the lmm package manager.

Every test drives the real launchers (``bin/larkin lmm`` and ``bin/lmm``) as
subprocesses against throw-away projects and a *local* registry directory
created by ``lmm pack`` / ``lmm publish``.  No network access is used.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.integration import util

#: Repository `bin/lmm` launcher (running it through bash works even when the
#: executable bit has not been set in the working tree).
LMM = util.REPO_ROOT / "bin" / "lmm"


def run_lmm(
    *args: str,
    cwd: Path | str | None = None,
    extra_env=None,
    timeout: int = 120,
):
    """Run ``bin/lmm`` with ``args`` and capture output as text."""
    command = [str(LMM)]
    if not os.access(str(LMM), os.X_OK):
        command = ["bash", str(LMM)]
    return subprocess.run(
        [*command, *args],
        cwd=str(cwd if cwd is not None else util.REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=util.cli_environment(extra_env),
    )


def _package_project(
    base: Path,
    name: str,
    version: str,
    *,
    deps=None,
) -> Path:
    """Create a Larkin package project: ``src/mod.lk`` + ``src/helper.lk``."""
    root = base / f"pkg_{name}_{version}"
    lines = [
        f"name: {name}",
        f'version: "{version}"',
        f'description: "test package {name}"',
        "lang: en",
        "entry: src/mod.lk",
        f"output: build/{name}",
    ]
    if deps:
        lines.append("packages:")
        for dep_name in sorted(deps):
            lines.append(f"  {dep_name}: {json.dumps(deps[dep_name])}")
    mod_source = (
        f"import {name}::helper\n"
        "\n"
        "export fn greet() -> Str {\n"
        f'    "{name}:" + helper::label()\n'
        "}\n"
    )
    helper_source = 'export fn label() -> Str {\n    "helper-ok"\n}\n'
    util.write_files(
        root,
        {
            "project.yml": "\n".join(lines) + "\n",
            "src/mod.lk": mod_source,
            "src/helper.lk": helper_source,
            "README.md": f"# {name}\n",
        },
    )
    return root


CONSUMER_MAIN = (
    "import util\n"
    "\n"
    "fn main() -> Void {\n"
    "    println(util::greet())\n"
    "}\n"
)


def _consumer_project(
    base: Path,
    name: str,
    *,
    registry=None,
    packages=None,
    main: str = CONSUMER_MAIN,
) -> Path:
    root = base / name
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


class LmmIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.registry_dir = self.base / "registry"

    # -- helpers -------------------------------------------------------
    def _publish(self, project: Path) -> None:
        result = run_lmm(
            "publish", str(project), "--registry", str(self.registry_dir)
        )
        self.assertEqual(
            result.returncode,
            0,
            f"publish failed:\nstdout={result.stdout}\nstderr={result.stderr}",
        )
        self.assertIn("published", result.stdout)

    def _index(self) -> dict:
        path = self.registry_dir / "index.json"
        return json.loads(path.read_text(encoding="utf-8"))

    # -- tests ---------------------------------------------------------
    def test_pack_publish_install_and_run_with_larkin_lmm(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        # `larkin lmm pack` writes the default dist/<name>-<version>.lm.
        packed = util.run_cli("lmm", "pack", str(package))
        self.assertEqual(packed.returncode, 0, packed.stderr)
        self.assertIn("packed", packed.stdout)
        lm_file = package / "dist" / "util-1.0.0.lm"
        self.assertTrue(lm_file.is_file())

        published = util.run_cli(
            "lmm", "publish", str(package), "--registry", str(self.registry_dir)
        )
        self.assertEqual(published.returncode, 0, published.stderr)
        self.assertIn("published util@1.0.0", published.stdout)
        index = self._index()
        self.assertEqual(index["format"], "larkin-index")
        self.assertEqual(index["format_version"], 1)
        self.assertIn("util", index["packages"])
        self.assertIn("1.0.0", index["packages"]["util"]["versions"])

        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        installed = util.run_cli("lmm", "install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("installed util 1.0.0", installed.stdout)

        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)

    def test_bin_lmm_install_list_search_info_remove(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        pack = run_lmm("pack", str(package))
        self.assertEqual(pack.returncode, 0, pack.stderr)
        self.assertIn("packed", pack.stdout)
        self.assertTrue((package / "dist" / "util-1.0.0.lm").is_file())

        version = run_lmm("--version")
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertTrue(version.stdout.strip().startswith("lmm 0.2.5"))

        self._publish(package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("installed util 1.0.0", installed.stdout)

        listed = run_lmm("list", "-C", str(consumer))
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("util 1.0.0", listed.stdout)

        searched = run_lmm("search", "ut", "-C", str(consumer))
        self.assertEqual(searched.returncode, 0, searched.stderr)
        self.assertIn("util 1.0.0", searched.stdout)

        info_result = run_lmm("info", "util", "-C", str(consumer))
        self.assertEqual(info_result.returncode, 0, info_result.stderr)
        self.assertIn("name: util", info_result.stdout)
        self.assertIn("selected: 1.0.0", info_result.stdout)
        self.assertIn("latest: 1.0.0", info_result.stdout)

        # `larkin lmm` exposes the same commands.
        larkin_list = util.run_cli("lmm", "list", "-C", str(consumer))
        self.assertEqual(larkin_list.returncode, 0, larkin_list.stderr)
        self.assertIn("util 1.0.0", larkin_list.stdout)

        removed = run_lmm("remove", "util", "-C", str(consumer))
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertIn("removed util", removed.stdout)
        self.assertFalse(
            (consumer / ".larkin-venv" / "packages" / "util").exists()
        )
        empty = run_lmm("list", "-C", str(consumer))
        self.assertEqual(empty.returncode, 0, empty.stderr)
        self.assertIn("no packages installed", empty.stdout)

        missing = run_lmm("info", "missing", "-C", str(consumer))
        self.assertEqual(missing.returncode, 1)
        self.assertIn("E1201", missing.stderr)

    def test_auto_install_during_run(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        self._publish(package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        self.assertFalse((consumer / ".larkin-venv").exists())
        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)
        self.assertTrue(
            (consumer / ".larkin-venv" / "packages.json").is_file()
        )
        self.assertTrue(
            (
                consumer
                / ".larkin-venv"
                / "packages"
                / "util"
                / "larkin-package.json"
            ).is_file()
        )

    def test_venv_structure(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        self._publish(package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        venv = consumer / ".larkin-venv"
        package_dir = venv / "packages" / "util"
        self.assertTrue((package_dir / "larkin-package.json").is_file())
        self.assertTrue((package_dir / "src" / "mod.lk").is_file())
        self.assertTrue((package_dir / "src" / "helper.lk").is_file())
        self.assertTrue((package_dir / "README.md").is_file())

        database = json.loads(
            (venv / "packages.json").read_text(encoding="utf-8")
        )
        self.assertEqual(database["format"], "larkin-venv")
        self.assertEqual(database["format_version"], 1)
        record = database["packages"]["util"]
        self.assertEqual(record["version"], "1.0.0")
        self.assertEqual(record["source"], str(self.registry_dir))
        self.assertEqual(record["dependencies"], {})
        cached = venv / "cache" / "util-1.0.0.lm"
        self.assertTrue(cached.is_file())
        self.assertEqual(
            record["sha256"],
            hashlib.sha256(cached.read_bytes()).hexdigest(),
        )
        self.assertFalse((venv / "lock").exists())

    def test_multiple_versions_and_latest(self) -> None:
        package_one = _package_project(self.base, "util", "1.0.0")
        package_two = _package_project(self.base, "util", "2.0.0")
        self._publish(package_one)
        self._publish(package_two)
        self.assertEqual(
            sorted(self._index()["packages"]["util"]["versions"]),
            ["1.0.0", "2.0.0"],
        )
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "*"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("installed util 2.0.0", installed.stdout)
        listed = run_lmm("list", "-C", str(consumer))
        self.assertIn("util 2.0.0", listed.stdout)
        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)

    def test_transitive_dependencies_and_prune_on_remove(self) -> None:
        base_package = _package_project(self.base, "base", "1.0.0")
        app_package = _package_project(
            self.base, "util", "1.0.0", deps={"base": "1.0.0"}
        )
        self._publish(base_package)
        self._publish(app_package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        listed = run_lmm("list", "-C", str(consumer)).stdout
        self.assertIn("util 1.0.0", listed)
        self.assertIn("base 1.0.0", listed)
        venv = consumer / ".larkin-venv"
        self.assertTrue((venv / "packages" / "util").is_dir())
        self.assertTrue((venv / "packages" / "base").is_dir())

        removed = run_lmm("remove", "util", "-C", str(consumer))
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertFalse((venv / "packages" / "util").exists())
        self.assertFalse((venv / "packages" / "base").exists())
        database = json.loads((venv / "packages.json").read_text(encoding="utf-8"))
        self.assertEqual(database["packages"], {})

    def test_add_with_explicit_registry_and_auto_install(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        self._publish(package)
        consumer = _consumer_project(
            self.base, "consumer", registry=None, packages=None
        )
        added = run_lmm(
            "add",
            "util@1.0.0",
            "--registry",
            str(self.registry_dir),
            "-C",
            str(consumer),
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("added util 1.0.0", added.stdout)
        self.assertIn("installed util 1.0.0", added.stdout)
        config_text = (consumer / "project.yml").read_text(encoding="utf-8")
        self.assertIn(str(self.registry_dir), config_text)
        self.assertIn('version: "1.0.0"', config_text)

        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)

    def test_project_registry_setting_and_offline_rerun(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        self._publish(package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0"},
        )
        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)

        # With the environment installed, running again must not need the
        # registry at all.
        shutil.rmtree(self.registry_dir)
        rerun = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(rerun.returncode, 0, rerun.stderr)
        self.assertIn("util:helper-ok", rerun.stdout)

    def test_install_prunes_stale_packages(self) -> None:
        from larkin import lmm

        util_package = _package_project(self.base, "util", "1.0.0")
        extra_package = _package_project(self.base, "extra", "1.0.0")
        self._publish(util_package)
        self._publish(extra_package)
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"util": "1.0.0", "extra": "1.0.0"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        venv_packages = consumer / ".larkin-venv" / "packages"
        self.assertTrue((venv_packages / "util").is_dir())
        self.assertTrue((venv_packages / "extra").is_dir())

        # Remove `extra` from project.yml without touching the environment.
        config_path = consumer / "project.yml"
        new_text = lmm.edit_project_packages(
            config_path, {"util": ("1.0.0", None)}
        )
        config_path.write_text(new_text, encoding="utf-8")
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("pruned extra 1.0.0", installed.stdout)
        self.assertFalse((venv_packages / "extra").exists())
        self.assertTrue((venv_packages / "util").is_dir())
        ran = util.run_cli("run", ".", cwd=consumer)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn("util:helper-ok", ran.stdout)

    def test_publish_dry_run_to_github_registry_is_offline(self) -> None:
        package = _package_project(self.base, "util", "1.0.0")
        pack = run_lmm("pack", str(package))
        self.assertEqual(pack.returncode, 0, pack.stderr)
        lm_file = package / "dist" / "util-1.0.0.lm"
        result = run_lmm(
            "publish",
            "--file",
            str(lm_file),
            "--registry",
            "https://raw.githubusercontent.com/StarShadow114/larkin-packages/main",
            "--dry-run",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dry-run: would publish util@1.0.0", result.stdout)
        self.assertIn("StarShadow114/larkin-packages@main", result.stdout)

    def test_install_missing_package_reports_e1201(self) -> None:
        self.registry_dir.mkdir(parents=True, exist_ok=True)
        (self.registry_dir / "index.json").write_text(
            json.dumps(
                {
                    "format": "larkin-index",
                    "format_version": 1,
                    "packages": {},
                }
            ),
            encoding="utf-8",
        )
        consumer = _consumer_project(
            self.base,
            "consumer",
            registry=self.registry_dir,
            packages={"nope": "1.0.0"},
        )
        installed = run_lmm("install", "-C", str(consumer))
        self.assertEqual(installed.returncode, 1)
        self.assertIn("E1201", installed.stderr)
        self.assertFalse(
            (consumer / ".larkin-venv" / "packages" / "nope").exists()
        )


if __name__ == "__main__":  # pragma: no cover - convenience
    unittest.main()

"""Incremental compilation: cache hits, invalidation and cache layout.

The expectations follow ARCHITECTURE section 8 and the documented refinement
that the cache key contains transitive **interface** hashes, so an
implementation-only change does not rebuild dependents.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from larkin import __version__

from tests.incremental.incremental_util import (
    CORE_SOURCE,
    build_verbose,
    lock_path,
    manifest_path,
    object_paths,
    parse_statuses,
    status_map,
    write_chain_project,
)


class IncrementalBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.root = write_chain_project(self.base / "chain")

    # -- helpers -------------------------------------------------------
    def _first_build(self) -> None:
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "build" / "chain").is_file())

    def _manifest(self) -> dict:
        return json.loads(manifest_path(self.root).read_text(encoding="utf-8"))

    def _write_manifest(self, data: dict) -> None:
        manifest_path(self.root).write_text(
            json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
        )

    # -- baseline ------------------------------------------------------
    def test_all_miss_then_all_hit(self) -> None:
        first = build_verbose(self.root)
        self.assertEqual(first.returncode, 0, first.stderr)
        first_statuses = parse_statuses(first.stderr)
        self.assertEqual(
            [module for _hit, module, _reason in first_statuses],
            ["core", "util", "main"],
        )
        for hit, module, reason in first_statuses:
            self.assertFalse(hit, f"{module} should miss on the first build")
            self.assertEqual(reason, "no cached entry")

        second = build_verbose(self.root)
        self.assertEqual(second.returncode, 0, second.stderr)
        second_statuses = parse_statuses(second.stderr)
        self.assertEqual(len(second_statuses), 3)
        for hit, module, reason in second_statuses:
            self.assertTrue(hit, f"{module} should hit on the second build")
            self.assertEqual(reason, "")

    def test_output_is_still_runnable_after_cached_build(self) -> None:
        self._first_build()
        from tests.integration.util import run_cli

        result = run_cli("run", ".", cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "11\n")

    # -- invalidation rules --------------------------------------------
    def test_implementation_only_change_rebuilds_only_the_changed_unit(self) -> None:
        self._first_build()
        core = self.root / "src" / "core.lk"
        core.write_text(
            'export fn core_value() -> Int {\n    11\n}\n', encoding="utf-8"
        )
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        statuses = status_map(result.stderr)
        self.assertFalse(statuses["core"][0])
        self.assertEqual(statuses["core"][1], "source changed")
        self.assertTrue(statuses["util"][0], "interface unchanged: util must hit")
        self.assertTrue(statuses["main"][0], "interface unchanged: main must hit")

    def test_exported_interface_change_invalidates_dependents(self) -> None:
        self._first_build()
        core = self.root / "src" / "core.lk"
        core.write_text(
            CORE_SOURCE + "\nexport fn core_extra() -> Int {\n    1\n}\n",
            encoding="utf-8",
        )
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        statuses = status_map(result.stderr)
        self.assertFalse(statuses["core"][0])
        self.assertEqual(statuses["core"][1], "source changed")
        self.assertFalse(statuses["util"][0], "core's interface changed")
        self.assertIn("dependency changed", statuses["util"][1])
        self.assertIn("core", statuses["util"][1])
        self.assertFalse(statuses["main"][0], "transitive interface changed")
        self.assertIn("dependency changed", statuses["main"][1])

    def test_comment_edit_in_imported_file_rebuilds_only_that_module(self) -> None:
        self._first_build()
        util = self.root / "src" / "util.lk"
        util.write_text(
            "// a comment does not change the interface\n"
            "import core\n"
            "\n"
            "export fn util_value() -> Int {\n"
            "    core::core_value() + 1\n"
            "}\n",
            encoding="utf-8",
        )
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        statuses = status_map(result.stderr)
        self.assertFalse(statuses["util"][0], "content changed: util must miss")
        self.assertTrue(statuses["core"][0])
        self.assertTrue(statuses["main"][0], "util's interface is unchanged")

    def test_touching_a_file_without_changing_content_still_hits(self) -> None:
        # Documented refinement: invalidation is content based, not timestamp
        # based, so rewriting a file with identical bytes stays cached.
        self._first_build()
        util = self.root / "src" / "util.lk"
        stat = util.stat()
        os.utime(util, (stat.st_atime + 10, stat.st_mtime + 10))
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        for hit, module, _reason in parse_statuses(result.stderr):
            self.assertTrue(hit, f"{module} should hit after an mtime-only touch")

    # -- cache robustness ----------------------------------------------
    def test_corrupted_object_warns_and_rebuilds(self) -> None:
        self._first_build()
        objects = object_paths(self.root)
        self.assertEqual(len(objects), 3)
        objects[0].write_text("{this is not valid json", encoding="utf-8")
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("W0611", result.stderr)
        self.assertIn("Corrupted cache entry", result.stderr)
        self.assertTrue((self.root / "build" / "chain").is_file())
        misses = [module for hit, module, _ in parse_statuses(result.stderr) if not hit]
        self.assertEqual(len(misses), 1, "exactly the corrupted unit is rebuilt")

    def test_disabled_incremental_cache_always_misses(self) -> None:
        disabled = (
            "  enabled: false\n"
            "  cache_dir: .larkin-cache\n"
            "  lock_timeout_ms: 5000\n"
        )
        root = write_chain_project(self.base / "disabled", incremental_extra=disabled)
        for _attempt in range(2):
            result = build_verbose(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            statuses = parse_statuses(result.stderr)
            self.assertEqual(len(statuses), 3)
            for hit, module, reason in statuses:
                self.assertFalse(hit, f"{module} must miss when caching is disabled")
                self.assertEqual(reason, "cache disabled")
        self.assertFalse(manifest_path(root).exists())

    def test_compiler_version_change_invalidates_everything(self) -> None:
        self._first_build()
        manifest = self._manifest()
        self.assertEqual(manifest["compiler"], __version__)
        manifest["compiler"] = "9.9.9"
        self._write_manifest(manifest)
        result = build_verbose(self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("W0612", result.stderr)
        for hit, module, _reason in parse_statuses(result.stderr):
            self.assertFalse(hit, f"{module} must miss after a compiler change")

    def test_custom_cache_dir_is_honoured(self) -> None:
        custom = (
            "  enabled: true\n"
            "  cache_dir: custom-cache\n"
            "  lock_timeout_ms: 5000\n"
        )
        root = write_chain_project(self.base / "custom", incremental_extra=custom)
        result = build_verbose(root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(manifest_path(root, "custom-cache").is_file())
        self.assertTrue(object_paths(root, "custom-cache"))
        self.assertFalse((root / ".larkin-cache").exists())

    # -- layout --------------------------------------------------------
    def test_manifest_is_valid_json_with_unit_records(self) -> None:
        self._first_build()
        manifest = self._manifest()
        self.assertEqual(manifest["format"], 1)
        self.assertEqual(manifest["compiler"], __version__)
        self.assertEqual(set(manifest["units"]), {"core", "util", "main"})
        for module, record in manifest["units"].items():
            self.assertIsInstance(record["key"], str)
            self.assertEqual(len(record["key"]), 64, module)
            self.assertIsInstance(record["source_hash"], str)
            self.assertEqual(len(record["source_hash"]), 64, module)
            self.assertIsInstance(record["interface_hash"], str)
            self.assertEqual(len(record["interface_hash"]), 64, module)
            self.assertIsInstance(record["deps"], dict, module)
        # transitive dependency records
        self.assertIn("core", manifest["units"]["util"]["deps"])
        self.assertIn("util", manifest["units"]["main"]["deps"])
        self.assertIn("core", manifest["units"]["main"]["deps"])

    def test_object_and_dep_files_exist_for_every_unit(self) -> None:
        self._first_build()
        cache = self.root / ".larkin-cache"
        manifest = self._manifest()
        self.assertEqual(len(object_paths(self.root)), 3)
        for record in manifest["units"].values():
            key = record["key"]
            self.assertTrue((cache / "objects" / f"{key}.json").is_file())
            self.assertTrue((cache / "deps" / f"{key}.d").is_file())

    def test_lock_file_exists_only_while_building(self) -> None:
        self.assertFalse(lock_path(self.root).exists())
        self._first_build()
        self.assertFalse(lock_path(self.root).exists())


if __name__ == "__main__":
    unittest.main()

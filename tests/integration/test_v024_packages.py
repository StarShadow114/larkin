"""Cross-feature end-to-end tests for v0.2.4-PreRelease1.

Covers the interaction of the three Snapshot 2 pillars: an LMM package is
packed and published to a local registry, a project declares it in project.yml
so the missing package is installed automatically into ``.larkin-venv``, the
program imports and subclasses exported classes from the installed package, and
the language server discovers/installs/indexes the same package for diagnostics
and completion.  No network access is used.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from larkin import lmm
from larkin.diag import DiagnosticBag
from larkin.lsp import encode_message, path_to_uri, read_message
from tests.integration import util

SHAPES_SOURCE = """export class Shape {
    let name: Str
    fn init(name: Str) -> Void { self.name = name }
    fn area(self) -> Int { return 0 }
    fn describe(self) -> Str { return self.name + ":" + str(self.area()) }
}

export class Circle(Shape) {
    let radius: Int
    fn init(radius: Int) -> Void {
        super.init("circle")
        self.radius = radius
    }
    fn area(self) -> Int { return 3 * self.radius * self.radius }
}

export fn make_circle(r: Int) -> Shape { return Circle(r) }
"""

MAIN_SOURCE = """import shapes
import * from shapes

class Square(Shape) {
    let side: Int
    fn init(side: Int) -> Void {
        super.init("square")
        self.side = side
    }
    fn area(self) -> Int { return self.side * self.side }
}

fn main() -> Void {
    let a: shapes::Shape = shapes::Circle(2)
    let b: Shape = Square(3)
    let c = make_circle(4)
    println(a.describe())
    println(b.describe())
    println(c.describe())
    println(str(a is Circle))
    println(str(b is Shape))
}
"""


def _package_project(base: Path, name: str, version: str) -> Path:
    root = base / "packages" / name
    (root / "src").mkdir(parents=True, exist_ok=True)
    (root / "project.yml").write_text(
        f"name: {name}\n"
        f"version: {version}\n"
        'description: "shapes for LMM tests"\n'
        "authors: [Larkin Tests]\n"
        "entry: src/mod.lk\n"
        "packages: {}\n",
        encoding="utf-8",
    )
    (root / "src" / "mod.lk").write_text(SHAPES_SOURCE, encoding="utf-8")
    return root


def _build_registry(base: Path, package_names: list[str]) -> Path:
    registry = base / "registry"
    registry.mkdir(parents=True, exist_ok=True)
    bag = DiagnosticBag()
    for index, name in enumerate(package_names):
        version = "1.0.0"
        if name == "shapes":
            root = _package_project(base, name, version)
            source = SHAPES_SOURCE
        else:
            root = base / "packages" / name
            (root / "src").mkdir(parents=True, exist_ok=True)
            (root / "project.yml").write_text(
                f"name: {name}\nversion: {version}\nentry: src/mod.lk\n",
                encoding="utf-8",
            )
            source = f'export fn label() -> Str {{ return "{name}" }}\n'
            (root / "src" / "mod.lk").write_text(source, encoding="utf-8")
        archive = base / "dist" / f"{name}-{version}.lm"
        archive.parent.mkdir(parents=True, exist_ok=True)
        packed = lmm.pack_project(root, archive, bag=bag)
        assert packed is not None, [d.message for d in bag.diagnostics]
        assert lmm.publish_package(packed, str(registry), bag=bag) is not None, [
            d.message for d in bag.diagnostics
        ]
    assert not bag.has_errors, [d.message for d in bag.diagnostics]
    return registry


def _write_app(base: Path, registry: Path, packages: dict[str, str]) -> Path:
    root = base / "app"
    (root / "src").mkdir(parents=True, exist_ok=True)
    lines = [
        "name: app",
        "version: 0.1.0",
        "entry: src/main.lk",
        "lmm:",
        f"  registry: {json.dumps(str(registry))}",
        "  venv: .larkin-venv",
        "  timeout: 10",
        "packages:",
    ]
    for name in sorted(packages):
        lines.append(f"  {name}: {json.dumps(packages[name])}")
    (root / "project.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (root / "src" / "main.lk").write_text(MAIN_SOURCE, encoding="utf-8")
    return root


class Snapshot2PackageIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)
        self.registry = _build_registry(self.base, ["shapes", "extras"])
        self.app = _write_app(self.base, self.registry, {"shapes": "1.0.0"})
        self.env = util.cli_environment()
        for key in list(self.env):
            if key.startswith("LMM_"):
                self.env.pop(key)

    def test_auto_install_then_offline_run_and_class_import(self) -> None:
        self.assertFalse((self.app / ".larkin-venv").exists())
        first = subprocess.run(
            [str(util.LARKIN), "run", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=180,
            env=self.env,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(
            first.stdout,
            "circle:12\nsquare:9\ncircle:48\ntrue\ntrue\n",
        )
        venv = self.app / ".larkin-venv"
        self.assertTrue((venv / "packages" / "shapes" / "src" / "mod.lk").is_file())
        self.assertTrue((venv / "cache" / "shapes-1.0.0.lm").is_file())
        packages_json = json.loads((venv / "packages.json").read_text(encoding="utf-8"))
        self.assertEqual(packages_json["format"], lmm.VENV_FORMAT)
        self.assertEqual(packages_json["packages"]["shapes"]["version"], "1.0.0")
        self.assertFalse((venv / "lock").exists())
        # Declared package was installed; undeclared extras were not downloaded.
        self.assertNotIn("extras", packages_json["packages"])
        self.assertFalse((venv / "packages" / "extras").exists())

        # The registry can disappear: an up-to-date venv needs no network.
        shutil.rmtree(self.registry)
        second = subprocess.run(
            [str(util.LARKIN), "run", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=180,
            env=self.env,
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout, first.stdout)

    def test_check_installs_missing_package_before_type_checking(self) -> None:
        result = subprocess.run(
            [str(util.LARKIN), "check", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=180,
            env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("check passed", result.stdout)
        self.assertTrue((self.app / ".larkin-venv" / "packages" / "shapes").is_dir())

    def test_lmm_add_and_remove_round_trip_in_real_project(self) -> None:
        added = subprocess.run(
            [str(util.LARKIN), "lmm", "add", "extras@1.0.0", "-C", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=180,
            env=self.env,
        )
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("added extras 1.0.0", added.stdout)
        project = (self.app / "project.yml").read_text(encoding="utf-8")
        self.assertIn('extras: "1.0.0"', project)
        self.assertTrue((self.app / ".larkin-venv" / "packages" / "extras").is_dir())
        listing = subprocess.run(
            [str(util.LARKIN), "lmm", "list", "-C", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=120,
            env=self.env,
        )
        self.assertEqual(listing.returncode, 0, listing.stderr)
        self.assertIn("extras 1.0.0", listing.stdout)

        removed = subprocess.run(
            [str(util.LARKIN), "lmm", "remove", "extras", "-C", str(self.app)],
            cwd=str(self.app),
            capture_output=True,
            text=True,
            timeout=180,
            env=self.env,
        )
        self.assertEqual(removed.returncode, 0, removed.stderr)
        self.assertIn("removed extras", removed.stdout)
        self.assertFalse((self.app / ".larkin-venv" / "packages" / "extras").exists())
        self.assertNotIn("extras:", (self.app / "project.yml").read_text(encoding="utf-8"))
        self.assertTrue((self.app / ".larkin-venv" / "packages" / "shapes").is_dir())

    def test_lsp_auto_installs_packages_and_completes_package_exports(self) -> None:
        self.assertFalse((self.app / ".larkin-venv").exists())
        main_path = self.app / "src" / "main.lk"
        main_uri = path_to_uri(main_path)
        complete_uri = path_to_uri(self.app / "src" / "complete.lk")
        complete_text = (
            "import shapes\n"
            "fn main() -> Void {\n"
            "    let c: shapes::Shape = shapes::Circle(2)\n"
            "    println(c.describe())\n"
            "}\n"
        )
        completion_text = (
            "import shapes\n"
            "fn main() -> Void {\n"
            "    shapes::\n"
            "}\n"
        )
        messages = [
            {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {
                    "rootUri": path_to_uri(self.app),
                    "capabilities": {},
                    "initializationOptions": {"larkin": {"light": True}},
                },
            },
            {"jsonrpc": "2.0", "method": "initialized", "params": {}},
            {
                "jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": main_uri, "languageId": "larkin",
                    "version": 1, "text": MAIN_SOURCE,
                }},
            },
            {
                "jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": complete_uri, "languageId": "larkin",
                    "version": 1, "text": complete_text,
                }},
            },
            {
                "jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": path_to_uri(self.app / "src" / "done.lk"),
                    "languageId": "larkin", "version": 1, "text": completion_text,
                }},
            },
            {
                "jsonrpc": "2.0", "id": 2, "method": "textDocument/completion",
                "params": {
                    "textDocument": {"uri": path_to_uri(self.app / "src" / "done.lk")},
                    "position": {"line": 2, "character": 12},
                },
            },
            {"jsonrpc": "2.0", "id": 3, "method": "shutdown", "params": {}},
            {"jsonrpc": "2.0", "method": "exit", "params": {}},
        ]
        payload = b"".join(encode_message(message) for message in messages)
        result = subprocess.run(
            [str(util.LARKIN), "lsp"],
            cwd=str(self.app),
            input=payload,
            capture_output=True,
            timeout=120,
            env=self.env,
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        self.assertNotIn(b"Traceback", result.stderr)
        stream = io.BytesIO(result.stdout)
        published: dict[str, list[list[dict]]] = {}
        completion: list[dict] = []
        while True:
            message = read_message(stream)
            if message is None:
                break
            if message.get("method") == "textDocument/publishDiagnostics":
                params = message["params"]
                published.setdefault(params["uri"], []).append(params["diagnostics"])
            elif message.get("id") == 2:
                completion = message.get("result") or []
        # The server installed the declared package into .larkin-venv itself.
        self.assertTrue((self.app / ".larkin-venv" / "packages" / "shapes" / "src" / "mod.lk").is_file())
        # Valid files using the package produce no diagnostics (no E0502/E0503).
        self.assertIn(main_uri, published)
        self.assertEqual(published[main_uri][-1], [], "main.lk diagnostics for installed package")
        self.assertIn(complete_uri, published)
        self.assertEqual(published[complete_uri][-1], [])
        labels = {item["label"] for item in completion}
        self.assertIn("Circle", labels)
        self.assertIn("Shape", labels)
        self.assertIn("make_circle", labels)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

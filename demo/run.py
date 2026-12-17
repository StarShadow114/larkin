#!/usr/bin/env python3
"""FakeOS boot demo: VirtualASM bootloader calls the Larkin kernel.

Run from anywhere:

    python3 demo/run.py

The script packs the local `vas` lmm package into a temporary local registry
(so the demo is offline and reproducible), compiles `kernel.lk`, registers
`kernel_main` in the VirtualASM symbol table, assembles `boot.vas` and runs the
bootloader. `boot.vas` executes `CALL_LK kernel_main`; the Larkin kernel prints
one line and halts the VirtualASM instance with `vas::halt()`.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from larkin import build, lmm, project  # noqa: E402
from larkin import vas as vas_runtime  # noqa: E402
from larkin.diag import DiagnosticBag, Renderer  # noqa: E402
from larkin.i18n import I18n  # noqa: E402
from larkin.vm import VM as LarkinVM  # noqa: E402


def _write_local_registry(workspace: Path) -> Path:
    """Pack libraries/VirtualASM as package `vas` into a local registry."""
    registry = workspace / "registry"
    archive = (
        registry / "packages" / "vas" / "vas-1.0.0.lm"
    )
    archive.parent.mkdir(parents=True, exist_ok=True)
    bag = DiagnosticBag()
    packed = lmm.pack_project(ROOT / "libraries" / "VirtualASM", output=archive, bag=bag)
    if packed is None:
        raise RuntimeError(
            "failed to pack the vas package: "
            + "; ".join(f"{d.code}: {d.arguments}" for d in bag.diagnostics)
        )
    with zipfile.ZipFile(archive) as handle:
        manifest = json.loads(handle.read("larkin-package.json"))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    version = manifest["version"]
    index = {
        "format": "larkin-index",
        "format_version": 1,
        "packages": {
            "vas": {
                "description": manifest.get("description", ""),
                "versions": {
                    version: {
                        "authors": manifest.get("authors", []),
                        "dependencies": manifest.get("dependencies", {}),
                        "description": manifest.get("description", ""),
                        "file": f"packages/vas/vas-{version}.lm",
                        "larkin": manifest.get("larkin", "0.2.4"),
                        "sha256": digest,
                    }
                },
            }
        },
    }
    (registry / "index.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return registry


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="fakeos-demo-") as directory:
        workspace = Path(directory)
        registry = _write_local_registry(workspace)
        project_dir = workspace / "fakeos"
        project_dir.mkdir()
        shutil.copy2(DEMO / "kernel.lk", project_dir / "kernel.lk")
        (project_dir / "project.yml").write_text(
            "name: fakeos-demo\n"
            "version: 0.1.0\n"
            "entry: kernel.lk\n"
            "lang: en\n"
            "packages:\n"
            '  vas: "1.0.0"\n'
            "lmm:\n"
            f"  registry: {registry}\n"
            "  venv: .larkin-venv\n",
            encoding="utf-8",
        )

        bag = DiagnosticBag()
        config = project.load_project(project_dir, bag)
        result = build.build_project(
            config, bag, do_codegen=True, require_main=True, target_override="vm"
        )
        if not result.ok or result.bundle is None:
            sys.stderr.write(
                "\n".join(
                    Renderer(I18n("en")).render(d) for d in bag.diagnostics
                )
                + "\n"
            )
            return 1

        output = io.StringIO()
        errors = io.StringIO()
        kernel = LarkinVM(result.bundle, stdout=output, stderr=errors)
        entry = next(
            (name for name in kernel.functions if name.endswith("::kernel_main")),
            None,
        )
        if entry is None:
            sys.stderr.write("kernel_main was not compiled\n")
            return 1

        machine = vas_runtime.VM()
        machine.export("kernel_main", lambda: kernel.run_function(entry, []))
        boot = vas_runtime.assemble((DEMO / "boot.vas").read_text(encoding="utf-8"))
        state = machine.run(boot)
        if not state.halted:
            sys.stderr.write("bootloader did not halt\n")
            return 1
        sys.stdout.write(output.getvalue())
        sys.stdout.flush()
        if errors.getvalue():
            sys.stderr.write(errors.getvalue())
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Check the C++ line's 1:1 BuildCache port and the .config.lk bare section.

Creates an isolated temporary project (its own `app.config.lk`, entry and cache)
so the repository's own Python and C++ caches are never touched. Verifies:

* SHA-256 raw-source hashing matches Python's hashlib;
* first build = cache miss, unchanged rebuild = cache hit;
* changing the source invalidates the unit (miss), corrupting the manifest
  produces a W0612-style full rebuild;
* `incremental.enabled = false` reports `cache: disabled`;
* `--bare` reads the `bare` section: target bare-amd64, ELF32 multiboot image,
  and an honest qemu skip/boot field;
* every emitted ELF's output matches the frozen Python VM where executable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CPP = REPO_ROOT / "cpp/build/larkin-cpp"
LARKIN = REPO_ROOT / "bin/larkin"

SOURCE = """/// temp project entry
fn main() -> Void {
    print("cache ok\\n")
}
"""

CONFIG = """config {
    name = "cacheprobe"
    version = "0.3.1-Snapshot1-Phase8"
    entry = "src/main.lk"
    output = "build/cacheprobe"

    incremental {
        enabled = %s
        cache_dir = ".larkin-cache"
        lock_timeout_ms = 5000
    }

    bare {
        target = "bare-amd64"
        qemu = "qemu-system-x86_64 -m 64 -kernel {elf} -nographic -serial mon:stdio"
        serial = "com1"
    }
}
"""


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def fail(msg):
    print("FAIL " + msg, file=sys.stderr)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpp", default=str(CPP))
    ap.add_argument("--larkin", default=str(LARKIN))
    args = ap.parse_args()
    cpp, larkin = Path(args.cpp), Path(args.larkin)
    if not cpp.is_file():
        print("error: run cpp/build.sh first", file=sys.stderr)
        return 2

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "src").mkdir()
        src = root / "src/main.lk"
        src.write_text(SOURCE, encoding="utf-8")
        cfg = root / "app.config.lk"
        cfg.write_text(CONFIG % "true", encoding="utf-8")
        out = root / "out.elf"

        vm = run([str(larkin), "run", str(src)])
        if vm.returncode != 0:
            return fail(f"VM failed: {vm.stderr}")
        expected = vm.stdout

        def build(*extra):
            return run([str(cpp), "build", str(root), "-o", str(out),
                        "--verbose", *extra])

        # ---- first build: miss ------------------------------------------
        p = build()
        if p.returncode != 0:
            return fail(f"first build: {p.stderr}")
        meta = json.loads(p.stdout)
        if meta.get("cache") != "miss":
            return fail(f"first build should miss: {meta}")
        manifest_path = root / ".larkin-cache/cpp/manifest.json"
        if not manifest_path.is_file():
            return fail("C++ cache manifest not written")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        rec = manifest["units"]["src/main.lk"]
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        if rec["source_hash"] != digest:
            return fail(f"source_hash {rec['source_hash']} != sha256 {digest}")
        objects = list((root / ".larkin-cache/cpp/objects").glob("*.json"))
        if len(objects) != 1:
            return fail(f"expected 1 cached object, got {len(objects)}")
        obj = json.loads(objects[0].read_text(encoding="utf-8"))
        if "functions" not in obj.get("unit", {}):
            return fail("cached object has no unit.functions")
        print(f"miss      : source_hash == sha256 ({digest[:12]}…), object stored")

        # ---- second build: hit ------------------------------------------
        p = build()
        if p.returncode != 0:
            return fail(f"second build: {p.stderr}")
        meta = json.loads(p.stdout)
        if meta.get("cache") != "hit":
            return fail(f"second build should hit: {meta}")
        print("hit       : unchanged rebuild reused the cached unit")

        # ---- source change: miss ----------------------------------------
        src.write_text(SOURCE.replace("cache ok", "cache changed"),
                       encoding="utf-8")
        p = build()
        if p.returncode != 0:
            return fail(f"changed build: {p.stderr}")
        if json.loads(p.stdout).get("cache") != "miss":
            return fail("source change did not invalidate the unit")
        vm = run([str(larkin), "run", str(src)])
        if vm.returncode != 0:
            return fail(f"VM failed after source change: {vm.stderr}")
        expected = vm.stdout
        print("invalidate: changed source produced a cache miss")

        # ---- corrupt manifest: W0612 full rebuild ------------------------
        manifest_path.write_text('{"format": 1, "compiler": "other"}',
                                 encoding="utf-8")
        p = build()
        if p.returncode != 0:
            return fail(f"corrupt manifest build: {p.stderr}")
        if "W0612" not in p.stderr:
            return fail("corrupt manifest did not report W0612")
        print("W0612     : foreign manifest triggers a full rebuild")

        # ---- cache disabled ---------------------------------------------
        cfg.write_text(CONFIG % "false", encoding="utf-8")
        p = build()
        if p.returncode != 0:
            return fail(f"disabled build: {p.stderr}")
        if json.loads(p.stdout).get("cache") != "disabled":
            return fail("incremental.enabled=false not honoured")
        cfg.write_text(CONFIG % "true", encoding="utf-8")
        print("disabled  : incremental.enabled=false honoured")

        # ---- bare section ------------------------------------------------
        bare_out = root / "bare.elf"
        p = run([str(cpp), "build", str(root), "--bare", "-o", str(bare_out)])
        if p.returncode != 0:
            return fail(f"--bare: {p.stderr}")
        meta = json.loads(p.stdout)
        if meta.get("target") != "bare-amd64":
            return fail(f"--bare did not use bare.target: {meta}")
        if "qemu" not in meta:
            return fail("--bare did not consult the qemu command")
        if shutil.which("readelf"):
            h = run(["readelf", "-h", str(bare_out)])
            if h.returncode == 0 and "ELF32" not in h.stdout:
                return fail("bare image is not ELF32")
        print(f"bare      : {meta['target']}, {meta['qemu']}")

        # ---- ELF == VM --------------------------------------------------
        if platform.machine().lower() in ("x86_64", "amd64"):
            out.chmod(0o755)
            x = run([str(out)], timeout=30)
            if x.stdout != expected:
                return fail(f"ELF {x.stdout!r} != VM {expected!r}")
            print("ELF       : == VM")

    print("C++ incremental + bare config check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

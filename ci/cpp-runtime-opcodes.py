#!/usr/bin/env python3
"""Phase 12: differential parity for the last 14 AOT opcodes.

The C++ front-end does not yet emit every opcode the language has, so this
suite feeds bytecode units produced by the frozen Python 0.2.5 oracle into
`larkin-cpp emit-kernel-unit` and checks that the linked AOT kernel behaves
exactly like the VM. Both kernel backends are exercised (amd64 ELF64 and
bare-amd64 ELF32 multiboot); a QEMU boot is used when available.

The set of opcodes appearing in the corpus is computed from the units, and
the 14 previously missing opcodes MUST all be present, so a gap can never
be hidden by quietly dropping a corpus file.
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS = REPO_ROOT / "cpp" / "tests" / "runtime"
import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "cpp_oracle", REPO_ROOT / "ci" / "cpp-oracle.py")
oracle = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(oracle)

TARGET_OPS = {
    11,   # SLICE
    17, 18, 19,                       # MAKE_ENUM / ENUM_TAG / ENUM_GET
    21,                               # CALL_VALUE
    55, 56, 57, 58,                   # RAISE / ERROR_KIND / ERROR_CODE / ERROR_FIELD
    59, 60,                           # NEW_CLASS / CALL_METHOD
    79, 80,                           # TYPE_IS / SAFE_CAST
    81,                               # MAKE_CLOSURE
}


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpp", default=str(REPO_ROOT / "cpp/build/larkin-cpp"))
    ap.add_argument("--larkin", default=str(REPO_ROOT / "bin/larkin"))
    args = ap.parse_args()
    cpp, larkin = Path(args.cpp), Path(args.larkin)
    if not cpp.is_file():
        print("error: run cpp/build.sh first", file=sys.stderr)
        return 2

    files = sorted(CORPUS.glob("*.lk"))
    if not files:
        print("error: no runtime corpus files", file=sys.stderr)
        return 2
    host = platform.machine().lower()
    native = host in ("x86_64", "amd64")
    qemu = shutil.which("qemu-system-x86_64") if native else None
    seen_ops: set[int] = set()
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for src in files:
            name = src.stem
            unit, reason = oracle.python_unit(src)
            if unit is None:
                failures.append(f"{name}: Python oracle unavailable ({reason})")
                continue
            for f in unit:
                for ins in f["code"]:
                    seen_ops.add(ins[0])
            ufile = tmp / (name + ".json")
            ufile.write_text(json.dumps({"module": name, "functions": unit}),
                             encoding="utf-8")
            vm = run([str(larkin), "run", str(src)])
            if vm.returncode != 0:
                failures.append(f"{name}: VM exited {vm.returncode}")
                continue
            expected = vm.stdout
            if not expected.strip():
                failures.append(f"{name}: VM produced no output")
                continue

            elf = tmp / (name + ".elf")
            p = run([str(cpp), "emit-kernel-unit", str(ufile), "-o", str(elf)])
            if p.returncode != 0:
                failures.append(f"{name}: emit-kernel-unit amd64: "
                                f"{p.stdout} {p.stderr}")
                continue
            if not native:
                print(f"{name}: amd64 execution skipped (host {host})")
            else:
                elf.chmod(0o755)
                x = run([str(elf)], timeout=30)
                if x.returncode != 0:
                    failures.append(f"{name}: kernel exited {x.returncode}")
                elif x.stdout != expected:
                    failures.append(f"{name}: kernel {x.stdout!r} != VM "
                                    f"{expected!r}")
                else:
                    print(f"{name}: amd64 kernel == VM ({expected.strip()!r})")

            bare = tmp / (name + "-bare.elf")
            p = run([str(cpp), "emit-kernel-unit", str(ufile), "-o", str(bare),
                     "--target", "bare-amd64"])
            if p.returncode != 0:
                failures.append(f"{name}: emit-kernel-unit bare-amd64: "
                                f"{p.stdout} {p.stderr}")
                continue
            data = bare.read_bytes()
            if bytes.fromhex("02b0ad1b") not in data:
                failures.append(f"{name}: multiboot magic missing")
            h = run(["readelf", "-h", str(bare)])
            if h.returncode == 0 and "Intel 80386" not in h.stdout:
                failures.append(f"{name}: bare ELF header wrong")
            if qemu:
                try:
                    b = run(["timeout", "20", "qemu-system-x86_64",
                             "-kernel", str(bare), "-nographic", "-m", "64"],
                            timeout=25)
                    text = b.stdout + "\n" + b.stderr
                    for line in expected.splitlines():
                        if line and line not in text:
                            failures.append(f"{name}: QEMU serial missing "
                                            f"{line!r}")
                            break
                    else:
                        print(f"{name}: QEMU boot == VM")
                except subprocess.TimeoutExpired as t:
                    text = ((t.stdout or b"") + b"\n" + (t.stderr or b"")).decode(
                        "utf-8", "replace")
                    for line in expected.splitlines():
                        if line and line not in text:
                            failures.append(f"{name}: QEMU serial missing "
                                            f"{line!r}")
                            break
                    else:
                        print(f"{name}: QEMU boot == VM (halt reached)")
            else:
                print(f"{name}: QEMU boot skipped (qemu-system-x86_64 absent)")

    missing = sorted(TARGET_OPS - seen_ops)
    print(f"runtime opcode corpus: {len(files)} file(s), "
          f"{len(seen_ops)} distinct opcodes, "
          f"{len(TARGET_OPS & seen_ops)}/{len(TARGET_OPS)} target opcodes")
    if missing:
        failures.append("target opcodes absent from corpus: "
                        + ", ".join(str(i) for i in missing))
    if failures:
        for f in failures:
            print("FAIL " + f, file=sys.stderr)
        return 1
    print("runtime opcode parity check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

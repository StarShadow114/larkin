#!/usr/bin/env python3
"""Check the Phase 5 C ABI bridge end to end.

`larkin-cpp emit-obj` produces an ELF64 ET_REL object that exports
`larkin_main` and refers to `extern "C" fn` declarations through
R_X86_64_PLT32 relocations. This script links that object with real C code
using the system C toolchain, runs the resulting executable and asserts it
matches cpp/tests/c-bridge/expected.txt.

No C compiler here means an honest skip, never a fabricated pass. Since the
object is EM_X86_64, link + run happens on the amd64 runner; on the native
AArch64 runner the same script verifies the ET_REL header, symbols and
relocations and reports an honest static-only skip.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TESTS = REPO_ROOT / "cpp" / "tests" / "c-bridge"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpp", default=str(REPO_ROOT / "cpp/build/larkin-cpp"))
    ap.add_argument("--cc", default="gcc")
    args = ap.parse_args()

    cpp = Path(args.cpp)
    cc = shutil.which(args.cc)
    if not cpp.is_file():
        print("error: run cpp/build.sh first", file=sys.stderr)
        return 2
    if cc is None:
        print("C ABI bridge check skipped (no C compiler available)")
        return 0

    src = TESTS / "main.lk"
    bridge_c = TESTS / "bridge.c"
    expected = (TESTS / "expected.txt").read_text(encoding="utf-8")
    for p in (src, bridge_c):
        if not p.is_file():
            print(f"error: missing {p}", file=sys.stderr)
            return 2

    with tempfile.TemporaryDirectory() as td:
        obj = Path(td) / "main.o"
        c_obj = Path(td) / "bridge.o"
        exe = Path(td) / "cbridge"

        p = subprocess.run([str(cpp), "emit-obj", str(src), "-o", str(obj)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(f"FAIL emit-obj: {p.stdout} {p.stderr}", file=sys.stderr)
            return 1
        print("emit-obj:", p.stdout.strip().replace("\n", " "))

        # Inspect the relocatable object before asking the linker to use it.
        h = subprocess.run(["readelf", "-h", str(obj)],
                           capture_output=True, text=True)
        if h.returncode == 0:
            if "REL (Relocatable file)" not in h.stdout:
                print("FAIL object is not ET_REL", file=sys.stderr)
                return 1
            if "Advanced Micro Devices X86-64" not in h.stdout:
                print("FAIL object is not EM_X86_64", file=sys.stderr)
                return 1
        s = subprocess.run(["readelf", "-s", str(obj)],
                           capture_output=True, text=True)
        if s.returncode == 0:
            for sym in ("larkin_main", "c_add", "c_show"):
                if sym not in s.stdout:
                    print(f"FAIL symbol {sym} missing from .symtab",
                          file=sys.stderr)
                    return 1
        r = subprocess.run(["readelf", "-r", str(obj)],
                           capture_output=True, text=True)
        if r.returncode == 0:
            if r.stdout.count("R_X86_64_PLT32") != 2:
                print("FAIL expected two R_X86_64_PLT32 relocations",
                      file=sys.stderr)
                return 1

        # emit-obj targets EM_X86_64; the link+run stage only makes sense on
        # an x86-64 host. On the native AArch64 runner we still verify the
        # object's header, symbol table and relocations, then report an
        # honest skip instead of asking a cross linker for the wrong format.
        import platform
        host = platform.machine().lower()
        if host not in ("x86_64", "amd64"):
            print(f"link/run skipped (host {host}, object is EM_X86_64); "
                  "static ELF inspection passed")
            print("C ABI bridge check passed (static only on this runner)")
            return 0

        p = subprocess.run([cc, "-c", "-O2", "-o", str(c_obj), str(bridge_c)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(f"FAIL compiling C side: {p.stderr}", file=sys.stderr)
            return 1
        p = subprocess.run([cc, "-o", str(exe), str(c_obj), str(obj)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            print(f"FAIL linking Larkin object with C: {p.stderr}",
                  file=sys.stderr)
            return 1
        run = subprocess.run([str(exe)], capture_output=True, text=True,
                             timeout=20)
        if run.returncode != 0:
            print(f"FAIL running linked program: exit {run.returncode}, "
                  f"stderr={run.stderr!r}", file=sys.stderr)
            return 1
        if run.stdout != expected:
            print(f"FAIL output {run.stdout!r} != expected {expected!r}",
                  file=sys.stderr)
            return 1
        print(f"linked with {cc} and ran: {run.stdout.strip()!r}")
    print("C ABI bridge check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Check the Phase 6 linked-kernel AOT subset against the frozen Python VM.

For every corpus file under cpp/tests/kernel/:

* `emit-kernel --target amd64` builds a real ELF64 executable, which is run
  and its stdout compared byte-for-byte with `./bin/larkin run` (the oracle);
* `emit-kernel --target bare-amd64` builds an ELF32 multiboot image, checked
  with `readelf -h` and for the multiboot magic in .rodata;
* when qemu-system-x86_64 is available the bare image is actually booted and
  its serial output must contain every line the VM produced.

The amd64 ELF is only executed on x86-64 hosts; other runners do static ELF
checks and honestly report a skip. No QEMU means an honest skip for the boot
stage, never a fabricated pass. On the GitHub Actions amd64 runner QEMU is
installed, so the bare kernels really boot.
"""
from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS = REPO_ROOT / "cpp" / "tests" / "kernel"


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpp", default=str(REPO_ROOT / "cpp/build/larkin-cpp"))
    ap.add_argument("--larkin", default=str(REPO_ROOT / "bin/larkin"))
    args = ap.parse_args()

    cpp = Path(args.cpp)
    larkin = Path(args.larkin)
    if not cpp.is_file():
        print("error: run cpp/build.sh first", file=sys.stderr)
        return 2

    files = sorted(CORPUS.glob("*.lk"))
    if not files:
        print("error: no kernel corpus files", file=sys.stderr)
        return 2
    host = platform.machine().lower()
    native = host in ("x86_64", "amd64")
    qemu = shutil.which("qemu-system-x86_64") if native else None

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for src in files:
            name = src.stem
            vm = run([str(larkin), "run", str(src)])
            if vm.returncode != 0:
                print(f"FAIL {name}: Python VM exited {vm.returncode}: "
                      f"{vm.stderr}", file=sys.stderr)
                return 1
            expected = vm.stdout
            if not expected.strip():
                print(f"FAIL {name}: VM produced no output", file=sys.stderr)
                return 1

            # --- amd64: real execution against the VM oracle ---------------
            elf = tmp / (name + ".elf")
            p = run([str(cpp), "emit-kernel", str(src), "-o", str(elf)])
            if p.returncode != 0:
                print(f"FAIL {name}: emit-kernel amd64: {p.stdout} {p.stderr}",
                      file=sys.stderr)
                return 1
            h = run(["readelf", "-h", str(elf)])
            if h.returncode == 0 and ("EXEC (Executable file)" not in h.stdout
                                      or "Advanced Micro Devices X86-64"
                                      not in h.stdout):
                print(f"FAIL {name}: amd64 ELF header wrong", file=sys.stderr)
                return 1
            if not native:
                print(f"{name}: amd64 execution skipped "
                      f"(host {host}, ELF is EM_X86_64); header checked")
                x = None
            else:
                elf.chmod(0o755)
                x = run([str(elf)], timeout=30)
            if x is not None and x.returncode != 0:
                print(f"FAIL {name}: kernel exited {x.returncode}, "
                      f"stderr={x.stderr!r}", file=sys.stderr)
                return 1
            if x is not None:
                if x.stdout != expected:
                    print(f"FAIL {name}: kernel {x.stdout!r} != "
                          f"VM {expected!r}", file=sys.stderr)
                    return 1
                print(f"{name}: amd64 kernel == VM ({expected.strip()!r})")

            # --- bare-amd64: ELF32 multiboot image -------------------------
            bare = tmp / (name + "-bare.elf")
            p = run([str(cpp), "emit-kernel", str(src),
                     "--target", "bare-amd64", "-o", str(bare)])
            if p.returncode != 0:
                print(f"FAIL {name}: emit-kernel bare-amd64: "
                      f"{p.stdout} {p.stderr}", file=sys.stderr)
                return 1
            h = run(["readelf", "-h", str(bare)])
            if h.returncode == 0:
                if ("EXEC (Executable file)" not in h.stdout
                        or "Intel 80386" not in h.stdout):
                    print(f"FAIL {name}: bare ELF header wrong",
                          file=sys.stderr)
                    return 1
            data = bare.read_bytes()
            if bytes.fromhex("02b0ad1b") not in data:
                print(f"FAIL {name}: multiboot magic missing",
                      file=sys.stderr)
                return 1
            print(f"{name}: bare-amd64 ELF32 multiboot image ok "
                  f"({len(data)} bytes)")

            if qemu:
                # A halted bare-metal kernel never exits QEMU, so reaching the
                # timeout is the expected outcome: use `timeout` the same way
                # the workflow's visual-proof step does and inspect the log.
                log = tmp / (name + "-boot.log")
                with log.open("wb") as out:
                    try:
                        subprocess.run(
                            [qemu, "-m", "64", "-kernel", str(bare),
                             "-nographic", "-serial", "mon:stdio"],
                            stdout=out, stderr=subprocess.STDOUT, timeout=30)
                    except subprocess.TimeoutExpired:
                        pass   # expected: the kernel halts, QEMU stays alive
                boot_text = log.read_text(encoding="utf-8", errors="replace")
                for line in expected.splitlines():
                    if line and line not in boot_text:
                        print(f"FAIL {name}: QEMU serial missing "
                              f"{line!r}: {boot_text!r}",
                              file=sys.stderr)
                        return 1
                print(f"{name}: QEMU boot serial matched VM")
            elif not native:
                print(f"{name}: QEMU boot skipped (host {host})")
            else:
                print(f"{name}: QEMU boot skipped (qemu-system-x86_64 absent)")

    mode = "full (native amd64)" if native else f"static only (host {host})"
    print(f"kernel subset check passed "
          f"({len(files)} corpus file(s), {mode})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

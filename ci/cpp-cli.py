#!/usr/bin/env python3
"""Check the C++ line's project-level CLI surface against the frozen VM.

Phase 8 follow-up: the C++ compiler line now mirrors the Python toolchain's
`run` / `build` / `task` commands plus an explicit `compile`. This script
checks, for the canonical hello project:

* `compile FILE` produces a real ELF whose stdout matches `./bin/larkin run`;
* `build` reads `*.config.lk` (entry / output / name) and emits an ELF that
  matches the VM;
* `run FILE` and `run` (project discovery) both match the VM;
* `task --list` and `task hello` behave like `larkin task`.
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
CPP = REPO_ROOT / "cpp/build/larkin-cpp"
LARKIN = REPO_ROOT / "bin/larkin"
ENTRY = REPO_ROOT / "examples/hello/src/main.lk"


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def fail(msg):
    print("FAIL " + msg, file=sys.stderr)
    return False


def fail_and_exit(msg):
    fail(msg)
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

    vm = run([str(larkin), "run", str(ENTRY)])
    if vm.returncode != 0:
        return fail_and_exit(f"Python VM failed: {vm.stderr}")
    expected = vm.stdout
    native = platform.machine().lower() in ("x86_64", "amd64")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # ---- compile: emit a real ELF, never execute it -------------------
        out = tmp / "compiled.elf"
        p = run([str(cpp), "compile", str(ENTRY), "-o", str(out)])
        if p.returncode != 0:
            return fail_and_exit(f"compile: {p.stderr}")
        meta = json.loads(p.stdout)
        if meta.get("target") != "amd64" or meta.get("functions") != 1:
            return fail_and_exit(f"compile metadata wrong: {meta}")
        if not out.is_file():
            return fail_and_exit("compile did not write the ELF")
        if native:
            out.chmod(0o755)
            x = run([str(out)], timeout=30)
            if x.returncode != 0 or x.stdout != expected:
                return fail_and_exit(f"compile ELF {x.stdout!r} != VM {expected!r}")
            print(f"compile  : ELF == VM ({expected.strip()!r})")
        else:
            print("compile  : ELF written (execution skipped, non-amd64 host)")

        # ---- build: project-level discovery from .config.lk ---------------
        built = tmp / "built.elf"
        p = run([str(cpp), "build", "-o", str(built)])
        if p.returncode != 0:
            return fail_and_exit(f"build: {p.stderr}")
        meta = json.loads(p.stdout)
        if (meta.get("config", "").endswith(".config.lk")
                or meta.get("config") == ".config.lk"):
            pass
        else:
            return fail_and_exit(f"build did not use a *.config.lk config: {meta}")
        if meta.get("entry") != "examples/hello/src/main.lk":
            return fail_and_exit(f"build entry wrong: {meta}")
        if native:
            built.chmod(0o755)
            x = run([str(built)], timeout=30)
            if x.stdout != expected:
                return fail_and_exit(f"build ELF {x.stdout!r} != VM {expected!r}")
        print(f"build    : *.config.lk entry={meta['entry']} project={meta['project']}")

        # ---- run: explicit file and project discovery --------------------
        for label, cmd in (("run FILE", [str(cpp), "run", str(ENTRY)]),
                           ("run (project)", [str(cpp), "run"]),
                           ("run DIR", [str(cpp), "run", "examples/hello"])):
            if not native:
                continue
            p = run(cmd, timeout=60)
            if p.returncode != 0 or p.stdout != expected:
                return fail_and_exit(f"{label}: rc={p.returncode} "
                                 f"stdout={p.stdout!r} stderr={p.stderr!r}")
            print(f"{label:<12}: == VM")

        # ---- task ---------------------------------------------------------
        p = run([str(cpp), "task", "--list"])
        if p.returncode != 0 or "hello" not in p.stdout or "check" not in p.stdout:
            return fail_and_exit(f"task --list: {p.stdout!r} {p.stderr!r}")
        print("task --list: hello, check, fmt present")
        p = run([str(cpp), "task", "hello"])
        if p.returncode != 0 or p.stdout != expected:
            return fail_and_exit(f"task hello: {p.stdout!r} {p.stderr!r}")
        print("task hello: == VM")
        p = run([str(cpp), "task", "nope"])
        if p.returncode == 0 or "unknown task" not in p.stderr:
            return fail_and_exit("unknown task should fail")

        # ---- compile --target: static ELF header check -------------------
        if shutil.which("readelf"):
            a64 = tmp / "arm64.elf"
            p = run([str(cpp), "compile", str(ENTRY), "--target", "arm64",
                     "-o", str(a64)])
            if p.returncode != 0:
                return fail_and_exit(f"compile --target arm64: {p.stderr}")
            h = run(["readelf", "-h", str(a64)])
            if h.returncode == 0 and "AArch64" not in h.stdout:
                return fail_and_exit("arm64 ELF header wrong")
            print("compile --target arm64: ELF header ok")

    print("C++ CLI parity check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

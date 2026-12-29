#!/usr/bin/env python3
"""Check the --asm (GCC -S style) output of the C++ compiler line.

For each of the six ELF targets the same Translator that emits machine code is
driven by a textual backend. This script verifies that:

* the assembly listing is derived from a compiled unit (one `.globl` entry,
  `.text`, `.section .rodata`, a label for every constant and a newline);
* every emitted line is a recognised assembler mnemonic or directive;
* the reported instruction count matches the number of emitted lines;
* on amd64 the listing is assembled by the real system toolchain (`gcc -c`)
  into an ELF64 ET_REL / EM_X86_64 object, so `--asm` produces genuine
  assembly rather than a decorative dump.

Targets without a local assembler are checked structurally only; that is
reported honestly instead of pretending they were assembled.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
CPP = REPO_ROOT / "cpp" / "build" / "larkin-cpp"

ORACLE = importlib.util.spec_from_file_location(
    "cpp_oracle", str(REPO_ROOT / "ci" / "cpp-oracle.py"))
oracle = importlib.util.module_from_spec(ORACLE)
ORACLE.loader.exec_module(oracle)

TARGETS = ("amd64", "arm64", "arm32", "amd32", "bare-arm64", "bare-amd64")

# Mnemonics our textual backend emits, grouped by ISA family.
X86 = {"movabs", "mov", "push", "pop", "xor", "add", "sub", "syscall", "int"}
ARM = {"ldr", "str", "mov", "add", "sub", "push", "pop", "svc"}
DIRECTIVES = {".text", ".globl", ".section", ".asciz"}


def mnemonic(line: str):
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    first = s.split()[0]
    if first.endswith(":"):
        return None  # label, possibly followed by a directive
    return first.rstrip(",")


def check_target(target: str, corpus_file: Path, tmp: Path):
    out = tmp / f"{target}.s"
    proc = subprocess.run(
        [str(CPP), "emit-asm", str(corpus_file), "-o", str(out),
         "--target", target], capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{target}: emit-asm failed: {proc.stderr.strip()}")
    meta = json.loads(proc.stdout)
    text = out.read_text(encoding="utf-8")
    lines = text.splitlines()
    instr = [l for l in lines
             if (m := mnemonic(l)) is not None and not m.startswith(".")]
    if len(instr) != meta["instructions"]:
        raise RuntimeError(
            f"{target}: {len(instr)} instruction lines != "
            f"reported {meta['instructions']}")
    if "    .text" not in text or "    .globl larkin_main" not in text:
        raise RuntimeError(f"{target}: missing .text/.globl header")
    if ".section .rodata" not in text or ".Lnewline:" not in text:
        raise RuntimeError(f"{target}: missing rodata/newline label")
    allowed = X86 | ARM | DIRECTIVES
    for line in lines:
        m = mnemonic(line)
        if m is None:
            continue
        if m.startswith(".") and m not in DIRECTIVES:
            raise RuntimeError(f"{target}: unexpected directive {m}")
        if not m.startswith(".") and m not in allowed:
            raise RuntimeError(f"{target}: unexpected mnemonic {m} in {line}")
    used = set(re.findall(r"\.LC\d+", text))
    defined = set(re.findall(r"^(\.LC\d+):", text, re.M))
    if used != defined:
        raise RuntimeError(
            f"{target}: label mismatch used={sorted(used)} "
            f"defined={sorted(defined)}")

    assembled = ""
    # A native AArch64 runner's gcc cannot assemble x86-64 text. Only claim
    # an assembled object when the host ABI actually matches the listing.
    host_x86_64 = __import__("platform").machine() in ("x86_64", "amd64")
    if target == "amd64" and host_x86_64 and shutil.which("gcc"):
        obj = tmp / f"{target}.o"
        a = subprocess.run(["gcc", "-c", str(out), "-o", str(obj)],
                           capture_output=True, text=True)
        if a.returncode != 0:
            raise RuntimeError(f"{target}: gcc -c failed: {a.stderr.strip()}")
        data = obj.read_bytes()
        if data[:4] != b"\x7fELF" or data[4] != 2:
            raise RuntimeError(f"{target}: assembled object is not ELF64")
        if struct.unpack_from("<H", data, 16)[0] != 1:
            raise RuntimeError(f"{target}: assembled object is not ET_REL")
        if struct.unpack_from("<H", data, 18)[0] != 62:
            raise RuntimeError(f"{target}: assembled object is not EM_X86_64")
        assembled = " (gcc -c verified ET_REL / EM_X86_64)"
    return len(instr), assembled


def main() -> int:
    if not CPP.exists():
        print("larkin-cpp binary missing; run ./cpp/build.sh", file=sys.stderr)
        return 1
    corpus = [p for p in oracle.corpus()
              if str(p).endswith("examples/hello/src/main.lk")]
    if not corpus:
        print("no suitable corpus file for --asm", file=sys.stderr)
        return 1
    src = corpus[0]
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for target in TARGETS:
            count, note = check_target(target, src, tmp)
            print(f"--asm {target}: {count} instructions{note}")
    print("C++ --asm assembly check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

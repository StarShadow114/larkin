#!/usr/bin/env python3
"""AOT ↔ language parity gate (Phase 7).

The language's instruction set has ONE declaration: spec/opcodes.yml. This
script verifies that every consumer agrees with it and that the derived files
are not stale, then runs the differential execution suite: the same Larkin
source is compiled by the C++ line into a native/kernel ELF and executed by
the frozen Python VM, with stdout compared byte-for-byte.

Exit codes: 0 = in sync, 1 = parity violation, 2 = environment problem.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import importlib.util

import opcode_spec as os_  # noqa: E402

# tools/gen-opcodes.py has a hyphen in its name; load it by path.
_gen_path = ROOT / "tools" / "gen-opcodes.py"
_spec = importlib.util.spec_from_file_location("gen_opcodes", _gen_path)
gen = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(gen)


def main() -> int:
    problems = os_.check()
    if problems:
        for p in problems:
            print(f"FAIL parity: {p}", file=sys.stderr)
        print("\nFix spec/opcodes.yml (the single source), then run "
              "python3 tools/gen-opcodes.py", file=sys.stderr)
        return 1

    # Derived files must be regenerated whenever the spec or the translator
    # cases change; this is the "second file updates automatically" guarantee.
    c = os_.coverage()
    expected = {gen.HEADER: gen.gen_header(c)}
    expected.update({gen.DOCS[lang]: gen.gen_doc(lang, c) for lang in gen.DOCS})
    stale = [str(p.relative_to(ROOT)) for p, text in expected.items()
             if not p.exists() or p.read_text(encoding="utf-8") != text]
    if stale:
        print("FAIL derived files are stale: " + ", ".join(stale),
              file=sys.stderr)
        print("Run python3 tools/gen-opcodes.py", file=sys.stderr)
        return 1

    cpp = ROOT / "cpp" / "build" / "larkin-cpp"
    if not cpp.is_file():
        print("error: cpp/build/larkin-cpp missing; run cpp/build.sh",
              file=sys.stderr)
        return 2

    # Differential execution: VM oracle vs AOT ELF on the kernel corpus.
    p = subprocess.run([sys.executable, str(ROOT / "ci" / "cpp-kernel.py")],
                       cwd=str(ROOT), capture_output=True, text=True)
    if p.returncode != 0:
        print(p.stdout, end="")
        print(p.stderr, end="", file=sys.stderr)
        print("FAIL differential execution", file=sys.stderr)
        return 1
    for line in p.stdout.splitlines():
        if "kernel ==" in line or "QEMU boot" in line or "check passed" in line:
            print(line)

    s = os_.stats(c)
    aot = c["aot"]
    gaps: dict[str, list[str]] = {k: [] for k in os_.LAYERS}
    for o in c["spec"]["opcodes"]:
        if o["id"] not in aot:
            gaps[o["layer"]].append(o["name"])
    print(f"parity: {s['total']} declared opcodes, {s['aot']} in AOT, "
          f"{s['gap']} in the computed gap (0 undeclared, 0 mismatches)")
    for layer in os_.LAYERS:
        if gaps[layer]:
            print(f"  {layer} gap ({len(gaps[layer])}): "
                  + ", ".join(gaps[layer]))
    print("AOT parity check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

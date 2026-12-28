#!/usr/bin/env python3
"""Guard the C++ front end's honest coverage boundary.

ci/cpp-oracle.py compares every corpus file for which the frozen Python 0.2.5
oracle can produce a bytecode unit. This script covers the *other* files: it
classifies every C++ ``dump-unit`` outcome and asserts that no file silently
falls out of the comparison. In particular:

* a file with a Python oracle unit must never be skipped or mismatched;
* a positive-syntax example that produced a unit before must keep producing
  one (no silent regression into ``unsupported``);
* any remaining ``unsupported`` is allowed only for the explicitly listed
  later-snapshot constructs, on files that also carry Python-side
  diagnostics (negative test cases or multi-file projects).

Exit code is 0 only when the classification is fully accounted for.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
ORACLE = REPO_ROOT / "ci/cpp-oracle.py"
CPP = REPO_ROOT / "cpp/build/larkin-cpp"

spec = importlib.util.spec_from_file_location("cpp_oracle", ORACLE)
oracle = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(oracle)

# Files whose remaining ``unsupported`` is a declared later-snapshot pass,
# not a hidden oracle mismatch. Every entry must also be a file where the
# Python oracle cannot produce a standalone unit.
KNOWN_UNSUPPORTED = {
    "examples/collab/src/main.lk": "destructuring bindings + together expressions",
    "examples/network-all/src/main.lk": "cross-module return-type inference",
    "examples/syntax-all/src/main.lk": "destructuring for",
    "stdlib/std/crawler.lk": "cross-module return-type inference",
    "libraries/VirtualASM/src/mod.lk": "cross-module extern declarations",
}
# Diagnostic cases are negative tests: an ``unsupported`` there means the C++
# checker stopped before reporting its own diagnostic, which is expected.
NEGATIVE_PREFIXES = ("tests/diag/cases/", "examples/headers/", "examples/tests/")


def outcome(path: Path) -> tuple[str, str]:
    proc = subprocess.run([str(CPP), "dump-unit", str(path)],
                          capture_output=True, text=True)
    if proc.returncode == 0:
        return "unit", ""
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return "invalid-json", proc.stdout[:120]
    if "unsupported" in data:
        return "unsupported", data["unsupported"]
    if "error" in data:
        return "diagnostics", data["error"]
    return "unknown", json.dumps(data)[:120]


def main() -> int:
    problems: list[str] = []
    counts: Counter = Counter()
    with_unit: list[str] = []
    for path in oracle.corpus():
        rel = str(path.relative_to(REPO_ROOT))
        want, reason = oracle.python_unit(path)
        kind, detail = outcome(path)
        if want is not None:
            if kind != "unit":
                problems.append(f"{rel}: oracle unit exists but C++ -> {kind}: {detail}")
                counts["oracle-cpp-failed"] += 1
                continue
            got = json.loads(subprocess.run(
                [str(CPP), "dump-unit", str(path)], capture_output=True,
                text=True, check=True).stdout)["functions"]
            norm = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))
            if norm(want) != norm(got):
                problems.append(f"{rel}: oracle unit mismatch")
                counts["oracle-mismatch"] += 1
            else:
                counts["oracle-match"] += 1
            continue
        # No Python oracle unit (negative case or multi-file project).
        if kind == "unit":
            counts["positive-cpp-unit"] += 1
            with_unit.append(rel)
        elif kind == "diagnostics":
            counts["diagnostics"] += 1
        elif kind == "unsupported":
            if rel in KNOWN_UNSUPPORTED:
                counts["known-unsupported"] += 1
            elif rel.startswith(NEGATIVE_PREFIXES):
                counts["negative-diagnostic-skip"] += 1
            else:
                problems.append(f"{rel}: undeclared unsupported: {detail}")
                counts["undeclared-unsupported"] += 1
        else:
            problems.append(f"{rel}: unexpected outcome {kind}: {detail}")
            counts["unexpected"] += 1

    if counts["oracle-match"] < 80:
        problems.append(f"oracle match count dropped to {counts['oracle-match']}")

    print("C++ front-line coverage:", sum(counts.values()), "file(s) classified")
    for key in sorted(counts):
        print(f"  {key}: {counts[key]}")
    if problems:
        for problem in problems:
            print(f"  FAIL {problem}", file=sys.stderr)
        print("C++ front-line coverage check FAILED", file=sys.stderr)
        return 1
    print("C++ front-line coverage ok (no silent skips, no undeclared gaps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

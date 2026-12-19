#!/usr/bin/env python3
"""VC784 bridge interop check (VC784-ADAPT-001, clause 5).

Installs the adaptation-floor package `vc784` 1.0.2 (which pulls in `vas`
1.0.0) into a throw-away project, runs `ci/bridge-interop.lk` and asserts
the conformance baseline published by the VC784 maintainer in
`docs/APPENDIX_VAS.md` §A.8 plus the §A.6 typical usage line.

Expected values are read from the installed VC784 package, never hard-coded
here (clause 5.2). The "registered" rows of the clause 4 status-code table
are asserted as coverage, and "pending confirmation" rows are not asserted.

Usage::

    python3 ci/bridge-interop.py
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: Adaptation floor, identical to the `vc784 >= 1.0.2` statement in the docs.
VC784_FLOOR = "1.0.2"
#: Initial "registered" rows of VC784-ADAPT-001 clause 4 (status: 已登记).
#: Pending-confirmation rows (VASM204, VASM201/202/212) are intentionally absent.
REGISTERED_CODES = (
    "VASM203",
    "VASM205",
    "VASM206",
    "VASM207",
    "VASM209",
    "VASM210",
    "VASM211",
)
_PAIR_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_]*)=([A-Za-z0-9_→]+)")


def _cli(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )
    env["LARKIN_LANG"] = "en"
    return subprocess.run(
        [sys.executable, "-m", "larkin", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=600,
        env=env,
    )


def _pairs(text: str) -> set[tuple[str, str]]:
    """Extract `key=value` pairs, expanding `a→b` into two expected values."""
    result: set[tuple[str, str]] = set()
    for key, value in _PAIR_RE.findall(text):
        if "→" in value:
            for part in value.split("→"):
                result.add((key, part))
        else:
            result.add((key, value))
    return result


def _baseline(appendix: str) -> set[tuple[str, str]]:
    """Read the maintainer's expectations from §A.8 and the §A.6 example."""
    if "## A.8" not in appendix:
        raise RuntimeError("APPENDIX_VAS.md has no §A.8 conformance table")
    section = appendix.split("## A.8", 1)[1].split("\n## ", 1)[0]
    baseline = _pairs(section)
    typical = re.search(r"Output:\s*`([^`]*X2=13[^`]*)`", appendix)
    if typical:
        baseline |= _pairs(typical.group(1))
    else:
        raise RuntimeError("APPENDIX_VAS.md has no §A.6 typical usage output")
    if not baseline:
        raise RuntimeError("could not parse a conformance baseline from §A.8")
    return baseline


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="larkin-vc784-") as temp:
        project = Path(temp)
        (project / "src").mkdir()
        (project / "project.yml").write_text(
            'name: vc784-interop\nversion: "1.0.0"\nlang: en\n'
            'entry: src/main.lk\npackages:\n  vc784: "' + VC784_FLOOR + '"\n',
            encoding="utf-8",
        )
        (project / "src" / "main.lk").write_bytes(
            (REPO / "ci" / "bridge-interop.lk").read_bytes()
        )

        add = _cli("lmm", "add", "vc784@" + VC784_FLOOR, cwd=project)
        if add.returncode != 0:
            print("cannot install the vc784 adaptation floor:", file=sys.stderr)
            print(add.stdout + add.stderr, file=sys.stderr)
            return 1

        appendix = project / ".larkin-venv" / "packages" / "vc784" / "docs" / "APPENDIX_VAS.md"
        if not appendix.is_file():
            print(f"missing VC784 appendix: {appendix}", file=sys.stderr)
            return 1
        baseline = _baseline(appendix.read_text(encoding="utf-8"))
        print(f"A.8 baseline (vc784 {VC784_FLOOR}): "
              + ", ".join(f"{k}={v}" for k, v in sorted(baseline)))

        run = _cli("run", str(project), cwd=project)
        if run.returncode != 0:
            print("bridge interop program failed:", file=sys.stderr)
            print(run.stdout + run.stderr, file=sys.stderr)
            return 1
        observed = _pairs(run.stdout)
        missing = sorted(baseline - observed)
        if missing:
            print("bridge interop FAILED: baseline values not produced:", file=sys.stderr)
            for key, value in missing:
                print(f"  {key}={value}", file=sys.stderr)
            print(run.stdout, file=sys.stderr)
            return 1

        missing_codes = [code for code in REGISTERED_CODES
                         if f"err={code}" not in run.stdout]
        if missing_codes:
            print("bridge interop FAILED: registered codes not covered:",
                  ", ".join(missing_codes), file=sys.stderr)
            return 1

        # Clause 5.1 acceptance line: a readable baseline assertion.
        print("baseline assertion: X2=13 halted=true ticks=4")
        print(f"bridge interop passed (vc784 >= {VC784_FLOOR}, "
              f"§A.8 {len(baseline)} values, "
              f"{len(REGISTERED_CODES)} registered codes)")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())

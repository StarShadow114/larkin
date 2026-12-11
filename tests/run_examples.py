#!/usr/bin/env python3
"""Run every example project and compare its stdout with ``expected.txt``.

Usage (from the repository root, or anywhere)::

    python3 tests/run_examples.py
    python3 tests/run_examples.py --only modules
    python3 tests/run_examples.py --keep-build      # keep build artefacts

For every ``examples/*/project.yml`` the script:

1. compiles the project with ``larkin build <dir> --target vm``;
2. executes it with ``larkin run <dir>``;
3. compares the captured stdout byte for byte with ``<dir>/expected.txt``.

It prints ``PASS``/``FAIL`` per example and exits non-zero if anything fails.
The script is standard-library only and does not use the network.
"""

from __future__ import annotations

import argparse
import difflib
import os
import subprocess
import sys
from pathlib import Path

#: Repository root discovered from this file, never hard-coded.
REPO_ROOT = Path(__file__).resolve().parent.parent

#: Documented launcher script.
LARKIN = REPO_ROOT / "bin" / "larkin"


def _run(args: list[str], timeout: int = 180) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    existing = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = str(REPO_ROOT) + (
        os.pathsep + existing if existing else ""
    )
    environment.setdefault("LARKIN_LANG", "en")
    environment.pop("NO_COLOR", None)
    return subprocess.run(
        [str(LARKIN), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        env=environment,
    )


def _examples(only: str | None) -> list[Path]:
    projects = sorted(
        path.parent for path in (REPO_ROOT / "examples").glob("*/project.yml")
    )
    if only is not None:
        projects = [project for project in projects if project.name == only]
    return projects


def _report_failure(
    name: str, message: str, examples: list[str]
) -> None:
    examples.append(name)
    print(f"FAIL {name}: {message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the Larkin example projects and check their output."
    )
    parser.add_argument("--only", help="run a single example by directory name")
    parser.add_argument(
        "--keep-build",
        action="store_true",
        help="keep the build artefacts (they are left in place either way)",
    )
    options = parser.parse_args(argv)

    projects = _examples(options.only)
    if not projects:
        if options.only:
            print(f"error: no example named {options.only!r}", file=sys.stderr)
        else:
            print("error: no examples found", file=sys.stderr)
        return 1

    failures: list[str] = []
    print(f"== Larkin example conformance ({len(projects)} project(s)) ==")
    for project in projects:
        name = project.name
        expected_path = project / "expected.txt"
        if not expected_path.is_file():
            _report_failure(name, f"missing {expected_path}", failures)
            continue

        build = _run(["build", str(project), "--target", "vm"])
        if build.returncode != 0:
            _report_failure(name, "build failed:\n" + build.stderr, failures)
            continue

        run = _run(["run", str(project)])
        if run.returncode != 0:
            _report_failure(name, "run failed:\n" + run.stderr, failures)
            continue

        expected = expected_path.read_text(encoding="utf-8")
        if run.stdout != expected:
            diff = "".join(
                difflib.unified_diff(
                    expected.splitlines(keepends=True),
                    run.stdout.splitlines(keepends=True),
                    fromfile=f"{name}/expected.txt",
                    tofile=f"{name}/stdout",
                )
            )
            _report_failure(name, "stdout mismatch:\n" + diff, failures)
            continue

        print(f"PASS {name}")

    total = len(projects)
    passed = total - len(failures)
    print(f"\n{passed}/{total} example(s) passed")
    if failures:
        print("failed: " + ", ".join(failures), file=sys.stderr)
        return 1
    print("all examples produced their expected output")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Benchmark harness for the Larkin bytecode VM.

For every ``benchmarks/*/project.yml`` the harness measures

* **compile time** -- a cold ``larkin build <dir> --target vm`` (the incremental
  cache is removed first so the measurement is a full compile);
* **VM run time** -- loading the produced bytecode bundle and executing it
  in-process with :class:`larkin.vm.VM`, excluding compilation and process
  start-up.

The best (minimum) of ``--runs`` repetitions is reported, which is the usual
choice for noisy phone/container environments.  Results are printed as a
Markdown table that can be pasted into ``benchmarks/README.md``.

Usage::

    python3 benchmarks/bench.py
    python3 benchmarks/bench.py --runs 5
    python3 benchmarks/bench.py --only fib

The harness is standard-library only and never uses the network.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LARKIN = REPO_ROOT / "bin" / "larkin"
BENCHMARKS = Path(__file__).resolve().parent

# The benchmark VM runs in-process, so the repository root must be importable.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from larkin.diag import DiagnosticBag  # noqa: E402
from larkin.project import load_project  # noqa: E402
from larkin.vm import VM  # noqa: E402


def cli_environment() -> dict[str, str]:
    """Environment for ``larkin`` subprocesses (repo root on ``PYTHONPATH``)."""
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(REPO_ROOT) + (
        os.pathsep + existing if existing else ""
    )
    env.setdefault("LARKIN_LANG", "en")
    return env


def discover(only: str | None) -> list[Path]:
    """Return the benchmark project directories (optionally a single one)."""
    projects = sorted(
        path.parent for path in BENCHMARKS.glob("*/project.yml")
    )
    if only is not None:
        projects = [project for project in projects if project.name == only]
    return projects


def project_output(project: Path) -> Path:
    """Return the configured output path of a benchmark project."""
    bag = DiagnosticBag()
    config = load_project(project, bag)
    if bag.has_errors:
        details = ", ".join(diagnostic.code for diagnostic in bag.diagnostics)
        raise RuntimeError(f"invalid project.yml ({details})")
    return Path(config.output)


def measure_compile(project: Path) -> float:
    """Return the best cold compile time in seconds."""
    cache = project / ".larkin-cache"
    if cache.exists():
        shutil.rmtree(cache)
    start = time.perf_counter()
    result = subprocess.run(
        [str(LARKIN), "build", str(project), "--target", "vm"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=600,
        env=cli_environment(),
    )
    elapsed = time.perf_counter() - start
    if result.returncode != 0:
        raise RuntimeError(f"compilation failed:\n{result.stderr}")
    return elapsed


def measure_vm(bundle_path: Path, runs: int) -> tuple[float, str]:
    """Return the best VM run time in seconds and the program output."""
    if not bundle_path.is_file():
        raise RuntimeError(f"missing build artefact {bundle_path}")
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    best = float("inf")
    output = ""
    for _ in range(max(1, runs)):
        buffer = io.StringIO()
        machine = VM(bundle, stdout=buffer, stderr=buffer)
        start = time.perf_counter()
        machine.run()
        best = min(best, time.perf_counter() - start)
        output = buffer.getvalue()
    return best, output


def _summarise_output(output: str, limit: int = 60) -> str:
    text = output.strip().replace("\n", "; ").replace("|", "\\|")
    if len(text) > limit:
        text = text[: limit - 1] + "\u2026"
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark Larkin compile time and VM run time."
    )
    parser.add_argument(
        "--runs", type=int, default=3, help="repetitions per measurement (default 3)"
    )
    parser.add_argument("--only", help="run a single benchmark by directory name")
    options = parser.parse_args(argv)

    projects = discover(options.only)
    if not projects:
        print("error: no benchmarks found", file=sys.stderr)
        return 1

    rows: list[tuple[str, float, float, str]] = []
    print(f"== Larkin benchmarks ({len(projects)} program(s), {options.runs} run(s)) ==")
    for project in projects:
        name = project.name
        try:
            output_path = project_output(project)
            compile_s = min(
                measure_compile(project) for _ in range(max(1, options.runs))
            )
            vm_s, output = measure_vm(output_path, options.runs)
        except Exception as error:  # noqa: BLE001 - report and continue
            print(f"FAIL {name}: {error}", file=sys.stderr)
            return 1
        rows.append((name, compile_s, vm_s, output))
        print(
            f"  {name:<14} compile {compile_s * 1000:8.1f} ms   "
            f"vm {vm_s * 1000:8.1f} ms   {_summarise_output(output, 24)}"
        )

    print()
    print("| Benchmark | Compile (ms) | VM run (ms) | Program output |")
    print("|---|---:|---:|---|")
    for name, compile_s, vm_s, output in rows:
        print(
            f"| `{name}` | {compile_s * 1000:.1f} | {vm_s * 1000:.1f} | "
            f"{_summarise_output(output)} |"
        )
    print()
    print(f"python: {sys.version.split()[0]}  platform: {sys.platform}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

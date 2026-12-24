#!/usr/bin/env python3
"""Compare the C++ compiler line against the frozen Python 0.2.5 oracle.

For every source file in the corpus:

* ``dump-tokens --json`` must be byte-equal (JSON structure) to the Python
  lexer's token stream plus its lexical diagnostics;
* ``dump-ast`` must be byte-equal to ``larkin.astdump.dump_ast_json`` for
  constructs ported so far. A file that uses a construct scheduled for a
  later snapshot is reported as SKIP, never as a fake success.

The exit code is 0 only when every compared item matches.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from larkin import astdump, parser, lexer  # noqa: E402
from larkin.diag import DiagnosticBag  # noqa: E402
from larkin.span import Span  # noqa: E402


def span_json(span: Span) -> dict:
    return {
        "file": span.file, "start_line": span.start_line,
        "start_col": span.start_col, "end_line": span.end_line,
        "end_col": span.end_col, "start_offset": span.start_offset,
        "end_offset": span.end_offset,
    }


def value_json(value):
    if isinstance(value, float):
        import math
        return str(value) if not math.isfinite(value) else value
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return repr(value)


def python_tokens(path: Path):
    source = path.read_text(encoding="utf-8")
    bag = DiagnosticBag()
    tokens = lexer.tokenize(source, str(path), bag)
    out = []
    for t in tokens:
        out.append({
            "kind": t.kind, "text": t.text, "value": value_json(t.value),
            "span": span_json(t.span), "leading_newlines": t.leading_newlines,
        })
    diags = []
    for d in bag.diagnostics:
        diags.append({"code": d.code, "span": span_json(d.span),
                      "args": {k: value_json(v) for k, v in d.args.items()}})
    return {"tokens": out, "diagnostics": diags}


def python_ast(path: Path):
    source = path.read_text(encoding="utf-8")
    bag = DiagnosticBag()
    module = parser.parse_source(source, str(path), path.stem, bag)
    return json.loads(astdump.dump_ast_json(module)), [d.code for d in bag.diagnostics]


def python_unit(path: Path):
    """Checker-annotated bytecode functions from the Python 0.2.5 oracle."""
    from larkin.checker import check_module
    from larkin.codegen import compile_module

    source = path.read_text(encoding="utf-8")
    bag = DiagnosticBag()
    module = parser.parse_source(source, str(path), path.stem, bag)
    if bag.diagnostics:
        return None, "parse diagnostics"
    interface = check_module(module, {}, bag, entry_function="main")
    if bag.diagnostics:
        return None, "check diagnostics"
    unit = compile_module(module, interface, {}, None, deps=[])
    return unit.to_json()["functions"], ""


def python_run_output(path: Path):
    """Capture (stdout, stderr) from running the Python 0.2.5 VM."""
    import io

    from larkin.codegen import link
    from larkin.vm import VM

    want_unit, reason = python_unit(path)
    if want_unit is None:
        return None, "unit unavailable"
    from larkin.bytecode import UnitObject

    unit = UnitObject.from_json({"module": path.stem, "functions": want_unit})
    try:
        bundle = link([unit], path.stem)
    except Exception as exc:
        return None, f"link failed: {type(exc).__name__}"
    out, err = io.StringIO(), io.StringIO()
    try:
        VM(bundle, stdout=out, stderr=err).run()
    except Exception as exc:
        return None, f"vm failed: {type(exc).__name__}"
    return (out.getvalue(), err.getvalue()), ""


def corpus() -> list[Path]:
    files: list[Path] = []
    for folder in ("examples", "stdlib", "tests/diag/cases", "demo", "libraries"):
        for ext in ("*.lk", "*.lks"):
            files.extend(sorted((REPO_ROOT / folder).rglob(ext)))
    # Companion case files live next to their case and are not standalone
    # compilable programs, but the lexer still has to agree on them.
    seen, out = set(), []
    for p in files:
        if str(p) in seen:
            continue
        seen.add(str(p))
        out.append(p)
    return out


def normalise(obj):
    """JSON-normalise so Python/C++ float spellings compare structurally."""
    return json.loads(json.dumps(obj, ensure_ascii=False, sort_keys=False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cpp", default=str(REPO_ROOT / "cpp/build/larkin-cpp"))
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--elf-target", default="amd64",
                    help="target for the Phase 3 emit-elf run check")
    ap.add_argument("--elf-runner", default="",
                    help="optional emulator command to execute the emitted ELF")
    args = ap.parse_args()
    import shlex
    elf_runner = shlex.split(args.elf_runner)
    cpp = Path(args.cpp)
    if not cpp.is_file():
        print(f"error: C++ compiler not found at {cpp}; run cpp/build.sh",
              file=sys.stderr)
        return 2

    files = corpus()
    tok_ok = tok_fail = ast_ok = ast_skip = ast_fail = 0
    unit_ok = unit_skip = unit_fail = 0
    elf_ok = elf_skip = elf_fail = 0
    failures: list[tuple[str, str, str]] = []

    for path in files:
        rel = str(path.relative_to(REPO_ROOT))
        # Macros are expanded by larkin/macros.py before lexing in the Python
        # toolchain. Snapshot 1 of the C++ line does not port that pass yet.
        macro_file = path.read_text(encoding="utf-8").lstrip().startswith("#![")
        if macro_file:
            ast_skip += 1
            continue

        proc = subprocess.run([str(cpp), "dump-tokens", "--json", str(path)],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            tok_fail += 1
            failures.append((rel, "tokens", f"exit {proc.returncode}: {proc.stderr[:200]}"))
            continue
        try:
            got = json.loads(proc.stdout)
        except json.JSONDecodeError:
            tok_fail += 1
            failures.append((rel, "tokens", "invalid JSON"))
            continue
        want = python_tokens(path)
        if normalise(got) == normalise(want):
            tok_ok += 1
        else:
            tok_fail += 1
            failures.append((rel, "tokens", first_diff(normalise(want), normalise(got))))

        want_ast, want_diags = python_ast(path)
        if want_diags:
            # Bilingual diagnostic rendering is a later snapshot.
            ast_skip += 1
            continue
        proc = subprocess.run([str(cpp), "dump-ast", str(path)],
                              capture_output=True, text=True)
        if proc.returncode == 2:
            ast_skip += 1
            continue
        if proc.returncode != 0:
            ast_fail += 1
            failures.append((rel, "ast", f"exit {proc.returncode}: {proc.stderr[:200]}"))
            continue
        try:
            got_ast = json.loads(proc.stdout)
        except json.JSONDecodeError:
            ast_fail += 1
            failures.append((rel, "ast", "invalid JSON"))
            continue
        if normalise(got_ast) == normalise(want_ast):
            ast_ok += 1
            if args.verbose:
                print(f"  ast OK   {rel}")
        else:
            ast_fail += 1
            failures.append((rel, "ast", first_diff(normalise(want_ast), normalise(got_ast))))

        # Phase 2: compare the C++ bytecode backend's Function JSON against
        # the checker-annotated Python codegen output.
        try:
            want_unit, reason = python_unit(path)
        except Exception as exc:  # checker/codegen not applicable to this file
            unit_skip += 1
            continue
        if want_unit is None:
            unit_skip += 1
            continue
        proc = subprocess.run([str(cpp), "dump-unit", str(path)],
                              capture_output=True, text=True)
        if proc.returncode == 2:
            unit_skip += 1
            continue
        if proc.returncode != 0:
            unit_fail += 1
            failures.append((rel, "unit", f"exit {proc.returncode}: {proc.stderr[:200]}"))
            continue
        try:
            got_unit = json.loads(proc.stdout)["functions"]
        except (json.JSONDecodeError, KeyError):
            unit_fail += 1
            failures.append((rel, "unit", "invalid JSON"))
            continue
        if normalise(got_unit) == normalise(want_unit):
            unit_ok += 1
        else:
            unit_fail += 1
            failures.append((rel, "unit", first_diff(normalise(want_unit), normalise(got_unit))))

        # Phase 3: compile to a real ELF executable and run it (natively or
        # through an optional emulator) against the Python VM output.
        want_run, _ = python_run_output(path)
        if want_run is None:
            elf_skip += 1
            continue
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            elf_path = os.path.join(td, path.stem + ".elf")
            er = subprocess.run([str(cpp), "emit-elf", str(path), "-o", elf_path,
                                 "--target", args.elf_target],
                                capture_output=True, text=True)
            if er.returncode == 2:
                elf_skip += 1
                continue
            if er.returncode != 0:
                elf_fail += 1
                failures.append((rel, "elf", f"emit exit {er.returncode}"))
                continue
            os.chmod(elf_path, 0o755)
            try:
                rr = subprocess.run(elf_runner + [elf_path],
                                    capture_output=True, timeout=10)
            except (subprocess.TimeoutExpired, OSError):
                elf_fail += 1
                failures.append((rel, "elf", "timeout"))
                continue
            got = (rr.stdout.decode("utf-8", "replace"),
                   rr.stderr.decode("utf-8", "replace"))
        if got == want_run and rr.returncode == 0:
            elf_ok += 1
        else:
            elf_fail += 1
            failures.append((rel, "elf",
                             f"output {got!r} != {want_run!r}, exit {rr.returncode}"))

    total = len(files)
    print(f"C++ oracle corpus: {total} file(s)")
    print(f"  dump-tokens : {tok_ok} match, {tok_fail} mismatch")
    print(f"  dump-ast    : {ast_ok} match, {ast_skip} skipped (later snapshot), "
          f"{ast_fail} mismatch")
    print(f"  dump-unit   : {unit_ok} match, {unit_skip} skipped, "
          f"{unit_fail} mismatch")
    print(f"  emit-elf    : {elf_ok} runs match ({args.elf_target}), "
          f"{elf_skip} skipped, {elf_fail} mismatch")
    detail = ast_ok + ast_skip + ast_fail
    print(f"  ast coverage: {detail} file(s) examined")
    for rel, what, why in failures[:25]:
        print(f"  FAIL {what:7s} {rel}: {why}")
    if len(failures) > 25:
        print(f"  ... and {len(failures) - 25} more")
    if tok_fail or ast_fail or unit_fail or elf_fail:
        return 1
    print("C++ oracle passed")
    return 0


def first_diff(want, got, prefix: str = "") -> str:
    if type(want) is not type(got):
        return f"{prefix}: type {type(want).__name__} != {type(got).__name__}"
    if isinstance(want, dict):
        for k in want:
            if k not in got:
                return f"{prefix}.{k}: missing in C++ output"
            d = first_diff(want[k], got[k], prefix + "." + k)
            if d:
                return d
        for k in got:
            if k not in want:
                return f"{prefix}.{k}: extra in C++ output"
        return ""
    if isinstance(want, list):
        if len(want) != len(got):
            return f"{prefix}: length {len(want)} != {len(got)}"
        for i, (a, b) in enumerate(zip(want, got)):
            d = first_diff(a, b, f"{prefix}[{i}]")
            if d:
                return d
        return ""
    if want != got:
        return f"{prefix}: {want!r} != {got!r}"
    return ""


if __name__ == "__main__":
    sys.exit(main())

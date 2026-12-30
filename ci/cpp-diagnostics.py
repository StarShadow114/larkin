#!/usr/bin/env python3
"""Verify the C++ line's Rust-style bilingual coloured diagnostics.

Covers the five severities the Python 0.2.5 line offers — error, warning,
note, expected error and runtime error — together with English/Chinese
message tables, --color auto|always|never and NO_COLOR.
"""
from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CPP = ROOT / "cpp" / "build" / "larkin-cpp"
CASES = ROOT / "tests" / "diag" / "cases"


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(text: str) -> str:
    return _ANSI.sub("", text)


def run(cmd, env=None):
    return subprocess.run(cmd, capture_output=True, text=True, env=env)


def fail(msg):
    print(f"FAIL {msg}", file=sys.stderr)
    return 1


def main() -> int:
    if not CPP.exists():
        return fail("larkin-cpp missing; run ./cpp/build.sh")
    checks = []

    # 1. error: real lexical diagnostic with snippet, explanation, help.
    p = run([str(CPP), "--color", "always", "check",
             str(CASES / "E0001.lk")])
    text = p.stderr
    ok = (p.returncode != 0 and "\x1b[1;31merror" in text and
          "error[E0001]" in plain(text) and
          "Unexpected character" in text and "--> " in text and
          "= explanation:" in plain(text) and
          "aborting due to 1 error(s)" in plain(text))
    checks.append(("error", ok, text[:120]))

    # 2. warning + note: W0001 must render a real warning with a note.
    p = run([str(CPP), "--color", "always", "check",
             str(CASES / "W0001.lk")])
    text = p.stderr
    ok = (p.returncode == 0 and "\x1b[1;33mwarning" in text and
          "Unused variable" in text and
          "= note:" in plain(text) and
          "1 warning(s)" in plain(text))
    checks.append(("warning + note", ok, text[:120]))

    # 3. expected error: prefix shown and the command succeeds.
    p = run([str(CPP), "--color", "always", "--expected-error", "E0001",
             "check", str(CASES / "E0001.lk")])
    text = p.stderr
    ok = (p.returncode == 0 and "\x1b[1;36mexpected" in text and
          "error[E0001]" in plain(text))
    checks.append(("expected error", ok, text[:120]))

    # 4. Chinese message table.
    p = run([str(CPP), "--lang", "zh", "--color", "never", "check",
             str(CASES / "E0001.lk")])
    ok = (p.returncode != 0 and "无法识别的字符" in p.stderr and
          "\x1b[" not in p.stderr and "= explanation:" in p.stderr)
    checks.append(("zh + color never", ok, p.stderr[:120]))

    # 5. NO_COLOR overrides --color always.
    env = dict(os.environ, NO_COLOR="1")
    p = run([str(CPP), "--color", "always", "check",
             str(CASES / "E0001.lk")], env=env)
    ok = p.returncode != 0 and "\x1b[" not in p.stderr
    checks.append(("NO_COLOR", ok, p.stderr[:120]))

    # 6. runtime error: panic(Wrongmessage: Any) -> Void lowers to R0006,
    #    prints the full coloured diagnostic and exits with status 1.
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        src = tmp / "panic.lk"
        src.write_text('fn main() -> Void {\n    panic("unreachable: no module")\n}\n',
                       encoding="utf-8")
        elf = tmp / "panic.elf"
        e = run([str(CPP), "--color", "always", "emit-elf", str(src),
                 "-o", str(elf), "--target", "amd64"])
        ok = e.returncode == 0 and elf.exists()
        if ok and platform.machine().lower() in ("x86_64", "amd64"):
            elf.chmod(0o755)
            r = run([str(elf)])
            ok = (r.returncode == 1 and "error[R0006]" in plain(r.stderr) and
                  "Panic: unreachable: no module" in r.stderr and
                  "= help:" in plain(r.stderr))
        elif ok:
            # Non-x86 runner: the report is still baked into the image.
            ok = (b"error" in elf.read_bytes() and
                  b"R0006" in elf.read_bytes())
        checks.append(("runtime error R0006", ok,
                       e.stderr[:120] if not ok else ""))

    print("C++ Rust-style diagnostics")
    bad = 0
    for name, ok, sample in checks:
        print(f"  {name:24s} {'ok' if ok else 'FAIL'}")
        if not ok:
            bad += 1
            print(f"    sample: {sample!r}", file=sys.stderr)
    if bad:
        return fail(f"{bad} diagnostic check(s) failed")
    print(f"C++ diagnostics check passed ({len(checks)} cases, en/zh, "
          "warning/note/error/expected/runtime, NO_COLOR)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Generate (or verify) the diagnostic snapshots.

Run from the repository root::

    python3 ci/update-snapshots.py             # write snapshots/en|zh/*.txt
    python3 ci/update-snapshots.py --check     # compare, exit 1 on difference
    python3 ci/update-snapshots.py --lang zh   # one language only
    python3 ci/update-snapshots.py E3004 R0002 # selected codes only

For every case in ``tests/diag/cases/<CODE>.lk`` the script drives the real
CLI (see ``tests/diag/_runner.py``), asserts that the rendered output really
contains the expected diagnostic code, normalises unstable paths/whitespace and
stores the result in ``tests/diag/snapshots/<lang>/<CODE>.txt``.  A full write
run also writes ``snapshots/index.json`` mapping every generated code to
``"ok"``.

Exit codes: 0 success, 1 at least one mismatch (or, with ``--check``, at least
one snapshot is missing or out of date), 2 usage/internal problem.
"""

from __future__ import annotations

import argparse
import json
import sys
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.diag import _runner  # noqa: E402  (after sys.path setup)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="update-snapshots",
        description="Generate or verify Larkin diagnostic snapshots",
    )
    parser.add_argument(
        "codes",
        nargs="*",
        metavar="CODE",
        help="only process these diagnostic codes (default: every case)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare against the stored snapshots instead of writing",
    )
    parser.add_argument(
        "--lang",
        choices=list(_runner.LANGS),
        default=None,
        help="only process one diagnostic language",
    )
    return parser


#: Snapshots store a canonical repository root so they are reproducible
#: regardless of the checkout location (the runtime renders absolute paths).
_SNAPSHOT_ROOT = "/root/Larkin"


def _canonical(text: str) -> str:
    return text.replace(str(REPO_ROOT), _SNAPSHOT_ROOT)


def _print_output(text: str) -> None:
    for line in text.rstrip("\n").splitlines():
        print(f"    {line}")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    languages = [args.lang] if args.lang else list(_runner.LANGS)
    try:
        codes = args.codes or _runner.discover_codes()
    except OSError as exc:
        print(f"error: cannot read test cases: {exc}", file=sys.stderr)
        return 2
    if not codes:
        print("error: no cases found under tests/diag/cases", file=sys.stderr)
        return 2

    mismatches: list[tuple[str, str, str]] = []
    stale: list[Path] = []
    generated: list[str] = []
    ok_codes: set[str] = set()

    for code in codes:
        code_ok = True
        for lang in languages:
            try:
                text = _canonical(_runner.render_case(code, lang))
            except (RuntimeError, OSError, ValueError) as exc:
                mismatches.append((code, lang, f"{type(exc).__name__}: {exc}"))
                code_ok = False
                continue
            if not _runner.contains_code(text, code):
                mismatches.append((code, lang, text))
                code_ok = False
                continue
            path = _runner.snapshot_path(code, lang)
            if args.check:
                if not path.is_file():
                    stale.append(path)
                    code_ok = False
                    continue
                if path.read_text(encoding="utf-8") != text:
                    stale.append(path)
                    code_ok = False
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                path.write_text(text, encoding="utf-8")
                generated.append(str(path.relative_to(REPO_ROOT)))
        if code_ok:
            ok_codes.add(code)

    for code, lang, output in mismatches:
        print(f"MISMATCH {code} ({lang}): the expected diagnostic was not produced")
        _print_output(output)
    for path in stale:
        print(f"STALE {path.relative_to(REPO_ROOT)}")

    if mismatches:
        _print_summary(mismatches, stale, generated, args.check, codes, languages)
        return 1
    if args.check and stale:
        _print_summary(mismatches, stale, generated, args.check, codes, languages)
        return 1

    if args.check:
        print(
            f"snapshots up to date: {len(codes)} case(s) x "
            f"{len(languages)} language(s)"
        )
        return 0

    # A full run also records which codes are covered.
    if not args.codes and not args.lang and len(ok_codes) == len(codes):
        index = {code: "ok" for code in codes}
        _runner.index_path().write_text(
            json.dumps(index, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    print(
        f"wrote {len(generated)} snapshot file(s) for {len(codes)} case(s) x "
        f"{len(languages)} language(s)"
    )
    return 0


def _print_summary(
    mismatches: list[tuple[str, str, str]],
    stale: list[Path],
    generated: list[str],
    check: bool,
    codes: list[str],
    languages: list[str],
) -> None:
    print("", file=sys.stderr)
    if mismatches:
        print(
            f"{len(mismatches)} case/language run(s) did not produce the "
            "expected diagnostic (see MISMATCH above)",
            file=sys.stderr,
        )
    if stale:
        action = "re-run without --check" if check else "re-run"
        print(
            f"{len(stale)} snapshot(s) differ from the generated output; "
            f"{action}",
            file=sys.stderr,
        )
    print(
        f"processed {len(codes)} case(s) x {len(languages)} language(s)",
        file=sys.stderr,
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print("interrupted", file=sys.stderr)
        sys.exit(130)
    except Exception:  # pragma: no cover - harness bug
        traceback.print_exc()
        sys.exit(2)

#!/usr/bin/env bash
# Local convenience mirror of the authoritative CI in
# .github/workflows/ci.yml. GitHub Actions runs every check below as its own
# step, on Python 3.10/3.12 and on both x86-64 and native AArch64 runners;
# there the arm64/arm32/amd32 ELFs are really executed through QEMU. Run this
# script only for a quick offline sanity check before pushing.
#
# Runs: byte-compilation check, diagnostic message coverage, all unit tests,
# end-to-end integration tests, bilingual diagnostic snapshot tests,
# incremental-build tests, multi-process lock tests, formatter idempotency and
# the example-project conformance suite.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

PYTHON="${PYTHON:-python3}"
# Make the package importable in subprocesses spawned by the test suites.
export PYTHONPATH="$PWD${PYTHONPATH:+:${PYTHONPATH}}"
echo "== Larkin CI =="
echo "python: $("$PYTHON" --version 2>&1)"
echo

echo "== byte-compile =="
"$PYTHON" -m py_compile larkin/*.py
echo "ok"
echo

echo "== message-table coverage =="
"$PYTHON" ci/check-messages.py
echo

echo "== config single-source parity (.config.lk + schema) =="
"$PYTHON" ci/config-parity.py
echo

echo "== documentation sanity (bilingual symmetry, links, codes) =="
"$PYTHON" tools/check-docs.py
echo

for suite in unit integration diag incremental concurrency; do
  if compgen -G "tests/$suite/test_*.py" > /dev/null; then
    echo "== $suite tests =="
    "$PYTHON" -m unittest discover -s "tests/$suite" -t . -v
    echo
  fi
done

echo "== VC784 bridge interop (vc784 >= 1.0.2) =="
"$PYTHON" ci/bridge-interop.py
echo

echo "== VSCode extension (node --check + LSP smoke) =="
if command -v node > /dev/null 2>&1; then
  node --check editors/vscode/src/extension.js
  node --check editors/vscode/src/lsp-client.js
  node --check editors/vscode/scripts/smoke.js
  node editors/vscode/scripts/smoke.js
else
  echo "node not available; VSCode extension checks skipped"
fi
echo

echo "== Geany filetypes, LSP config and snippets =="
"$PYTHON" ci/geany-config.py
echo

echo "== static site (black & white, animation, Pages + Release) =="
"$PYTHON" ci/site-check.py
echo

echo "== C++ compiler line (0.3.1-Snapshot1-Phase8) against the Python oracle =="
if command -v g++ > /dev/null 2>&1 || command -v clang++ > /dev/null 2>&1; then
  ./cpp/build.sh
  "$PYTHON" ci/cpp-oracle.py
  "$PYTHON" ci/cpp-frontline.py
  "$PYTHON" ci/cpp-elf-targets.py
  "$PYTHON" ci/cpp-cbridge.py
  "$PYTHON" ci/cpp-kernel.py
  "$PYTHON" ci/cpp-cli.py
  "$PYTHON" ci/cpp-incremental.py
  "$PYTHON" ci/aot-parity.py
  "$PYTHON" ci/cpp-runtime-opcodes.py
  "$PYTHON" ci/cpp-asm.py
  "$PYTHON" ci/osdev-budget.py
  "$PYTHON" ci/osdev-isa.py
  "$PYTHON" ci/cpp-diagnostics.py
else
  echo "no C++ compiler available; C++ oracle checks skipped"
fi
echo

echo "== std::C bridge on the Python 0.2.5 line (ctypes via std::py) =="
./bin/larkin check stdlib/std/C.lk > /dev/null
C_SMOKE=$(./bin/larkin run cpp/tests/c-bridge/py_smoke.lk 2>/dev/null)
if [ "$C_SMOKE" != "42" ]; then
  echo "std::C smoke produced '$C_SMOKE', expected 42" >&2
  exit 1
fi
echo "std::C smoke ok (libc abs(-42) = 42)"
echo

echo "== formatter check =="
./bin/larkin fmt --check examples benchmarks
echo

echo "== end-to-end conformance (examples) =="
if [ -f tests/run_examples.py ]; then
  "$PYTHON" tests/run_examples.py
fi

echo
echo "All checks passed."

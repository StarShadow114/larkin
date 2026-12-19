#!/usr/bin/env bash
# One-command CI entry point for the Larkin toolchain.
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

echo "== formatter check =="
./bin/larkin fmt --check examples benchmarks
echo

echo "== end-to-end conformance (examples) =="
if [ -f tests/run_examples.py ]; then
  "$PYTHON" tests/run_examples.py
fi

echo
echo "All checks passed."

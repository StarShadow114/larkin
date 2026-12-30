#!/bin/sh
# Build the C++ compiler line without CMake (the sandbox/toolchain may only
# ship a C++ compiler). CMakeLists.txt is the canonical build description.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OUT="$ROOT/build"
mkdir -p "$OUT"
CXX=${CXX:-g++}
"$CXX" -std=c++17 -O2 -fno-rtti -fno-exceptions -Wall -Wextra \
  -Wno-unused-parameter -I"$ROOT/include" \
  -DLARKIN_CPP_VERSION='"0.3.1-Snapshot1-Phase8"' \
  "$ROOT/src/core.cpp" "$ROOT/src/diag.cpp" "$ROOT/src/lexer.cpp" "$ROOT/src/macros.cpp" \
  "$ROOT/src/imports.cpp" \
  "$ROOT/src/parser.cpp" \
  "$ROOT/src/astdump.cpp" "$ROOT/src/checker.cpp" "$ROOT/src/codegen.cpp" \
  "$ROOT/src/elf.cpp" "$ROOT/src/incremental.cpp" "$ROOT/src/project.cpp" "$ROOT/src/main.cpp" \
  -o "$OUT/larkin-cpp"
echo "built $OUT/larkin-cpp"

# Larkin C++ compiler line — 0.3.1-Snapshot1-Phase2

This directory is the C/C++ rewrite declared at the end of the 0.2.5 formal
release. It is **not** a replacement yet: the Python toolchain in `../larkin/`
is frozen as the golden oracle and remains the runnable compiler.

## Build

```sh
./cpp/build.sh                 # needs only a C++17 compiler (g++ or clang++)
# or, with CMake installed:
cmake -S cpp -B cpp/build-cmake && cmake --build cpp/build-cmake
```

Restricted subset: C++17, `-fno-rtti -fno-exceptions`, no third-party
libraries. Build is warning-clean with `g++ -Wall -Wextra`.

```sh
./cpp/build/larkin-cpp --version
./cpp/build/larkin-cpp dump-tokens examples/hello/src/main.lk
./cpp/build/larkin-cpp dump-tokens --json FILE
./cpp/build/larkin-cpp dump-ast examples/hello/src/main.lk
./cpp/build/larkin-cpp check examples/hello/src/main.lk
./cpp/build/larkin-cpp dump-unit examples/hello/src/main.lk
```

## Layout

```text
cpp/
├── CMakeLists.txt          canonical build description (+ ctest oracle)
├── build.sh                dependency-free build for minimal toolchains
├── include/larkin/
│   ├── core.hpp            Span / Json / Token / DiagnosticBag / Node
│   ├── lexer.hpp           1:1 port of larkin/lexer.py
│   ├── parser.hpp          Snapshot 1 subset of larkin/parser.py
│   ├── checker.hpp         Phase 2 semantic-annotation subset
│   └── codegen.hpp         Phase 2 bytecode backend
└── src/
    ├── core.cpp            tables, diagnostics, deterministic JSON writer
    ├── lexer.cpp           Unicode code-point lexer, 1:1 with Python
    ├── parser.cpp          recursive-descent parser subset
    ├── astdump.cpp         canonical AST field order + dump-ast JSON
    ├── checker.cpp         checker→codegen annotations (subset)
    ├── codegen.cpp         Function-JSON bytecode emitter (subset)
    └── main.cpp            CLI entry point
```

## Golden-oracle discipline

`ci/cpp-oracle.py` compares the C++ line against the Python 0.2.5
implementation over the whole repository corpus. Token streams must match
structurally; `dump-ast` must be byte-identical for ported constructs;
`dump-unit` must emit the same Function JSON as `larkin.codegen.compile_module`.
A file that uses a construct scheduled for a later snapshot is reported as
`SKIP` (exit code 2), never as a fabricated success — see
`ParseResult::unsupported` and `CheckResult::unsupported` / `UnitResult::unsupported`.

Run it after every build:

```sh
python3 ci/cpp-oracle.py
```

It is also wired into `ci/run-tests.sh` and `.github/workflows/ci.yml`.

## What is deliberately missing

Macros/directives, the full checker (qualified calls, field access, type
tests, safe casts, methods, exceptions, pattern matching, generics,
contracts), VM, LSP, lmm, the native machine-code backend and the bare-metal
target. Bilingual diagnostic rendering (155 codes) is likewise a later
snapshot. The detailed per-phase status is in `docs/en/version/v0.3.1.md` and
`docs/zh/version/v0.3.1.md`.

# Larkin C++ compiler line — 0.3.1-Snapshot1-Phase3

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
./cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk -o hello.elf
chmod +x hello.elf && ./hello.elf     # no Python at run time
./cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk --target arm64 -o hello_arm64.elf
./cpp/build/larkin-cpp emit-elf-targets   # amd64 / arm64 / arm32 / amd32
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
│   ├── codegen.hpp         Phase 2 bytecode backend
│   └── elf.hpp             Phase 3 multi-target ELF backend
└── src/
    ├── core.cpp            tables, diagnostics, deterministic JSON writer
    ├── lexer.cpp           Unicode code-point lexer, 1:1 with Python
    ├── parser.cpp          recursive-descent parser subset
    ├── astdump.cpp         canonical AST field order + dump-ast JSON
    ├── checker.cpp         checker→codegen annotations (subset)
    ├── codegen.cpp         Function-JSON bytecode emitter (subset)
    ├── elf.cpp             ELF32/64 headers + 4-target machine-code emitters
    └── main.cpp            CLI entry point
```

## Golden-oracle discipline

`ci/cpp-oracle.py` compares the C++ line against the Python 0.2.5
implementation over the whole repository corpus. Token streams must match
structurally; `dump-ast` must be byte-identical for ported constructs;
`dump-unit` must emit the same Function JSON as `larkin.codegen.compile_module`;
`emit-elf` must produce a native ELF whose stdout/stderr match
`larkin.vm.VM`. `ci/cpp-elf-targets.py` additionally checks ELF headers and
machine-code words for `arm64`, `arm32` and `amd32` (static verification —
this machine has no AArch64/ARM CPU or emulator, and sandboxes commonly
block i386 `int 0x80` with `SIGSYS`).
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
contracts), the full AOT backend (user-function calls, locals, control flow,
runtime integer formatting, monomorphisation, relocations), a CPU/emulator for
native arm64/arm32 execution, VM, LSP, lmm and
the bare-metal target. Bilingual diagnostic rendering (155 codes) is likewise
a later snapshot. The detailed per-phase status is in `docs/en/version/v0.3.1.md` and
`docs/zh/version/v0.3.1.md`.

## CI

The authoritative CI is `.github/workflows/ci.yml` (this script's
`ci/run-tests.sh` is a local offline mirror). The `cpp` job runs on both
`ubuntu-latest` (x86-64) and the native AArch64 runner `ubuntu-24.04-arm`.
Both install `qemu-user-static` so that **all four ELF targets are really
executed** and compared with `larkin.vm.VM`, not just inspected:

```sh
# on the x86-64 runner
python ci/cpp-elf-targets.py --runner arm64=qemu-aarch64-static \
    --runner arm32=qemu-arm-static --runner amd32=qemu-i386-static
# on the AArch64 runner
python ci/cpp-elf-targets.py --runner amd64=qemu-x86_64-static \
    --runner arm32=qemu-arm-static --runner amd32=qemu-i386-static
```

`ci/cpp-oracle.py --elf-target <host-abi>` keeps its Phase 3 run check
aligned with the runner. A configured runner that fails to start or exits
non-zero is a hard failure, never a silent downgrade to the static
instruction-word check. That static fallback exists only for local runs
without QEMU.

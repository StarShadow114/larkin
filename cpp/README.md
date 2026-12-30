# Larkin C++ compiler line — 0.3.1-Snapshot1-Phase8

This directory is the C/C++ rewrite declared at the end of the 0.2.5 formal
release. It is **not a replacement, ever**: the Python toolchain in `../larkin/` is
frozen as the golden oracle and remains the everyday runnable compiler. This
directory is an additive second compiler. The whole Python ecosystem —
including `stdlib/std/py.lk`, `python_api.py`, the VM, LSP, lmm, editors,
examples, docs and tests — is preserved in full; no phase may delete, stub
or weaken any of it. Bare-metal targets simply do not expose host-dependent
modules such as `std::py`.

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
./cpp/build/larkin-cpp run [FILE|DIR]      # compile + execute (project-aware)
./cpp/build/larkin-cpp compile [FILE|DIR] -o app.elf --target amd64
./cpp/build/larkin-cpp compile FILE --asm -o app.s    # GCC -S style listing
./cpp/build/larkin-cpp emit-asm FILE -o app.s --target arm64
./cpp/build/larkin-cpp build [-o OUT] [--verbose] [--bare]  # *.config.lk + cache + QEMU
./cpp/build/larkin-cpp task --list         # or: task hello
./cpp/build/larkin-cpp emit-kernel FILE -o kernel.elf --target amd64|bare-amd64
./cpp/build/larkin-cpp emit-kernel-unit UNIT.json -o kernel.elf
./cpp/build/larkin-cpp dump-tokens examples/hello/src/main.lk
./cpp/build/larkin-cpp dump-tokens --json FILE
./cpp/build/larkin-cpp dump-ast examples/hello/src/main.lk
./cpp/build/larkin-cpp check examples/hello/src/main.lk
./cpp/build/larkin-cpp dump-unit examples/hello/src/main.lk
./cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk -o hello.elf
chmod +x hello.elf && ./hello.elf     # no Python at run time
./cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk --target arm64 -o hello_arm64.elf
./cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk --target bare-arm64 -o k64.elf
qemu-system-aarch64 -M virt -cpu cortex-a57 -m 64 -kernel k64.elf -nographic -serial mon:stdio
./cpp/build/larkin-cpp emit-elf-targets   # 4 Linux + 2 bare-metal targets
./cpp/build/larkin-cpp emit-kernel cpp/tests/kernel/main.lk -o kernel.elf
./cpp/build/larkin-cpp emit-kernel cpp/tests/kernel/main.lk \
    --target bare-amd64 -o kernel-bare.elf
./cpp/build/larkin-cpp emit-obj cpp/tests/c-bridge/main.lk -o main.o
gcc -c -O2 cpp/tests/c-bridge/bridge.c -o bridge.o
gcc bridge.o main.o -o cbridge && ./cbridge    # c_show: 42
```

## Layout

```text
cpp/
├── CMakeLists.txt          canonical build description (+ ctest oracle)
├── build.sh                dependency-free build for minimal toolchains
├── include/larkin/
│   ├── core.hpp            Span / Json / Token / DiagnosticBag / Node
│   ├── lexer.hpp           1:1 port of larkin/lexer.py
│   ├── macros.hpp          inner attributes + declarative token macros
│   ├── imports.hpp         import-interface resolution
│   ├── parser.hpp          Snapshot 1 subset of larkin/parser.py
│   ├── checker.hpp         Phase 2 semantic-annotation subset
│   ├── codegen.hpp         Phase 2 bytecode backend
│   ├── elf.hpp             Phase 3/4 multi-target + bare-metal ELF backend
│   ├── project.hpp         1:1 port of project discovery / *.config.lk tasks
│   ├── incremental.hpp     1:1 port of BuildCache / SHA-256 source hashing
│   └── opcodes_gen.hpp     GENERATED from spec/opcodes.yml (Phase 7)
└── src/
    ├── core.cpp            tables, diagnostics, deterministic JSON writer
    ├── lexer.cpp           Unicode code-point lexer, 1:1 with Python
    ├── macros.cpp          1:1 port of larkin/macros.py (preprocess + expand)
    ├── imports.cpp         module-table scan, import binding, exported types
    ├── parser.cpp          recursive-descent parser subset
    ├── astdump.cpp         canonical AST field order + dump-ast JSON
    ├── checker.cpp         checker→codegen annotations (subset)
    ├── codegen.cpp         Function-JSON bytecode emitter (uses generated ISA enum)
    ├── elf.cpp             ELF32/64 headers + 6-target + ET_REL emitters
    ├── project.cpp         *.config.lk reader + project discovery
    ├── incremental.cpp     BuildCache port: manifest, objects, hit/miss
    └── main.cpp            CLI entry point (run/compile/build/task + dump/emit)
```

## Golden-oracle discipline

`ci/cpp-oracle.py` compares the C++ line against the Python 0.2.5
implementation over the whole repository corpus. Token streams must match
structurally; `dump-ast` must be byte-identical for ported constructs;
`dump-unit` must emit the same Function JSON as `larkin.codegen.compile_module`;
`emit-elf` must produce a native ELF whose stdout/stderr match
`larkin.vm.VM`. Phase 6 adds `emit-kernel`: every compiled function is linked into one image
with a real stack frame, local slots, internal calls, jumps, arithmetic and
comparisons. `ci/cpp-kernel.py` compares the amd64 ELF's stdout with the
Python VM oracle, inspects the ELF32 multiboot image and (when QEMU is
present) boots it and checks the serial output against `cpp/tests/kernel/`.
`emit-elf` and the six earlier targets are unchanged.

`ci/cpp-cbridge.py` links the `emit-obj` output with real C code using gcc,
runs it and asserts `c_show: 42`; it also inspects `ET_REL`, the symbol table
and the two `R_X86_64_PLT32` relocations with `readelf`. On the Python line,
`std::C` (`stdlib/std/C.lk`) reaches libc through `std::py` + `ctypes` and is
smoke-tested by `cpp/tests/c-bridge/py_smoke.lk`.

`ci/cpp-elf-targets.py` additionally
checks ELF headers and machine-code words for all six targets. Locally
without QEMU it uses static verification (this machine has no AArch64/ARM
CPU or emulator, and sandboxes commonly block i386 `int 0x80` with
`SIGSYS`); on GitHub Actions every target is really executed or booted.
A file that uses a construct scheduled for a later snapshot is reported as
`SKIP` (exit code 2), never as a fabricated success — see
`ParseResult::unsupported` and `CheckResult::unsupported` / `UnitResult::unsupported`.

Run it after every build:

```sh
python3 ci/cpp-oracle.py
```

It is also wired into `ci/run-tests.sh` and `.github/workflows/ci.yml`.

## What is deliberately missing

The C++ front end now ports the lexer, parser, macro preprocessor, import
interface resolution, checker annotations and bytecode backend for the whole
0.2.5 corpus: qualified calls,
field access with inheritance, runtime type tests and safe casts, class/impl/
team methods and virtual `init`, exceptions with handlers and finally,
`MatchExpr`, `DoWhileExpr`, `defer` lowering, generics/monomorphisation,
subcategories, closures and contracts. `ci/cpp-oracle.py` compares all 215
corpus files with 0 mismatches (215 token streams, 177 ASTs, 80 bytecode
units); files with diagnostics are reported as SKIP rather than a fake
success.

`ci/cpp-frontline.py` classifies all 215 corpus files so that no gap can
hide behind a skip: 80 oracle matches, 86 extra C++ units without a
standalone Python oracle, 31 diagnostic files, 5 declared later-snapshot
gaps (destructuring bindings/`together`, destructuring `for`, cross-module
return-type inference and extern declarations) and 13 negative diagnostic
cases.

Still missing: bilingual diagnostic rendering (155 codes), the language
additions needed to write a real kernel (`volatile`, raw pointers, inline
`asm`, `no_std` / `no_main`, `#[link_section]`, `extern fn`, interrupts,
framebuffer), and the VM, LSP and lmm on the C++ line — those live on the
Python toolchain and are out of scope for this compiler line. The detailed
per-phase status is in `docs/en/version/v0.3.1.md` and
`docs/zh/version/v0.3.1.md`.

## Phase 7 — one ISA declaration

`spec/opcodes.yml` (in the repository root) declares all 83 opcodes once.
`tools/gen-opcodes.py` generates `cpp/include/larkin/opcodes_gen.hpp`, which
`codegen.cpp` now includes instead of keeping its own `enum Op`, plus the
bilingual `docs/{en,zh}/aot-coverage.md` report. Its "AOT supported" column
is computed from the `case` labels of `Translator::run` in `elf.cpp`; no
second list is maintained. `ci/aot-parity.py` fails if the Python VM tables,
the generated enum, a required L0 `case`, or any derived file drifts, then
runs `ci/cpp-kernel.py` as a byte-for-byte VM-vs-ELF differential suite.

`spec/config-schema.yml` and the root `larkin.config.lk` play the same role for
project configuration: `tools/gen-config-spec.py` generates
`larkin/config_keys_gen.py` and the `project.yml` compatibility view;
`ci/config-parity.py` guards them. Graphics and `core`/`bare` stdlib tiers
move to Phase 9.

## Phase 8 — the kernel heap and the first L1 layer

`emit-kernel` images now map a fixed R/W heap at `vaddr + 0x80000`:
`p_memsz` extends the single `PT_LOAD` past `p_filesz`, so the ELF loader
zero-fills 64 KB. A bump offset at `heap_base + 0`, global slots in the
first page, and aggregates from `heap_base + 0x1000`. `Backend::set_heap`
passes the address to `KernelAmd64Backend` and `KernelBareAmd64Backend`.

Eleven L1 opcodes emit real machine code on both kernel backends:
`MAKE_ARRAY` / `MAKE_TUPLE` / `MAKE_STRUCT`, `INDEX` / `INDEX_SET`,
`TUPLE_GET` / `FIELD_GET` / `FIELD_SET`, `GLOBAL_GET` / `GLOBAL_SET` and
`JUMP_IF_NOT_NIL`. `cpp/tests/kernel/aggregate.lk` is the differential
corpus for the seven the front end can generate; four more await front-end
support for their syntax. `spec/opcodes.yml` was not edited — the generated
enum and coverage report followed the new `case` labels automatically:
43/83 opcodes in AOT, gap 40 (L1 14, L2 26).

## Phase 8 follow-up — front-end parity

The four L1 cases that previously had machine code but no corpus now have
both. `parser.cpp` parses struct literals; `checker.cpp` records struct field
order and annotates `FieldAccess`; `codegen.cpp` emits `MAKE_STRUCT` (qualified
type name), `TUPLE_GET` / `FIELD_GET` / `FIELD_SET` exactly like the Python
codegen. `cpp/tests/kernel/field.lk` and `ops.lk` add differential coverage
for these plus `POW`, identity `CAST` and `UNWRAP` (46/83 at that point).
Type names in expression position are an honest `unsupported` skip, so the
oracle stays at 0 mismatches.

## Phase 10 — 68/83 opcodes, heap headers, ranges, Long, ASSERT

Every heap block now carries `meta = (len << 8) | tag` at `element_base - 8`,
which enables runtime-length operations without changing `INDEX`/`FIELD_*`.
`elf.cpp` implements the 13 Long L2 opcodes by reusing the integer pipelines
(honest boundary: signed 64-bit, not arbitrary precision), `MAKE_RANGE` /
`ITER_NEW` / `ITER_NEXT` on both kernel backends, and a halting `ASSERT` trap.
`parser.cpp` / `checker.cpp` / `codegen.cpp` now port `contract_assert` so the
ASSERT path is really exercised. New corpora: `long.lk`, `range.lk`,
`contract.lk` (11 kernel files total). Generated coverage: **68/83**, gap 15,
0 mismatches; `spec/opcodes.yml` untouched.

## Phase 9 — cache, bare config, managed pointers

`cpp/src/incremental.cpp` ports `larkin/incremental.py::BuildCache` and
`modules.py::source_hash` (SHA-256, manifest, `<cache_dir>/cpp` isolated
domain, `objects/<key>.json`, hit/miss under `--verbose`). `spec/config-schema.yml`
and `*.config.lk` gain a `bare` section (`target`, `qemu`, `serial`,
`framebuffer`) and a `boot` task; `project.cpp` and `larkin/project.py` both
read it. `build --bare` emits the declared bare-metal ELF and boots it with
the declared QEMU command (serial captured to a log), honest skip otherwise.
`codegen.cpp` + `elf.cpp` add the five managed-pointer opcodes on both
kernel backends, matching the VM's `PtrVal` semantics. `cpp/tests/kernel/ptr.lk`
proves it; generated AOT coverage was 51/83 at that point.
`spec/opcodes.yml` untouched, as required by the sync mechanism.

## CLI parity

`cpp/src/project.cpp` ports the discovery/task/entry surface of
`larkin/project.py` + `config_dsl.py`; `main.cpp` shares `compile_source`
across `run`, `compile`, `build` and `task`. `ci/cpp-cli.py` compares each
command with the frozen Python VM on both C++ Actions runners (x86-64
execution is an honest skip on the native arm64 runner). This is CLI parity,
**not** a full `larkin/build.py` port: incremental caching, multi-module
linking, LKO/nestle, formatter, LSP and lmm stay Python-side.

## CI

The authoritative CI is `.github/workflows/ci.yml` (this script's
`ci/run-tests.sh` is a local offline mirror). The `cpp` job runs on both
`ubuntu-latest` (x86-64) and the native AArch64 runner `ubuntu-24.04-arm`.
Both install `qemu-user` plus `qemu-system-arm` / `qemu-system-x86` so that
**all six ELF targets are really executed or booted** and compared with
`larkin.vm.VM`, not just inspected:

```sh
# on the x86-64 runner (plus --boot for the two bare-metal kernels)
# --boot 'bare-arm64=qemu-system-aarch64 -M virt -cpu cortex-a57 -m 64 -kernel {elf} -nographic -serial mon:stdio'
# --boot 'bare-amd64=qemu-system-x86_64 -m 64 -kernel {elf} -nographic -serial mon:stdio' 
python ci/cpp-elf-targets.py --runner arm64=qemu-aarch64 \
    --runner arm32=qemu-arm --runner amd32=qemu-i386
# on the AArch64 runner
python ci/cpp-elf-targets.py --runner amd64=qemu-x86_64 \
    --runner arm32=qemu-arm --runner amd32=qemu-i386
```

`ci/cpp-oracle.py --elf-target <host-abi>` keeps its Phase 3 run check
aligned with the runner. A configured runner that fails to start or exits
non-zero is a hard failure, never a silent downgrade to the static
instruction-word check. That static fallback exists only for local runs
without QEMU.


## --asm (assembly listing)

`compile --asm` and `emit-asm` produce a readable assembler listing for each
of the six ELF targets, in the spirit of GCC's `-S`. The listing is **not**
disassembled from the ELF: a textual `Backend` is driven by the same
`Translator` that emits machine code, so instructions, constant labels
(`.LC0`…) and the syscall sequence come straight from the compiled unit.
Output is `<source>.s` by default and the command prints a JSON summary with
the target, function count and instruction count.

`ci/cpp-asm.py` checks all six listings (mnemonic whitelist, label
consistency, instruction count) and, on an x86-64 host, assembles the amd64
listing with the real system `gcc -c` and validates the resulting ET_REL /
EM_X86_64 object. On the native AArch64 runner that real-assembler check is
an honest static-only skip, since its gcc cannot assemble x86-64 text.

## std::osdev — a tiny OS across architectures

`../stdlib/std/osdev.lk` wraps the startup prologue every bare-metal target
needs (stack, interrupt masking, serial controller, halt loop) behind four
calls: `boot`, `arch`, `serial`, `halt`. The checker rewrites `osdev::*` to
three builtins (`_osdev_boot`, `_osdev_arch`, `_osdev_halt`); `cpp/src/elf.cpp`
lowers them per target and adds the compile-time architecture string to
rodata. `../examples/osdev-tiny/` is the reference OS — 2 files, 8 lines —
checked by `ci/osdev-budget.py` across six targets, including real QEMU boots
of both bare images on GitHub Actions. See `docs/en/osdev.md`.

### osdev architecture subpackages

`../stdlib/std/osdev/{amd64,amd32,arm64,arm32}.lk` declare one shared
12-hook API for UART, pmm/vmm/mmu, the exception table, panic, halt,
runtime MMIO and the framebuffer. The parent `std::osdev` re-exports it;
`bare.target` selects which machine code `cpp/src/elf.cpp` emits (`lidt` +
IDTR / `msr vbar_el1` + vector table, COM1 port I/O / PL011 MMIO).
`ci/osdev-isa.py` derives and checks the AArch64 encodings. `pmm_alloc`,
`vmm_map` and `mmu_init` now lower on bare-amd64 to real frame allocation,
a PDE write and `mov cr3/cr4/cr0` (CR4.PSE, CR0.PG, prefetch flush),
verified by an 8-line mm kernel against the VM oracle and QEMU on Actions.

`mmio_write` / `mmio_read` are runtime physical-address operations
(`mov [edx], eax` / `str x0, [x1]`), `fb_init` clears the VGA text buffer
with `rep stosd`, and `fb_put` computes the cell address at runtime. The
256 IDT gates are real 0x8E interrupt gates with a halt stub and 8259 PIC
remapping. `cpp/tests/osdev/fb.lk` is the one-source/two-architecture
differential corpus, checked by `ci/osdev-isa.py` on both backends.

`BareArm64Backend` also lowers `pmm_alloc`, `vmm_map` and `mmu_init` to
real EL1 code on the single-function `emit-elf` path: a scratch-RAM bump
allocator, a runtime `va>>21` page-table descriptor store and
`msr ttbr0_el1/tcr_el1/mair_el1` + `mrs/orr/msr sctlr_el1` + `isb`.
`cpp/tests/osdev/mm64.lk` is its differential corpus; the derived A64
words are checked by `ci/osdev-isa.py`. i386 mm remains on `emit-kernel`
(`KernelBareAmd64Backend`).

## Diagnostics, `new`, `panic`, prebuilt releases

`cpp/include/larkin/diag.hpp` + `cpp/src/diag.cpp` port the Rust-style
`Renderer` / `I18n` over the same bilingual message tables, with
`--lang`, `--color auto|always|never`, `--expected-error CODE`,
`NO_COLOR`, source excerpts, notes and footers. The machine-readable JSON
channel on stdout is preserved for the oracle harness; human diagnostics go
to stderr. `larkin-cpp new NAME [-d DIR]` scaffolds a project whose
authoritative config uses the `*.config.lk` suffix. `panic(msg)` lowers to
a rendered R0006 report in rodata, writing to fd 2 / serial before a
nonzero exit or halt.

Prebuilt binaries are built by `.github/workflows/release.yml` on native
amd64 and arm64 runners and installed by `tools/install-release.sh` with
sha256 verification. The static site lives in `site/` and is deployed by
`.github/workflows/pages.yml`.

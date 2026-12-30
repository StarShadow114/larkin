# Larkin

**Larkin** is a statically typed, systems-oriented programming language with
optional type annotations, expression-oriented syntax, first-class incremental
compilation, bilingual (English / 中文) diagnostics, and a self-hosted bytecode
virtual machine.

This repository contains the complete toolchain, written from scratch for this
project — no existing Larkin/Ember code was used.

> **Status:** the language, compiler, runtime, incremental build system,
> formatter, diagnostics, header preprocessor, type subcategories, multi-file
> imports, lazy initialization, documentation and test suites in this repository
> are the reference implementation. The current version is **v0.2.5**, the
> formal release on `develop` and the last one of the Python / bytecode-VM
> line. See [What's new in v0.2.5](docs/en/version/v0.2.5.md) for this release
> and its [declared route change](#post-025-the-route-change-03), and
> [What's new in v0.2.4](docs/en/version/v0.2.4.md) for the previous formal
> release. Features that are intentionally not implemented
> are listed explicitly in [docs/en/faq.md](docs/en/faq.md) and
> [docs/zh/faq.md](docs/zh/faq.md).

## Quick start

```bash
# from the repository root
./bin/larkin --version
./bin/larkin run examples/hello/src/main.lk     # compile + execute
./bin/larkin build                              # uses ./project.yml
./bin/larkin check examples/hello/src/main.lk   # type-check only
./bin/larkin fmt --check                        # verify formatting
./bin/larkin test                               # run @test functions
./bin/larkin build --verbose                    # per-unit cache hit/miss
./bin/larkin debug examples/hello/src/main.lk   # gdb-like debugger
./bin/larkin lko examples/hello -o hello.lko    # hexadecimal bytecode output
./bin/larkin nestle examples/hello -o hello.nestle.lko
./bin/larkin decompile hello.lko                # FlowerLarkin decompiler
./bin/larkin lmm list                           # installed third-party packages
./bin/larkin task hello                       # run a named task from project.yml
./bin/lmm search mathx                          # standalone package manager
./bin/larkin lmm add vas@1.0.1                  # VirtualASM extension package (`vas`)
```

Third-party packages are declared in `project.yml` (`packages: mathx: "1.0.0"`)
and installed automatically into `.larkin-venv/`; see
[docs/en/lmm.md](docs/en/lmm.md) and the registry repository
[StarShadow114/larkin-packages](https://github.com/StarShadow114/larkin-packages).

Install the `larkin` executable on your `PATH`:

```bash
./tools/install.sh                 # symlink to /usr/local/bin/larkin
# or: pip install -e .             # provides the `larkin` console script
```

A minimal program:

```larkin
fn main() -> Void {
    let xs = [1, 2, 3, 4, 5]
    let doubled = map(xs, double)
    print(doubled[0])
    print(len(doubled))
}

fn double(x: Int) -> Int { x * 2 }
```

## Implementation route: **A — self-hosted bytecode VM**

The specification offers three routes. Larkin deliberately chose **route A**
(a bytecode VM, optionally JIT-able) for the 0.2.x reference implementation.
**0.2.5 is the final release of that route**: the "will not switch" decision is
formally withdrawn in favour of the [post-0.2.5 route change](#post-025-the-route-change-03).

| Route | Why / why not |
|---|---|
| **A. Bytecode VM** ✅ | Chosen. No native toolchain/LLVM dependency, fully deterministic, portable to any host with Python 3, and gives the runtime full control over value layout, call stacks and rich runtime error traces — exactly what a language whose selling point is *friendly diagnostics* needs. Incremental caching is per-module bytecode, which is easy to serialise and validate. |
| B. LLVM native codegen | Rejected **for 0.2.x**: heavy external dependency and long build times, which contradicted the "fast incremental compilation" design goal. Reopened for 0.3 as a native machine-code backend. |
| C. C backend (`cc`) | Rejected **for 0.2.x**: the C toolchain became a required dependency and runtime stack traces were harder to make precise. Reopened for 0.3 as part of the C/C++ compiler rewrite. |

The `native` build target in `project.yml` still produces a **self-contained
executable** — a Python zipapp that embeds the VM, the bytecode and the message
tables. It runs anywhere `python3` exists, but it is *not* machine code. This is
stated honestly in the docs rather than pretending to be an LLVM backend.

The compiler itself can be packaged as real ELF executables for four Linux
ABIs (`arm64`, `arm32`, `amd64`, `i386`) with
`python3 tools/build-compiler-elf.py`: each is a statically linked native C
launcher with the complete compiler embedded, requiring only a Python 3.8+
interpreter at run time. Pass the hidden `--langdebug` flag to any subcommand
for timestamped phase/cache/import/link diagnostics and automatic Python stack
dumps when a command hangs. See `docs/en/version/v0.2.2.md` for details.

## Implementation language: **Python 3.12, standard library only**

* **No third-party dependencies** (a hard engineering rule of this project):
  even the YAML subset parser used for `project.yml` and `messages/*.yml` is
  implemented in `larkin/yamlparse.py`.
* Python makes the compiler itself portable and trivially inspectable, which
  matters for a language whose diagnostics must be explained and extended.
* The VM is a straightforward stack machine; performance is adequate for the
  teaching/tooling use cases route A is meant for.

## Post-0.2.5: the route change (0.3)

With 0.2.5 the Python / route A line is complete. The next line changes the
**implementation language and the code-generation target**, not the language
users write:

* **Compiler rewrite in C/C++.** The `larkin/` Python package is rewritten
  one-for-one against the existing module structure (`lexer`, `parser`,
  `checker`, `codegen`, `vm`, `lsp`, `lmm`, …). Syntax and semantics are
  unchanged: the existing 1000+ unit tests, 217 integration tests, 145×2
  diagnostic snapshots and 30 example projects become the **golden reference**
  that the new compiler must match, including bilingual diagnostic wording.
* **Two backends from one IR.** A bytecode backend keeps the deterministic VM
  for development; a new native backend emits x86-64 machine code and links
  real ELF executables. The `native` zipapp remains available for compatibility.
* **The bare-metal goal.** Larkin should be able to do what C does for Linux:
  write a kernel that boots under QEMU without a host OS. This requires a
  `no_std` / `no_main` mode, raw pointers, `volatile`, inline `asm`,
  `#[link_section = "..."]`, `extern fn`, a linker script and a `crt0` entry.
  Graphics (VGA text mode → framebuffer) follows the boot milestone.
* **Staged plan.** Phase 0 freezes this release as the oracle; Phase 1 is
  C++ lexer/parser; Phase 2 checker + bytecode backend; Phase 3 ELF backend;
  Phase 4 bare-metal QEMU boot; Phase 5 C ABI bridge on both lines; Phase 6
  linked-kernel AOT subset (functions, locals, control flow); Phase 7
  single-source ISA/config parity; Phase 8 clearing the L1 AOT gap (arrays,
  tuples, structs, globals); Phase 9 graphics and standard-library tiers
  (`core` / `alloc` / `io` / `bare`).
* **The Python ecosystem is preserved, never retired.** The C/C++ line is
  **additive, not a replacement**. Everything in `larkin/` stays: the Python
  compiler, bytecode VM, incremental cache, bilingual diagnostics and message
  tables, formatter, debugger, `lko`/`nestle`/FlowerLarkin decompiler, LSP,
  `lmm` and `.larkin-venv`, all of `stdlib/std/` (including **`std::py`** and
  `larkin/python_api.py` for the bidirectional Larkin–Python bridge), the
  LazyVim and VSCode extensions, `tools/build-compiler-elf.py`, the 30 example
  projects, the 68 symmetric bilingual documents and the whole test suite.
  No phase may delete, stub out or weaken any of it. The Python line remains
  the golden oracle **and** the everyday toolchain; `cpp/` is a second
  compiler reading the same language and emitting to new targets. `no_std`
  / bare-metal targets simply do not *expose* host-dependent modules such as
  `std::py` — that is a per-target capability boundary, not a removal.

This decision deliberately reverses the "route A will not switch" and
"Python 3.12, standard library only" **exclusivity** rules recorded above:
what is withdrawn is the claim that no other route may ever exist, not the
Python implementation itself. 0.2.5 keeps those rules intact as the last
fully Python, fully bytecode release, and that release stays supported
alongside the 0.3 line.

**Phases 1–8 are now live** as `0.3.1-Snapshot1-Phase8` under `cpp/`: a
warning-clean restricted C++17 lexer + parser subset, a semantic annotation
subset, a bytecode backend and a **six-target ELF AOT backend** (amd64 /
arm64 / arm32 / amd32 for Linux, plus `bare-arm64` / `bare-amd64` freestanding
kernels; no linker, assembler, libc or cross toolchain — ELF headers and
machine code are emitted byte by byte). Subcommands: `dump-tokens` /
`dump-ast` / `check` / `dump-unit` / `emit-elf` / `emit-elf-targets`.

`cpp/build/larkin-cpp emit-elf examples/hello/src/main.lk -o hello.elf`
produces a native executable that prints `hello, larkin` with no Python at
run time. With `--target bare-arm64` or `--target bare-amd64` it produces a
kernel that `qemu-system-… -kernel` boots straight to a serial port.
`cpp/build/larkin-cpp emit-kernel FILE -o kernel.elf` links every compiled
function into one amd64 / bare-amd64 image; `emit-kernel-unit UNIT.json`
consumes a bytecode unit from the Python oracle. `ci/aot-parity.py` now
reports **83/83 declared opcodes in AOT, computed gap 0**, with
`spec/opcodes.yml` as the single source and `ci/cpp-runtime-opcodes.py`
proving the last 14 opcodes against the VM on both kernel backends.

`ci/cpp-oracle.py` and `ci/cpp-elf-targets.py` check all of it against the
frozen Python toolchain over a 215-file corpus (215 token streams, 178 ASTs,
80 bytecode units and 18 native amd64 ELF runs match; 108 images emitted
across six targets; 0 mismatches; diagnostic snapshots are reported as
skips). `ci/cpp-frontline.py` audits the remaining boundary — every positive
example now produces a C++ unit, with no undeclared gaps. `compile --asm`
(or `emit-asm`) emits GCC `-S`-style assembly for all six targets from the
same translator, verified by `ci/cpp-asm.py` including a real `gcc -c` on
x86-64. GitHub Actions runs the full matrix on x86-64 and native AArch64
runners, boots both bare-metal kernels in real QEMU, and gates on all jobs
succeeding.
Phase 21 lands AArch64 memory management: `pmm_alloc`, `vmm_map` and
`mmu_init` on `bare-arm64` emit real `TTBR0_EL1` / `TCR_EL1` / `MAIR_EL1`
/ `SCTLR_EL1` code with an `isb`, plus a runtime page-table write, on the
plain `emit-elf` path. `ci/osdev-isa.py` derives every new instruction word
from the A64 encoding rules. A newer runner libstdc++ also forced an
explicit `<vector>` include in `cpp/src/project.cpp`.

Phase 20 expands `std::osdev` to 12 shared hooks: runtime MMIO read/write,
framebuffer setup and character output join the four architecture
subpackages, with real i386 / AArch64 machine code on both bare backends,
genuine 0x8E IDT gates with a halt stub and 8259 PIC remapping.
`cpp/tests/osdev/fb.lk` is a one-source/two-architecture differential
corpus. The 2-file, 8-line reference OS is unchanged; `spec/opcodes.yml`
untouched, AOT gap 0 (83/83).

Phase 19 is an experience-parity release. `larkin-cpp` now renders the same
Rust-style bilingual coloured diagnostics as the Python line (error /
warning / note / expected error / runtime error, `--lang`, `--color`,
`NO_COLOR`, source excerpts with carets, explanations, help and footers),
gains `new NAME`, and implements `panic(Wrongmessage: Any) -> Void` as a real
language builtin whose R0006 report is baked into the AOT image. `.config.lk`
is a **suffix**, not a filename: `larkin.config.lk` is the authoritative
root config and discovery accepts any `*.config.lk`. `std::osdev` mm
components (`pmm_alloc`, `vmm_map`, `mmu_init`) now emit real CR3/CR4/CR0
machine code on bare-amd64. A black-and-white animated site in `site/` is
published by `.github/workflows/pages.yml`, and `.github/workflows/release.yml`
plus `tools/install-release.sh` deliver prebuilt amd64 / arm64 binaries with
sha256 verification. `ci/site-check.py` and `ci/cpp-diagnostics.py` guard
all of it; `spec/opcodes.yml` untouched, AOT gap 0 (83/83).

`std::osdev` now wraps the startup prologue that every bare-metal
architecture needs (stack, interrupt masking, serial console, halt loop), so
`examples/osdev-tiny/` is a complete OS in **2 files and 8 lines** that boots
on both i386 multiboot and AArch64 QEMU `virt`. `ci/osdev-budget.py` enforces
the <= 3 files / <= 20 lines budget, checks six targets and boots both bare
images in real QEMU on GitHub Actions; see `docs/en/osdev.md`.

Phase 8 clears the first layer of the computed gap. The kernel image now
has a real **R/W heap**: `p_memsz` extends the single `PT_LOAD` past
`p_filesz` so the ELF loader zero-fills a 64 KB bump-allocation region, and
`emit-kernel` gives both kernel backends its fixed address. `MAKE_ARRAY`,
`MAKE_TUPLE`, `MAKE_STRUCT`, `INDEX`, `INDEX_SET`, `TUPLE_GET`, `FIELD_GET`,
`FIELD_SET`, `GLOBAL_GET`, `GLOBAL_SET` and `JUMP_IF_NOT_NIL` all emit real
machine code on amd64 and bare-amd64 (i386), with global names mapped to
heap slots by the translator. `cpp/tests/kernel/aggregate.lk` is the
byte-for-byte VM-vs-ELF differential corpus for the seven constructs the C++
front end can already generate; the remaining four have machine code ready
and wait on front-end support for their syntax. No `spec/opcodes.yml` edit
was needed for any of this — the coverage report and C++ enum simply followed
the new `case` labels. AOT: 43/83 opcodes, gap 40 (L1 14, L2 26).

Phase 10 clears 17 more items of the computed AOT gap: Long arithmetic
(13 L2 opcodes), ranges/iterators (`MAKE_RANGE`/`ITER_NEW`/`ITER_NEXT`),
`ASSERT` with `contract_assert` now ported through parser → checker → codegen,
and heap block headers `(len<<8)|tag` for runtime-length operations.
`spec/opcodes.yml` is still untouched; the generated bilingual coverage moved
51 → **68/83** automatically. Honest boundary: AOT Long is signed 64-bit, not
the VM's arbitrary precision; the remaining 15 need a small AOT runtime.

Phase 9 ports `larkin/incremental.py::BuildCache` 1:1 to
`cpp/src/incremental.cpp` (SHA-256 source hashing, manifest, per-unit cached
objects, hit/miss under `--verbose`, isolated `<cache_dir>/cpp` domain), adds
the `bare` section to `spec/config-schema.yml` / `*.config.lk` / both project
readers, and teaches `build --bare` to boot the declared QEMU command. Five
managed-pointer opcodes (`&x`, `*p`, `*p = v`) now work identically in the VM
and both AOT kernel backends; `spec/opcodes.yml` remains untouched and the
generated coverage report moved to 51/83 automatically.

The C++ line also mirrors the Python CLI's project surface: `cpp/src/project.cpp`
ports `*.config.lk` discovery and task/entry resolution, and `larkin-cpp` now
has `run` (file, directory or project discovery), `compile`, `build` and
`task` on a shared `compile_source` pipeline; `ci/cpp-cli.py` checks each
against the frozen VM on both Actions runners. Full `larkin/build.py`
(incremental cache, multi-module link, packaging) and LSP/lmm remain
Python-side responsibilities — one language, two compilers, one oracle.

A Phase 8 follow-up closes the four "machine code ready, no corpus" cases:
the C++ front end now parses `Cell { v: 17 }`, annotates field/tuple access
and emits `MAKE_STRUCT` / `TUPLE_GET` / `FIELD_GET` / `FIELD_SET` byte-identically
to the Python codegen; `field.lk` and `ops.lk` prove it (plus `POW`, identity
`CAST` and `UNWRAP`). AOT: 68/83, gap 15, eleven kernel corpus files, 0
mismatches. `spec/opcodes.yml` remains untouched throughout.

Phase 7 makes the **language and the AOT share one declaration**.
`spec/opcodes.yml` is the single source of truth for the 83-opcode ISA;
`tools/gen-opcodes.py` derives `cpp/include/larkin/opcodes_gen.hpp` (which the
C++ emitter now consumes) and the bilingual `aot-coverage.md` report, whose
"AOT supported" column is *computed* from the `case` labels in
`cpp/src/elf.cpp`. `ci/aot-parity.py` fails if the Python VM tables, the C++
enum, a required L0 `case` or any derived file drifts, then runs the
differential suite (VM vs native ELF, byte-for-byte). `*.config.lk` is rebuilt
as the project's authoritative config, with `spec/config-schema.yml` driving
`larkin/config_keys_gen.py` and a generated `project.yml` compatibility view;
`ci/config-parity.py` guards it. One declaration, everything else derived.

Phase 6 turns the AOT subset into something **you can actually write a kernel
with**: `larkin-cpp emit-kernel` links all compiled Larkin functions into one
image with a real stack frame, local slots, internal `call rel32`, conditional
and unconditional `jmp rel32`, and arithmetic/comparison opcodes. Targets:
`amd64` (Linux syscall) and `bare-amd64` (multiboot, COM1). `ci/cpp-kernel.py`
runs the amd64 ELF against the frozen Python VM oracle, checks the ELF32
multiboot image, and boots it in QEMU on the Actions runner. The earlier
six-target `emit-elf` path is unchanged.

Phase 5 adds **C/C++ interoperability on both lines without replacing anything**:
`std::C` (`stdlib/std/C.lk`) reaches shared libraries on the Python line via
`std::py` + `ctypes`, while `extern "C" fn` and `larkin-cpp emit-obj` emit a
relocatable ELF64 object exporting `larkin_main` that gcc links with real C
code. `ci/cpp-cbridge.py` and the Actions matrix verify `c_show: 42`; see
[C and C++ Interoperability](docs/en/c-interop.md).

See [What's new in v0.3.1](docs/en/version/v0.3.1.md)
for the mapping and status. The `./bin/larkin` toolchain described everywhere
else in this README is still the Python 0.2.5 reference implementation.

## Feature overview

* **Lexer/parser**: all literals (dec/hex/binary ints, floats, chars, escapes,
  raw and multiline strings), nested block comments, doc comments (`///`),
  attributes (`@inline`, `@deprecated(...)`, `@test`) and compiler directives
  (`#cfg(target: "linux")`), optional semicolons, full operator precedence.
* **The `[ ]` triple meaning**: indexing, half-open slicing, array literals and
  array types, and generic arguments — with a documented speculative-parse
  disambiguation algorithm and boundary cases (see `docs/en/brackets.md`).
* **Type system**: `Int`, `Float`, `Bool`, `Char`, `Str`, `Void`, `Any`,
  arrays, tuples, function types, structs, enums, traits/impls, optionals
  (`T?`, `nil`, postfix `!`), explicit casts (`as`) and **no implicit numeric
  conversion**. Generics are monomorphised; `impl` blocks and methods may
  declare their own type parameters (`impl Box[T]` blocks and methods such as `map[U]`).
* **Header definitions**: `#let` compile-time keys in `.lk` headers and companion
  `.lki` files, with reserved keys (`test`, `entry`, `no_std`, `lang`), custom
  `cfg("key")` queries and dedicated E07xx/W07xx diagnostics. A test file marked
  with `head_define::test` no longer crashes `larkin run` (E0201 instead) and is
  picked up by `larkin test`.
* **Type subcategories**: `Int::Signed`, `Int::Unsigned`, `Float::Finite`,
  `Float::Infinite`, `Str::Utf8`, `Str::Raw`, nested and custom
  (`impl Foo::Bar`) subcategories with implicit upcasts, explicit downcasts and
  monomorphisation-aware identity.
* **Multi-file development**: five import forms, `::`/`.` path equivalence,
  directory modules (`mod.lk`), project-root resolution and E0501–E0504 import
  diagnostics with the full cycle chain.
* **Lazy initialization**: `lazy fn` / `let` / `mut` / `import`, module-level
  `let`/`mut` globals, and a VM one-shot state machine with thread-safe
  first-access semantics and E0801 cycle detection.
* **Borrow checker (0.2.4)**: `&x` / `&mut x` borrows with scope-inferred
  lifetimes, `move` ownership transfer and E4001–E4006 diagnostics; static
  rules over managed pointers, no new opcode.
* **First-class functions (0.2.4)**: anonymous `fn(x: Int) -> Int { x + 1 }`
  lambdas with by-value captures (closures), and explicitly instantiated generic
  function values `id::<Int>` (turbofish); no new keyword or builtin.
* **Everything is an expression**: blocks, `if`, `match`, loops have values;
  the last expression of a function is its result.
* **Pattern matching**: literals, inclusive ranges, bindings, guards, wildcard,
  tuples, enum variants and `nil`, with exhaustiveness checking.
* **Diagnostics**: error codes (`E0142` style), source excerpts with coloured
  carets, explanations, actionable fixes, jump hints to related locations,
  runtime call stacks, `NO_COLOR`, `--color`, and full English/Chinese message
  tables with fallback.
* **Incremental compilation**: per-module content/interface-hash cache keys,
  inter-process lock with stale-lock recovery, corruption tolerance, and
  `--verbose` hit/miss reporting.
* **Toolchain**: `build`, `run`, `check`, `fmt`, `test`, `task`, `new`, `debug`, `lko`,
  `nestle`, `decompile` (FlowerLarkin), `dump-tokens`, `dump-ast`, plus the LSP
  server, the LazyVim/Neovim extension, the VSCode extension and the Geany
  filetypes / LSP Client configuration (see `docs/en/geany.md`).
* **v0.2.2 interoperability**: `input()` for stdin, a bidirectional
  Larkin–Python bridge (`std::py` and `larkin.python_api`), textual hexadecimal
  `.lko` bytecode artifacts, the Nestle obfuscator and the FlowerLarkin
  decompiler. `std::ast` gains tokens/validation/formatting/symbols; new
  `std::time`, `std::random`, `std::path` and `std::hash` modules; `std::network`
  is rebuilt on a Python backend and can start TCP servers and exchange custom
  text/binary payloads. `.lks` scripts run top-down without `main` or a
  package, ISYU (`std::isyu`) starts other Larkin scripts, and `std::thread`
  provides multi-threaded VM execution. LazyVim support covers the new keywords,
  builtins and modules, plus signature help, folding ranges and a low-memory
  Termux/ARM32 mode (`vim.g.larkin_lsp`).
* **v0.2.3 language ergonomics**: word operators `and`/`or`/`not`, post-tested
  loops `do ... while`/`do ... until`, the `guard` early-exit statement,
  block-scoped `defer` cleanup (LIFO, on every exit), runtime type tests `is` /
  `is not` / `not is`, safe casts `as?`, tuple/struct destructuring in `let` and
  `for`, tuple field access `pair.0`, and `finally` that runs on `return`,
  `break` and `continue`. Four new diagnostics (`E2019`, `E2020`, `E3028`,
  `E3029`) bring the catalog to 133 codes; `repeat` remains an ordinary
  identifier.
* **v0.2.4-Snapshot1 LSP project awareness** (pre-release snapshot): the
  language server scans the project directories and the bundled `stdlib/` on
  open/save instead of copying the project to a temporary directory, derives
  the module table from the scan (`mod.lk` directory modules included), resolves
  imports in the compiler's order and overlays unsaved buffers (merging `.lki`
  headers). Diagnostics are published per file across the project, so a removed
  export (`E0503`), an import cycle (`E0501`) or an ill-typed dependency
  refreshes the affected files. Completion after `module::` lists the exports
  of scanned project and standard-library modules. Light/Termux mode keeps
  project scanning enabled and diagnoses on open/save only. Hover and definition
  remain file-local; cross-module navigation is not implemented.
* **v0.2.4-Snapshot2 libraries and modules** (pre-release snapshot):
  `lmm` — the Larkin Module Manager (`bin/lmm`, `larkin lmm …`,
  `python3 -m larkin.lmm …`) — packs deterministic `.lm` archives, installs
  packages into the per-project `.larkin-venv/`, and publishes to the GitHub
  registry [`StarShadow114/larkin-packages`](https://github.com/StarShadow114/larkin-packages)
  (local directory/`file://` registries work offline). Packages are declared
  under `project.yml` `packages:`/`lmm:`, imported through package namespaces
  (`import mathx`, `import mathx::shapes`, `import { Shape } from
  mathx::shapes`), and installed automatically before `build`/`run`/`check`/
  `test`/`debug`/`lko`/`nestle` and by the LSP; already-installed matching
  packages need no network. `export class` and classes imported from other
  modules or packages can be constructed, used as types, and subclassed with
  inherited fields, `super` and virtual dispatch. Six package-manager
  diagnostics (`E1201`–`E1206`) bring the catalog to 139 codes. See
  [docs/en/lmm.md](docs/en/lmm.md).
* **v0.2.4-PreRelease1 language extensions** (pre-release candidate):
  static class calls — `Class::fn(...)` for methods that do not use
  `self`/`super` and are not `init`, across modules and inherited through
  subclasses (`E2021` when an instance method or `init` is called through the
  class); `team Name { fn ... }` static function namespaces called as
  `Team::fn(...)` and imported like classes (`E2024` if used as a value/type);
  `together { share a; share b; ... }` left-to-right tuple expressions
  (`E2022` when fewer than two shares, `E2023` for a misplaced `share`); and
  **VirtualASM** (`vas`) — an embedded virtual-assembly engine for FakeOS,
  teaching and low-level control: `vas::` API, word-addressed 64-bit machine
  (65536 words, 16 registers, interrupts, privilege trap, 1,000,000-step
  limit), shared Larkin symbols via `vas::export` + `CALL_LK`, and the `demo/`
  FakeOS boot example. The public `vas` module, README and `docs/ASM-PRIMER.md`
  come from the official extension package installed with
  `larkin lmm add vas@1.0.0` (the `larkin.vas` engine ships with the compiler);
  see [docs/en/vas/index.md](docs/en/vas/index.md). `team`, `together` and
  `share` are reserved keywords. Four new diagnostics (`E2021`–`E2024`) bring
  the catalog to 143 codes. See
  [docs/en/version/v0.2.4.md](docs/en/version/v0.2.4.md#7-pre-release-additions-024-prerelease1)
  and [docs/en/language-reference.md](docs/en/language-reference.md). The
  PreRelease 2 maintenance update (version bump and LazyVim comment
  highlighting) is documented in
  [§8 of What's new in v0.2.4](docs/en/version/v0.2.4.md#8-prerelease-2-maintenance-update-024-prerelease2)
  and [v0.2.4 新特性](docs/zh/version/v0.2.4.md). The formal 0.2.4 release adds
  debugger colours and named tasks, anonymous functions and closures,
  `::<T>` generic function values, and the borrow/ownership checker
  (`E4001`–`E4006`, 149 diagnostic codes); see
  [§8.5–§8.8](docs/en/version/v0.2.4.md#85-toolchain-debugger-colours-and-projectyml-tasks).

* **v0.2.5-Snapshot1 / Snapshot2**: cross-module LSP hover/definition,
  `workspace/symbol`, import-name completion and `dependencies:` root scanning;
  `std::yml` YAML subset values; `std::network` gains HTTP verb wrappers, URL
  escaping/query helpers, DNS resolution, non-blocking TCP polls, peer/local
  addresses and UDP datagrams. The three 0.2.4 formal-release batches get an
  editor wrap-up (snippets, hover and Tree-sitter queries), and Larkin gets its
  own config DSL: `.lkc` / `.lkconfig` / `.config.lks` with `larkin config`,
  syntax highlighting, diagnostics, completion and hover. Also fixes the stale
  `sys::version()` string and the R0014 wording left by 0.2.4. Snapshot 2 adds
  multithreading enhancements (mutexes, channels, atomics, results, TLS),
  `async`/`await` with `std::future`, the deterministic `std::sched` for FakeOS
  kernels, the `examples/syntax-all` and `examples/network-all` conformance
  projects, and the ISO/IEC-style
  [language specification](docs/en/specification.md). VirtualASM now adapts
  `vc784 >= 1.0.2` (VirtualCPU-VC784, maintained by StarShadow114) under
  `VC784-ADAPT-001`: [VAS-side adaptation agreement](docs/en/vas/adaptation.md)
  and [bridge section of VASM_SPEC.md](VASM_SPEC.md), with a CI interop check
  against the VC784 Appendix A.8 baseline. See
  [What's new in v0.2.5](docs/en/version/v0.2.5.md).

* **v0.2.5-Snapshot3**: startup no longer depends on the
  checkout or working directory — `LARKIN_ROOT` selects the toolchain and
  `LARKIN_PROJECT` selects the user project. `larkin doc` links the bilingual
  toolchain docs to `docs/larkin-docs` and installed-package docs to
  `docs/larkin-mod-docs/<name>` (idempotent, `--check`/`--json`/`--force`).
  `std::zip` adds ZIP archive support (`entries`, `has`, `read`/`read_b64`,
  `write`/`write_b64`, `add_file`, `extract`) with zip-slip protection. The
  diagnostic catalog stays at 149 codes. See
  [What's new in v0.2.5](docs/en/version/v0.2.5.md#11-snapshot-3-location-independent-startup-larkin-doc-and-stdzip).

* **v0.2.5-Snapshot4: VSCode extension**: a VSCode / VSCodium extension in
  `editors/vscode/` — a dependency-free LSP client that starts `larkin lsp`
  and bridges diagnostics, snippets, completion, hover, definitions, symbols,
  signature help and folding ranges, plus TextMate highlighting for Larkin,
  VirtualASM and the config DSL. No npm dependencies; the extension honours
  `LARKIN_ROOT` / `LARKIN_PROJECT` from Snapshot3. See
  [VSCode extension](editors/vscode/README.md) and
  [What's new in v0.2.5](docs/en/version/v0.2.5.md#12-snapshot-4-vscode-extension-lsp-client-and-textmate-highlighting).

* **v0.2.5-PreRelease1**: the teaser's language batch —
  `$"hello {name}"` string interpolation, default arguments (`b: Int = 10`),
  trait bounds (`[T: Show]`, `where T: Show + Eq`) with `E3030`, `const` /
  `static` / `static mut` storage (`E3031`/`E3032`), C-style `switch` /
  `case` / `default` desugared to `match`, and `[Int]()` typed empty arrays.
  Six new keywords across the lexer, Vim/Tree-sitter/TextMate highlighting
  and LSP completion/hover; the bilingual diagnostic catalogue grows to 152
  codes and the ISO/IEC-style specification gains clause 19. See
  [§13 of What's new in v0.2.5](docs/en/version/v0.2.5.md#13-prerelease-1-the-promised-language-extensions-025-prerelease1),
  [FAQ](docs/en/faq.md) and [language reference §27](docs/en/language-reference.md).

* **v0.2.5-PreRelease2** — 「接口即契约 + 即时编程」:
  declarative `pre` / `post` / `contract_assert` contracts with C++26-style
  `ignore` / `observe` / `enforce` levels (`--contract-level`), the `_` ignore
  placeholder, prefix `++i` / `--i`, `[X] stmt` conditional expansion,
  implicit block-scoped `for i in iterable` bindings, and `larkin repl` — a
  stateful instant-programming environment with `:help` / `:load` / `:history`
  / `:reset` / `:contract`. Native-side C++26 features (static reflection,
  `std::simd`, sender/receiver, profiles) are intentionally not chased;
  Route A bytecode VM is unchanged. Three bilingual diagnostics
  (`E3033`, `E3034`, `R0018`) bring the catalog to 155 codes. See
  [§14 of What's new in v0.2.5](docs/en/version/v0.2.5.md),
  [specification clause 20](docs/en/specification.md) and
  [FAQ](docs/en/faq.md).

## Documentation

Bilingual and structurally symmetric:

| English | 中文 |
|---|---|
| [Documentation contents](docs/en/content.md) | [文档目录](docs/zh/content.md) |
| [What's new in v0.2](docs/en/version/v0.2.md) | [v0.2 新特性](docs/zh/version/v0.2.md) |
| [Standard library](docs/en/stdlib.md) | [标准库](docs/zh/stdlib.md) |
| [VirtualASM (`vas`)](docs/en/vas/index.md) | [VirtualASM（`vas`）](docs/zh/vas/index.md) |
| [What's new in v0.2.1](docs/en/version/v0.2.1.md) | [v0.2.1 新特性](docs/zh/version/v0.2.1.md) |
| [What's new in v0.2.2](docs/en/version/v0.2.2.md) | [v0.2.2 新特性](docs/zh/version/v0.2.2.md) |
| [What's new in v0.2.3](docs/en/version/v0.2.3.md) | [v0.2.3 新特性](docs/zh/version/v0.2.3.md) |
| [What's new in v0.2.4](docs/en/version/v0.2.4.md) | [v0.2.4 新特性](docs/zh/version/v0.2.4.md) |
| [Getting started](docs/en/getting-started.md) | [快速开始](docs/zh/getting-started.md) |
| [Language reference](docs/en/language-reference.md) | [语言参考](docs/zh/language-reference.md) |
| [Type system](docs/en/type-system.md) | [类型系统](docs/zh/type-system.md) |
| [Generics](docs/en/generics.md) | [泛型](docs/zh/generics.md) |
| [The three meanings of `[ ]`](docs/en/brackets.md) | [方括号的三重语义](docs/zh/brackets.md) |
| [Modules](docs/en/modules.md) | [模块](docs/zh/modules.md) |
| [project.yml](docs/en/project-config.md) | [project.yml](docs/zh/project-config.md) |
| [lmm — Larkin Module Manager](docs/en/lmm.md) | [lmm —— Larkin 模块管理器](docs/zh/lmm.md) |
| [Incremental builds](docs/en/incremental-build.md) | [增量编译](docs/zh/incremental-build.md) |
| [Diagnostics](docs/en/diagnostics.md) | [诊断系统](docs/zh/diagnostics.md) |
| [Error-code reference](docs/en/error-codes.md) | [错误码参考](docs/zh/error-codes.md) |
| [CLI reference](docs/en/cli.md) | [命令行参考](docs/zh/cli.md) |
| [FAQ & limitations](docs/en/faq.md) | [常见问题](docs/zh/faq.md) |

Internal design contract (single source of truth for contributors):
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Repository layout

```
bin/larkin            executable launcher
bin/lmm               standalone Larkin Module Manager launcher
larkin/               compiler + VM + tools (Python package)
  lmm.py              package manager (.lm, registries, .larkin-venv)
  lsp.py, lsp_project.py  language server and project index
stdlib/std/*.lk       bundled standard library (imported as std::<name>)
libraries/            official extension package sources (VirtualASM = the `vas` package)
demo/                 FakeOS demo: boot.vas + kernel.lk + run.py
messages/             en.yml / zh.yml diagnostic message tables
docs/en, docs/zh      bilingual documentation (root pages; version/ release notes; vas/ VirtualASM)
examples/             runnable example projects + conformance tests (incl. syntax-all, network-all)
benchmarks/           bytecode/VM benchmarks
tests/                unit, integration, diagnostics, incremental, concurrency
ci/                   one-command CI entry point
project.yml           repository-root Larkin project (examples/hello)
```

## Quality gates

One command runs everything — byte-compilation, message-table coverage,
bilingual documentation checks, formatter check, unit/integration/diagnostic
snapshot/incremental/concurrency suites and the example conformance runner:

```bash
./ci/run-tests.sh
```

Individual gates (all must pass before a change is merged):

```bash
python3 -m py_compile larkin/*.py        # compiler byte-compiles
python3 ci/check-messages.py             # 155 codes present in en + zh
python3 tools/check-docs.py              # 68 docs, symmetric, links, codes
./bin/larkin fmt --check .               # formatting is canonical
python3 tests/run_examples.py            # 30 example projects, byte-exact output
```

Individual suites:

```bash
python3 -m unittest discover -s tests/unit -t . -v
python3 -m unittest discover -s tests/integration -t . -v
python3 -m unittest discover -s tests/diag -t . -v
python3 -m unittest discover -s tests/incremental -t . -v
python3 -m unittest discover -s tests/concurrency -t . -v
python3 benchmarks/bench.py --runs 3     # compile + VM timings
```

* **0.3.1-Snapshot1-Phase13**: the Geany editor line — custom `Larkin` and
  `LarkinHeader` filetypes with C-lexer styling and grammar-mirrored keywords,
  LSP Client configuration for `tools/larkin-lsp`, 18 template snippets, an
  idempotent `install.sh` and `ci/geany-config.py` parity check. See
  [Geany support](docs/en/geany.md) and
  [What's new in v0.3.1](docs/en/version/v0.3.1.md#22-phase-13-c-front-end-parity-and-the-geany-editor-line).
  The same phase continues the 1:1 C++ front-end translation (80 `dump-unit`
  corpus matches, 0 mismatches, computed AOT gap still 0); Phase 14 closes
  the last front-end skips (macros, closures, exception handlers) — see
  [§23 of What's new in v0.3.1](docs/en/version/v0.3.1.md#23-phase-14-the-last-front-end-passes).
  Phase 15 adds import-interface resolution and `ci/cpp-frontline.py`, an
  auditable coverage assertion over all 215 corpus files — see
  [§24](docs/en/version/v0.3.1.md#24-phase-15-import-interfaces-and-an-auditable-coverage-boundary).

## Packaging the delivery

```bash
./tools/package.sh                 # -> /sdcard/Download/DSH-Go/larkin-<version>.zip
./tools/package.sh /tmp/out        # custom destination
```

The archive contains the complete repository **including `.git`** (requested
for delivery) and excludes only build outputs, incremental caches and
`__pycache__`, `.larkin-venv` and package caches. Inspect it with
`unzip -l larkin-0.2.5-PreRelease1.zip | head`.

## Engineering conventions

* Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `ci:`).
* Every public API has a docstring; every feature has tests.
* No undeclared dependencies (the dependency list is empty on purpose).
* No hardcoded paths: everything comes from `project.yml` or CLI arguments.
* Unimplemented features are documented as **not implemented** — never left as
  a TODO or silently ignored.

## License

MIT — see [LICENSE](LICENSE).

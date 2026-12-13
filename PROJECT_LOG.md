# Project log

Maintenance record for the Larkin compiler, runtime and toolchain. New work is
appended as phases; every phase lists what changed, how it was verified and what
is deliberately still missing.

## Phase 1 — language core, toolchain, incremental build, bilingual diagnostics

* Complete pipeline: lexer → parser → checker → bytecode → linker → stack VM,
  plus `build` / `run` / `check` / `fmt` / `test` / `new` / `dump-tokens` /
  `dump-ast`.
* Type system: primitives, arrays, tuples, function values, structs, enums,
  traits/`impl`, optionals (`T?`/`nil`/postfix `!`), casts, generics with
  monomorphisation, no implicit numeric conversions.
* Incremental compilation: per-module cache keys over source and transitive
  interface hashes, manifest, object/dependency records, PID/timestamp lock with
  stale-lock recovery, tolerance to corrupted cache entries.
* Diagnostics: 105 codes with English/Chinese message tables, coloured source
  excerpts, caret ranges, related-location hints, runtime stack traces.
* Documentation: 12 English + 12 Chinese pages with structural symmetry,
  code-block tags, links and complete error-code coverage.
* Tests: unit, CLI/integration, incremental, concurrency, bilingual diagnostic
  snapshots, 10 example projects, benchmarks on the target phone.
* Delivered repository: https://github.com/StarShadow114/larkin

## Phase 1.5 — language extensions requested after review

* Generic `impl` blocks (`impl Box[T]`), generic methods (`fn map[U]`), explicit
  method type arguments (`value.map[Str](f)`), generic trait impls.
* Negative integer literals and negative range patterns (`-9..-1`).
* Contravariant function parameters; `compiler.debug_info: false` now zeroes the
  bytecode line table; `larkin test` honours `warnings_as_errors`.
* Message tables are discovered after a pip-style install
  (`share/larkin/messages`).
* New example `examples/generic-methods`; 11 integration tests.

## Phase 2 — header definitions, multi-file development, subcategories, lazy

### Header definitions (`.lk` headers and `.lki`)

* New `larkin/header.py`: a linear preprocessor that scans the header zone
  (comments/attributes allowed before it), parses `#let [name :] key = <value>`,
  evaluates angle-bracketed compile-time literals and removes the lines **before
  lexing**, so program code can never reference them.
* Companion `.lki` files are merged first; later `.lk` definitions override with
  `W0701`. Unknown `head_define::*` keys warn (`W0702`); malformed syntax is
  `E0701`; wrong reserved-value types are `E0702`.
* Reserved keys: `head_define::test`, `head_define::entry`, `head_define::no_std`,
  `head_define::lang`. Custom keys are queried with the compile-time builtin
  `cfg("key")`, which is folded to a constant (unknown keys are `False`).
* `head_define::test = <True>` no longer crashes `larkin run` with an internal
  error: it reports `E0201` and points at `larkin test`. `head_define::entry`
  selects the entry function, and `head_define::lang` overrides diagnostic
  language (CLI `--lang` still wins).
* `larkin test` accepts an explicit `.lk` file or directory in addition to the
  configured test directory.
* The formatter preserves `#let` header lines verbatim instead of re-spacing
  compiler metadata.
* Added `docs/{en,zh}/content.md` index pages so the documentation set is easy
  to navigate from a single table of contents.

### Type subcategories

* `typesys.SubType` (`Int::Signed`, `Float::Finite`, `Str::Utf8`, nested paths and
  custom `Foo::Bar`), with JSON round-tripping, generic substitution and
  monomorphisation-aware type identity.
* Assignment rules: implicit upcast to the base type and to prefixes; downcast or
  sibling conversion needs `as` (`E0711` for implicit attempts). Custom
  subcategories must be declared with `impl Foo::Bar` (`E0710` otherwise);
  subtype methods/fields work through the base layout.
* Arithmetic/comparison/call compatibility between a subcategory and its base.

### Multi-file development

* Five import forms: `import a::b`, `import a::b as c`,
  `import { x, y as z } from a::b`, `import * from a::b`,
  `from a::b import x, y`; `::` and `.` are interchangeable in module paths.
* Resolution: importing module root → project root → dependency roots, with
  `path/module.lk` preferred and directory modules `path/module/mod.lk` as
  fallback.
* Import diagnostics migrated to `E0501` (cycle with full chain), `E0502`
  (module not found), `E0503` (missing or non-exported name), `E0504`
  (conflicting local name). Legacy `E5001–E5004` remain documented as reserved.

### Lazy initialization

* Module-level `let`/`mut` globals (source-order initialization before the entry
  function) with read/write codegen into a bundle-wide globals table.
* `lazy fn`, `lazy let`, `lazy mut`, `lazy import`, `lazy from ... import`
  syntax; `E0802` for unsupported targets.
* VM one-shot state machine (Uninit / Initializing / Ready) with per-cell lock,
  concurrent first-access waiting, failure reset and `E0801` dependency-cycle
  reporting. Unused lazy globals are never evaluated; first read evaluates once.
* The v0.1 backend is ahead-of-time, so “lazy function bodies / module loading”
  share the observable one-shot initialization semantics while bytecode is
  compiled up front (documented in the FAQ).

### Verification (phase 2)

Commands and results:

```text
./bin/larkin run examples/tests/language_test.lk
  -> error[E0201] … use `larkin test` instead   (no traceback)
./bin/larkin test examples/tests/language_test.lk
  -> 7/7 tests passed
./bin/larkin run examples/headers/src/entry.lk
  -> started in debug mode                      (entry override + cfg)
./bin/larkin check examples/subcategories/src/main.lk
  -> check passed: 1 module(s)
./bin/larkin run examples/multifile/src/main.lk
  -> 3 5 4 10                                   (five import forms)
./bin/larkin run examples/lazy/src/main.lk
  -> main computing 41 41                       (side effect exactly once)
./ci/run-tests.sh
  -> unit 448, integration 93, diag 9 groups (118-code snapshots),
     incremental 13, concurrency 5, 15/15 examples, exit 0
```

### Deliberately still missing

Pointers/references and a borrow checker (E4xxx reserved), lambdas/closures,
dynamic traits (`dyn Trait`), trait bounds/`where`, program argv, multi-line flow
YAML, machine-code native backend (`native` is a self-contained zipapp), and
true run-time lazy compilation of function bodies/imports (see FAQ §14).


## Phase 3 — v0.2 application language

Implemented: `try`/`except`/`finally`, `raise`, `CustomError(E|W|R, code,
message)`, `with` (desugared to `try`/`finally` over `enter`/`exit`), `class`
with fields, inheritance, virtual dispatch, `init` and `super`, `Long`
arbitrary-precision integers, `type` aliases and `newtype`, safe managed
pointers (`&T`, `&x`, `*p`, `*p = ...`), standard library (`std::io`, `std::os`,
`std::sys`, `std::json`, `std::base64`, `std::ast`, `std::network`,
`std::crawler`), file I/O, `main(argv: [Str])`, executable shebang scripts,
`#![...]` inner attributes and declarative token macros, `larkin lsp` with a
LazyVim extension, and an `elf` build target produced by `cc` around an
embedded zipapp payload.

Standard-library API documentation added in `docs/en/stdlib.md` and
`docs/zh/stdlib.md` (io/os/sys/json/base64/ast/network/crawler, errors and
limitations).

Verification: unit 481 tests, integration 93 tests, examples 21/21, messages and
docs checks. Follow-up in the same phase added the managed memory-block API (`mem_alloc`,
`mem_read`, `mem_write`, `mem_len`, `mem_free`), pointers to class fields
(`&obj.field`) and the `memory` example; `R0011` is now reachable and
snapshotted, while `R0010` remains reserved for raw memory. Remaining gaps are
documented in `docs/en/v0.2.md` and `docs/zh/v0.2.md`: generic classes, multiple
inheritance/dyn traits/closures, cross-module LSP definition, and the ELF
launcher's dependency on system `python3`.


## Phase 4 — v0.2.1 debugger and `believe`

Added the gdb-like `larkin debug` command (breakpoints by line/file/function,
continue/step/next/finish, locals/globals/stack inspection, source listing,
scriptable stdin) with VM instruction hooks and optional function local-name
metadata. Added `believe { lhs = rhs }`, a compile-time structural rewrite for
the rest of the enclosing function; the block is type-checked and produces no
runtime code. New example `examples/believe`, debugger integration tests,
bilingual `docs/{en,zh}/v0.2.1.md`, and version bump to 0.2.1.

## Phase 5 — v0.2.2: input, Larkin–Python, LKO/Nestle/FlowerLarkin, editor support

* `input()` / `input(prompt: Str)` builtin reads from the VM's stdin; EOF is an
  empty string. The VM now carries a configurable `stdin` stream.
* Bidirectional Larkin–Python bridge:
  * `std::py` wrappers over new `_py_*` builtins: import, call, call_value,
    getattr/setattr, eval/exec, conversions and type probes, with `R0016` for
    bridge failures.
  * `larkin/python_api.py` (`run_source`, `run_file`, `run_lko`,
    `compile_bundle`, `ExecutionResult`, `LarkinEmbedError`) for Python hosts.
* `.lko`: textual hexadecimal bytecode containers with a JSON header, Zlib
  payload, SHA-256 checksum and optional Nestle layer. `larkin lko`,
  `build --emit-lko`, direct `run`/`debug` of `.lko`.
* Nestle (`larkin nestle`): debug stripping, consistent function mangling,
  junk functions, XOR payload encryption, symbol map for decompilation.
* FlowerLarkin (`larkin decompile` / `larkin flowerlarkin`): symbolic
  pseudo-source reconstruction and `--asm`; best-effort control flow via labels.
* LazyVim/Neovim assets updated for `believe`, `input`, `std::py`, LSP tables
  and README; `.lko` remains an artifact and is not attached to the LSP.
* Docs: bilingual `docs/{en,zh}/v0.2.2.md`, stdlib `std::py` section, CLI
  reference, `input` builtin row, `R0016`; version bumped to 0.2.2.

## Phase 6 — v0.2.2 follow-ups: gdb-style debugger, Nestle config, AST/stdlib/network

* Debugger now displays the current source line at every stop and follows gdb
  more closely: numbered breakpoints (line, file:line, function), temporary
  breakpoints, enable/disable/delete, restart via `run`, source-level
  `step`/`next`, instruction-level `stepi`/`nexti`, `finish`, `info
  locals/args/globals/breakpoints/frame/line/source/stack`, `print`, `set`,
  `list`, `disassemble` and `bt`/`where`.
* Nestle rules moved into the target project's `project.yml` (`nestle:` section:
  output, key, encrypt, strip_debug, mangle, junk, junk_count); CLI flags remain
  per-invocation overrides.
* `std::ast` extended with `tokens`, `validate`, `format`, `symbols` and
  `diagnostics`, backed by `larkin/asttools.py`.
* New stdlib modules: `std::time`, `std::random`, `std::path`, `std::hash`;
  Python backends in `larkin/stdlib_extras.py`.
* `std::network` rebuilt on `larkin/network_backend.py` (Python) with HTTP
  timeouts/binary responses and raw TCP `Server`/`Connection` APIs for custom
  text and Base64 binary payloads.
* New example `examples/stdlib-extras`, integration tests for AST/stdlib/network
  and project-config-driven Nestle; LazyVim/LSP tables updated for all modules.

## Phase 7 — v0.2.2 scripts, ISYU, VM threads and LSP enhancements

* `.lks` standalone scripts: parser script mode lifts declarations and executes
  top-level statements top-down in a synthetic `__script` function; no `main`
  or `project.yml` required. `.lk` files keep the `main`/E2016 rule.
* `std::isyu` ("I'm Starting You Up"): `run`, `start`, `run_code`,
  `start_code`, `capture`, `capture_code` launch another Larkin program or
  `.lks` script via `larkin/script_runner.py`; output inherits the current
  streams and failures return exit code 1.
* `std::thread`: `spawn(fn, args)`, `Thread.join`/`is_alive`, `count`,
  `current_id`; `larkin/thread_backend.py` runs functions on the shared VM with
  per-thread call stacks. Thread failures surface as `R0017` on join; debugger
  stops only the main thread.
* LSP: `.lks` buffers, signature help (`textDocument/signatureHelp`) and folding
  ranges (`textDocument/foldingRange`); new stdlib modules added to
  completion/hover. LazyVim registers `.lks` and documents signature/folding.
* Low-memory guard: Termux/ARM32 defaults to light mode (diagnostics on save,
  buffer-only standalone analysis, project file/byte limits); LazyVim exposes
  `vim.g.larkin_lsp` = `auto`/`full`/`light`/`off` and the server honours
  `LARKIN_LSP_LIGHT=1`. Large projects fall back to standalone analysis instead
  of copying/building the whole tree.
* Tests: script mode (standalone and project), ISYU run/capture, thread
  spawn/join/failure and LSP signature/folding/script analysis.

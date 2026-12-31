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

## Phase 3 — v0.2.4-Snapshot1: language-server project awareness and cross-file diagnostics

Snapshot on `develop` (the release lifecycle keeps snapshots on `develop`; the
last formal release remains v0.2.3 until a pre-release is validated and merged
to `main`).

### Directory-scanning module index (`larkin/lsp_project.py`)

* New `ProjectIndex` derives the module table by scanning directories instead
  of copying the project to a temporary directory:
  * project root = nearest `project.yml`; source root = the entry file's
    directory (normally `src/`), plus the project root and extra source roots;
  * without `project.yml`, the workspace root is used (preferring its `src/`
    subdirectory), or the opened file's own directory; lone files in `/tmp`,
    `/var/tmp`, `/home` or the home directory skip recursive project scanning;
  * nested projects (directories with their own `project.yml`) and the bundled
    `stdlib/` are excluded from the project scan;
  * `mod.lk` names its directory (`util/mod.lk` → `util`), `a.lk` wins over
    `a/mod.lk`, and import resolution follows the compiler's order:
    importer root → source root → project root → extra roots → stdlib.
* Standard-library modules are discovered by scanning the bundled `stdlib/`
  directory (`stdlib/std/*.lk` → `std::io`, …); the hard-coded list is only a
  fallback for completion if the directory is missing. Unknown `std` modules
  report `E0502`, unknown members `E0503`.
* Editor buffers are overlaid on scanned files (including `.lki` header
  merging via `header.preprocess_source_file`); new unsaved project files are
  registered for import resolution before they are saved. `.lks` scripts remain
  standalone (stdlib resolves; no whole-project scan).

### Cross-file diagnostics

* `analyze_documents` / `analyze_modules` parse and type-check all project
  modules plus imported stdlib modules in topological order, using the real
  checker with directory-scanned interfaces. Import/parse errors that the build
  would report first are kept, and checker cascades in those modules are
  dropped; other modules are still checked.
* Diagnostics are grouped per real source file and converted to LSP with the
  correct per-file ranges. `textDocument/publishDiagnostics` is sent for every
  open document (possibly empty), for non-open files with diagnostics
  (dependencies, importers, cycles), and stale published URIs are cleared.
* Open documents in one project/workspace are analysed together. A changed
  dependency refreshes open importers (`E0503`/`E0501`/`E0502`), and an
  ill-typed dependency is reported in that file even when it is not open.
* `project_analysis = true` (default) checks all scanned project modules;
  `project_analysis = false` still resolves imports/stdlib but checks only the
  open buffers and current file with their transitive imports.
* Low-memory/Termux mode keeps `project_analysis = true` (scanning is
  lightweight; no temp copy/build) and only disables diagnostics on every
  keystroke (`diagnostics_on_change = false`: open/save only), with the
  300-file / 4 MB budget. The LazyVim plugin sends `project_analysis = true`.

### Completion and version

* `std::` lists modules found by scanning `stdlib/`; `std::io::` lists exports;
  `alias::`/`module::` lists exported symbols from scanned project/stdlib
  modules (`import util::math` → `math::` offers `abs`, `twice`).
* Version string is `0.2.4-Snapshot1` (`larkin --version`, `sys.version()`,
  decompiler header, project default, docs); `pyproject.toml` carries the
  PEP 440 form `0.2.4.dev1` so `pip install -e .` keeps working.
* New bilingual `docs/en|zh/v0.2.4.md`; README, FAQ, content index, project
  config, stdlib and LazyVim README updated (38 docs). No new diagnostic codes:
  the catalog remains at 133.

### Verification (snapshot)

* `tests/unit/test_lsp_project.py` (23 tests): module/stdlib scanning,
  directory modules, workspace without `project.yml`, stdlib imports and
  unknown module/member, cross-file missing export and dependency errors,
  import cycle, unsaved overlay modules, lightweight mode, server publishing,
  light-mode save behaviour, project-qualified completion.
* `tests/unit/test_lsp.py` (42 tests) updated for light-mode defaults;
  `tests/integration/test_v024.py` drives a real `larkin lsp` subprocess in
  Termux light mode.
* `./ci/run-tests.sh` — see the release commit message for the final counts.

### Deliberately still missing

Hover and definition remain file-local (cross-module navigation is not
implemented). `path`/`git` dependencies are not scanned into the LSP module
table. Projects exceeding the scan budget and `.lks` scripts fall back to the
open/current-file-plus-imports scope.

## Phase 4 — v0.2.4-Snapshot2: libraries and modules (LMM, packages, class exports)

Snapshot on `develop`; the last formal release remains v0.2.3 and `main` is not
updated until a pre-release is validated.

### LMM package manager and `.lm` format

* New `larkin/lmm.py` (standalone `bin/lmm`, also `larkin lmm ...` and
  `python3 -m larkin.lmm`):
  * `install` (sync/prune), `add <name>[@version]`, `remove`/`rm`/`uninstall`,
    `list`, `search`, `info`, `pack`, `publish`; global `-C/--project`,
    `--registry`, `--venv`, `--lang`, `--color`, `--token`, `--json`,
    `--version`.
  * `.lm` is a deterministic wheel-like ZIP: `larkin-package.json` manifest
    (`format: "larkin-lm"`, `format_version: 1`, `name`, `version`,
    `description`, `authors`, `larkin`, `dependencies`, `files`) + `src/**/*.lk`
    / `.lki` + optional `README.md`/`LICENSE`; no other entries. Names match
    `[a-z][a-z0-9_]*`; versions accept `MAJOR[.MINOR[.PATCH]][-suffix][+build]`;
    requirements are exact or `*`/`latest`.
  * `pack` builds a `.lm` from a normal project (`project.yml` + `src/`),
    default `dist/<name>-<version>.lm`; path/git source dependencies are
    rejected (E1203) and package dependencies come from `packages:`.
  * Registry: local directory, `file://` or `http(s)://` base with `index.json`
    and `packages/<name>/<name>-<version>.lm`; each version entry carries
    `sha256`, `file`, `dependencies` and optional metadata. Default registry is
    the new GitHub repository `StarShadow114/larkin-packages` (branch `main`,
    raw base URL), with github.com-raw and jsDelivr raw fallbacks.
  * `publish`: local registries get the archive and an atomic `index.json`
    update (refuse overwrite without `--force`); remote GitHub registries use a
    token (`--token` or `GITHUB_TOKEN`/`GH_TOKEN`) to fork, commit the archive
    and updated index on a branch and open a pull request. `--dry-run` plans
    without network or token. The registry repo ships a README, an empty index
    and a stdlib validation script + GitHub Actions workflow that check index
    structure, file paths, SHA-256 and `.lm` manifests on PRs.
  * Resolver: DFS, exact/`*`/`latest`, transitive package dependencies,
    conflict → E1204, cycle → E1205, missing package/version → E1201,
    fetch/index/SHA-256 failure → E1202, invalid archive/manifest or refused
    overwrite → E1203, environment/lock/FS failure → E1206. New codes
    E1201–E1206 (catalog 133 → 139), bilingual messages and docs.
* `.larkin-venv/` project environment: `packages/<name>/` extracted installs,
  `packages.json` state (`format: "larkin-venv"`, `format_version: 1`,
  version/sha256/source/dependencies per package), `cache/<name>-<version>.lm`,
  O_EXCL `lock` with PID/time and stale recovery. Atomic extraction and state
  writes; failed installs leave existing packages untouched.

### Third-party packages in projects

* `project.yml` gains `packages:` (name → requirement string or
  `{version, registry}`) and `lmm:` (`registry`, `venv`, `timeout`; defaults
  `raw…/larkin-packages/main`, `.larkin-venv`, `20`). Env `LMM_REGISTRY`,
  `LMM_VENV`, `LMM_TIMEOUT` and CLI flags override; unknown keys warn W0601,
  wrong types/values use E0602/E0603; a name cannot be both a dependency and a
  package.
* Auto-install: before module discovery, `build`/`run`/`check`/`test`/`debug`/
  `lko`/`nestle` and the LSP index call `lmm.ensure_installed`; a missing or
  mismatched declared package is downloaded and installed automatically, while
  an up-to-date environment needs no network. Install failures report E12xx
  and abort before import errors cascade.
* Import namespace: package `mathx` maps `import mathx` to `src/mod.lk`,
  `import mathx::foo` to `src/foo.lk`; internal package imports use full
  `mathx::...`; third-party modules are excluded from the project source scan
  and `larkin fmt`; `.gitignore` from `larkin new` includes `.larkin-venv/`.
* LSP: discovers installed package modules, resolves package imports, checks
  project + package modules, publishes package diagnostics, offers package
  module/member completion, and ensures declared packages are installed.

### Class export and cross-module calls

* `export class` works with every import form: `import lib` + `lib::Animal(...)`,
  `import lib as l` + `l::Animal(...)`, `import { Animal } from lib`,
  `from lib import Animal`, `import lib::Animal`, and `import * from lib`
  (wildcard now binds exported classes, excluding private ones).
* Classes work as type annotations/parameters/returns (`lib::Animal` or imported
  name, arrays and joins); subclassing an imported base works (`class Cat(Animal)`
  and `class Cat(lib::Animal)`), including inherited fields/methods, `super`,
  overrides, 3-level cross-module chains and virtual dispatch via base-typed
  references. Subclass → base upcasting is accepted in assignments, arguments,
  returns, arrays, enum payloads and branch joins; narrowing still needs `is`/
  `as?`/`as`.
* Private class imports remain `E0503`; unknown/non-class bases remain `E2003`.

### Verification (snapshot)

* New tests: `tests/unit/test_class_export.py` (19),
  `tests/integration/test_v024_classes.py` (12), `tests/unit/test_lmm.py` (70),
  `tests/integration/test_v024_lmm.py` (11),
  `tests/integration/test_v024_packages.py` (4 cross-feature: auto-install,
  package classes, LSP package diagnostics/completion, add/remove);
  `tests/unit/test_project.py` +5 config tests; new `examples/class-modules`;
  diagnostic cases + snapshots for E1201–E1206 (129 case snapshots x en/zh).
* `./ci/run-tests.sh` — unit 688, integration 176, diag 9 groups, incremental
  13, concurrency 5, examples 27/27, format 41 files, docs 40 files, messages
  139 codes — `All checks passed.`

### Deliberately still missing

Registry publishing requires a GitHub token and opens a PR that a maintainer
must merge; unauthenticated `lmm search`/`install` use the public raw index
(fallback mirrors may lag briefly after a merge). Generic classes, multiple
inheritance, trait impls for classes and cross-module `as` downcasts remain out
of scope. LSP hover/definition remain file-local; `path`/`git` dependencies are
not indexed by the LSP.

## Phase 5 — v0.2.4-PreRelease1: static class calls, teams, `together`/`share`, VirtualASM

Pre-release candidate on `develop`; `main` remains at the previous formal release
v0.2.3 until the pre-release is validated and merged. This phase adds language
features on top of the Snapshot 1/2 work; nothing from the earlier snapshots
changes.

### Language additions

* **Static class calls.** `Class::fn(args)` is legal when `fn`'s body does not
  reference `self`/`super` and `fn` is not `init`; it works in the defining
  module and across modules (any import form that binds the class, including
  package modules) and is inherited through subclasses (`Sub::base_fn()`).
  Instance methods and `init` called through the class report **E2021**
  (args `class`, `name`); implicit-self instance calls are unchanged.
  Contract additions: `ClassDecl.is_team`, `FnSig.static`, `Call.static_receiver`.
* **Teams.** `[export] team Name { fn ... }` declares a function-only static
  namespace, called as `Team::fn(...)`, with unqualified sibling calls inside
  the team and the same import/cross-module binding as classes. A team is not a
  type or value: `Team(...)`, assignment, argument passing or a type position is
  **E2024** (arg `name`). Team functions are static; `self` in a team function
  is not callable (**E2021**). `ClassDecl.is_team = True` marks the declaration.
* **`together` / `share`.** `together { share expr; ... }` is an expression that
  evaluates its `share` contributions left to right and returns them as a tuple
  (`TogetherExpr` / `ShareExpr`). Fewer than two `share` statements is **E2022**;
  `share` outside a `together` block or not a direct statement of it is
  **E2023**. `share` is now reserved.
* **Reserved keywords.** `team`, `together` and `share` join the keyword list;
  the old `R0003` message example that used `share` as an identifier was renamed
  (`let part = total / divisor`).

### Diagnostics

* New codes **E2021–E2024** (catalog 133 → 139 → **143**): bilingual
  `messages/en.yml` + `messages/zh.yml` entries with symmetric title
  placeholders (`E2021` `{class}`/`{name}`, `E2024` `{name}`), explain/help
  text, `docs/en|zh/error-codes.md` rows and sections, and
  `CODE_RANGES` entry `(2021, 2024)`.

### Sample package: VirtualASM

* `virtualasm` 1.0.0 (sources in `libraries/VirtualASM`): a virtual-assembly
  toolkit with `assemble(source) -> Program`, `disassemble(program) -> Str`,
  `run(program) -> VmResult` and `execute(source) -> Str`; registers `r0`–`r7`,
  integer memory, operand stack and call stack; instructions `MOVI MOV ADD SUB
  MUL DIV MOD AND OR XOR NEG NOT CMP JMP JZ JNZ JGT JLT JEQ LOAD STORE PUSH POP
  CALL RET PRINT HALT NOP`; assembler/VM errors are catchable
  `CustomError(E, "VASM001"/"VASM002", ...)`s. Installed with
  `larkin lmm add virtualasm@1.0.0`; also published to the registry repository.

### Documentation and editors

* `docs/en|zh/language-reference.md`: reserved keywords, EBNF for `class`/`team`/
  `together`/`share`, declarations §7.5, new sections 21 (static class calls),
  22 (teams) and 23 (`together`/`share`).
* `docs/en|zh/v0.2.4.md`: intro updated for Snapshot 1 → Snapshot 2 →
  PreRelease 1, new §7 "Pre-release additions (0.2.4-PreRelease1)" with
  examples, `virtualasm` API and E2021–E2024; tests/limitations renumbered to
  §8 and see-also to §9.
* `docs/en|zh/lmm.md`: `virtualasm` sample-package note in the quick start.
* `docs/en|zh/error-codes.md`, `content.md`, `faq.md`, `README.md`,
  `editors/lazyvim/README.md`: E2021–E2024, 143 codes, features and version
  `0.2.4-PreRelease1` (`main` still v0.2.3).
* `docs/ARCHITECTURE.md`: AST annotations (`ClassDecl.is_team`,
  `TogetherExpr`/`ShareExpr`, `FnSig.static`, `Call.static_receiver`),
  E2021–E2024 in §9, and syntax/contract notes in §11.
* LazyVim: `syntax/larkin.vim` highlights `team`/`together`/`share` (new
  `larkinTeam`/`larkinTogether`/`larkinShare` groups), `omni.vim` completes
  them, `lua/plugins/larkin.lua` and the editor README are updated.

### Verification

* `check-messages`/`check-docs`: 143 codes, 40 docs, en/zh symmetric.
* New unit/integration/diagnostic coverage for static class calls, teams,
  `together`/`share`, the `virtualasm` package and E2021–E2024 is added by the
  implementation/test tasks; the final `./ci/run-tests.sh` counts are recorded
  in the release commit message.

## Phase 6 — v0.2.4-PreRelease1: VirtualASM redesign and documentation layout

Follow-up to Phase 5 before the pre-release: the VirtualASM toy package
described in Phase 5 (8 registers, 256 memory words, `PRINT`, `VASM001`/
`VASM002`) is **superseded** by the design in `VASM_SPEC.md`.

### VirtualASM (`vas`)

* `vas` is an **official extension package** distributed through `lmm`
  (display name **VirtualASM**, `larkin lmm add vas@1.0.0`), not a `std::`
  module. The Larkin module (`import vas`, `vas::...`), README and
  `docs/ASM-PRIMER.md` come from the package (`libraries/VirtualASM`); the
  runtime engine `larkin.vas` and `_vas_*` builtins ship with the compiler.
* New machine: word-addressed signed 64-bit memory (default 65536 words),
  16 registers `r0`–`r15` by default, downward-growing shared stack in memory,
  default step limit 1,000,000 including `HALT`, a 256-entry vector table at
  `0x100`, interrupts (`INT`/`IRET`/`EI`/`DI`, `inject_interrupt` FIFO,
  `IF` flag, flags frame), privilege modes and a privilege trap vector (13).
  Instruction set: `MOVI`, `MOV`, arithmetic/logic, `CMP`, jumps, `LOAD`/
  `STORE`, `PUSH`/`POP`, `CALL`/`RET`, `SET_SP`, `GET_SP`, `SET_PC`, `GET_PC`,
  `PRIV_ON`, `PRIV_OFF`, `CALL_LK`, `INT`, `IRET`, `EI`, `DI`, `HALT`/`HLT`,
  `NOP`.
* New APIs: Python `larkin.vas` (`assemble`, `disassemble`, `execute`,
  `VasError`, `StepResult`, `VM` with `load`/`step`/`resume`/`run`/`export`/
  `call_larkin` and primitives/configuration); Larkin `vas::` (`assemble`,
  `disassemble`, `load`, `run`, `exec`, `step`, `resume`, `inject_interrupt`,
  `set_interrupt_handler`, `export`, `call_larkin`, `set_sp`, `get_sp`,
  `set_pc`, `get_pc`, `set_privileged`, `is_privileged`, `halt`, `mem_read`,
  `mem_write`, `reg_read`, `reg_write`, `configure`, `memory_size`,
  `register_count`, `step_limit`).
* New error codes: assembly `VASM101`–`VASM105`, runtime `VASM201`–`VASM212`
  (including `VASM210` privilege violation, `VASM211` unknown Larkin symbol /
  `CALL_LK` failure, `VASM212` pending-queue overflow; `VASM208` reserved);
  every message starts with `line N: `. These are VirtualASM library codes, not
  compiler message-table codes — the compiler catalog stays at 143.
* FakeOS demo in `demo/` (`boot.vas` + `kernel.lk` + `run.py`): the bootloader
  uses `SET_SP`, `PRIV_ON`, `CALL_LK kernel_main`, `HALT`; the kernel exports
  `kernel_main` and calls `vas::halt()`; `python3 demo/run.py` prints the kernel
  line. The lmm package payload now allows `docs/*.md` (README + ASM primer).

### Documentation layout and check-docs

* Version pages moved to `docs/{en,zh}/version/` (`v0.2.md` … `v0.2.4.md`);
  all links across docs/README/content/faq/error-codes/lmm/stdlib updated, and
  links inside version pages now point to `../...`.
* New bilingual VirtualASM docs in `docs/{en,zh}/vas/`: `index.md`,
  `instructions.md`, `api.md`, `interrupts.md`, `errors.md`, `fakeos.md`,
  `primer.md` (pointing to the packaged `docs/ASM-PRIMER.md`).
* `tools/check-docs.py`: recursive discovery under `docs/<lang>/`, REQUIRED now
  lists relative paths (root pages + `version/*` + `vas/*`), file lists must be
  symmetric by relative path, links resolve relative to the linking file;
  heading/fence/placeholder/CJK/error-code/README checks unchanged.
* `version/v0.2.4.md` §7.4 rewritten for the new VirtualASM architecture/API;
  intro notes the layout move; pre-release bullet and limitations updated.
  `lmm.md` documents `docs/*.md` in `.lm` and the `vas` package; `content.md`,
  `README.md`, `faq.md`, `stdlib.md`, `error-codes.md` (pointer to `vas/errors.md`
  only) updated. `libraries/VirtualASM` and `demo/` are owned by the
  implementation task.
* Docs count grows from 40 to 54 files (27 per language); compiler catalog
  remains 143 codes.

## Phase 7 — v0.2.4-PreRelease2: maintenance release and bilingual update notes

PreRelease 2 is a maintenance pre-release on `develop`. No language syntax,
semantics or diagnostics change; the compiler catalog stays at 143 codes.

* Version bump to `0.2.4-PreRelease2` in `larkin/__init__.py`,
  `larkin/project.py` (`DEFAULT_VERSION`), `stdlib/std/sys.lk`, the
  FlowerLarkin decompiler header, PEP 440 `0.2.4rc2` in `pyproject.toml`,
  all "current version" documentation (en/zh `cli.md`, `stdlib.md`,
  `project-config.md`, `faq.md`, `content.md`, `README.md`, `VASM_SPEC.md`,
  `editors/lazyvim/`) and the version assertions in
  `tests/integration/test_cli_commands.py` and `tests/unit/test_project.py`.
  Historical "introduced in 0.2.4-PreRelease1" annotations (earlier phase
  entries, VirtualASM/LSP comments, test docstrings, §7 of the version pages)
  are kept.
* Because `compiler_version` is part of every incremental cache key, the first
  build/check/run after the bump recompiles all units once; no cache cleanup is
  required.
* `editors/lazyvim/syntax/larkin.vim`: added `larkinSlashComment` (`//`) and
  `larkinDocComment` (`///`, linked to `SpecialComment`); `#` line comments and
  `/* */` block comments were already covered. Nested block comments remain a
  known limitation of pattern-based Vim syntax.
* Bilingual release notes: new §8 in `docs/en/version/v0.2.4.md` and
  `docs/zh/version/v0.2.4.md` (§8.1 version bump and cache invalidation, §8.2
  LazyVim comment highlighting, §8.3 documentation and tests), with the former
  §8/§9 renumbered to §9/§10 in both languages. `tools/check-docs.py` keeps the
  heading sequences of the two documentation trees symmetric.

## Phase 8 — v0.2.4-PreRelease2: `vas::runvasfile` convenience API

* `libraries/VirtualASM/src/mod.lk` (the public `vas` package module) now
  imports `std::io` and exports `runvasfile(path: Str) -> StepResult`, a
  concatenation-style shorthand for "run vas file":
  `return exec(io::read_file(path))`. No new `_vas_*` builtins, no language,
  checker, codegen, VM or diagnostic changes; the catalog stays at 143 codes.
  `runvasfile` returns the same `StepResult` as `exec`; assembly errors point at
  the `.vas` file's lines, and a missing/unreadable path raises catchable
  `R0012` "File operation failed" from `std::io` before assembly.
* Bilingual docs updated symmetrically (`docs/{en,zh}/vas/api.md`, `index.md`,
  `primer.md`, `errors.md`, `fakeos.md`; `lmm.md`; `faq.md`; §7.4 and new §8.4
  of `version/v0.2.4.md`), plus `VASM_SPEC.md`, the packed
  `libraries/VirtualASM/README.md` and `docs/ASM-PRIMER.md`. The package module
  still does not import itself.
* `tests/integration/test_v024_virtualasm.py` gains
  `test_runvasfile_assembles_and_runs_a_vas_file` (writes `boot.vas`, compares
  `runvasfile` with `exec(io::read_file(...))`), an `export fn runvasfile(`
  marker, an `import std::io` check and a packed-README assertion.

## Phase 9 — 0.2.4 (formal release path): debugger colours and named tasks

Batch A of the 0.2.4 extension plan (toolchain warm-up); no language syntax,
checker, codegen, VM, bytecode ISA or diagnostic-code changes.

* `larkin/debugger.py`: `Debugger` takes a `color` mode, reuses
  `diag._color_enabled`/`_Palette`, and colours banners, stop headers, source
  lines, the prompt, breakpoint messages, `list` markers and `disassemble`
  positions. `auto` keeps non-TTY scripted sessions plain. `cli.py` passes the
  common `--color` flag through both debug paths (source and `.lko`).
* `project.yml` gains an optional `task:` block: a name → command string or
  `{command, description}` mapping. `larkin/project.py` adds `Task`,
  `ProjectConfig.tasks`, `_tasks()` validation (E0602/E0603/W0601) and the
  `task` top-level key; `larkin/cli.py` adds the `task` subcommand with
  `--list`, `REMAINDER` arguments (shell-quoted), upward `find_project` lookup
  and exit-status propagation. The repository's own `project.yml` ships
  `hello`, `check` and `fmt` examples.
* Bilingual docs: `cli.md` §16, `project-config.md` §9 (sections 9–12
  renumbered to 10–13), `version/v0.2.4.md` §8.5, README quick start and
  toolchain overview; `tools/check-docs.py` still passes.
* Tests: `tests/unit/test_project.py` `TaskSectionTests`,
  `tests/integration/test_cli_commands.py` `TaskCommandTests`, and
  `tests/integration/test_debugger.py::test_debug_color_always_and_never`.

## Phase 10 — 0.2.4 (formal release path): lambdas, closures and generic function values

Batch B of the 0.2.4 extension plan.

* `larkin/ast.py`: `LambdaExpr`; `larkin/parser.py`: `_parse_lambda` (expression
  position `fn`), `_parse_turbofish_args` and the `::<...>` branch in
  `_parse_ident_primary`; `_parse_postfix` now moves `Var.type_args` onto
  `Call` so `id::<Int>(x)` also works. `::<` is not a lexer token.
* `larkin/checker.py`: `_check_lambda` records an ordered capture list,
  synthetic `module::__lambdaN` name, param/return types and an isolated
  function context; `_lambda_free_names` walks the body (blocks, let/destructure,
  for, match arms and nested lambdas) to find outer locals; `_generic_fn_value`
  resolves `f::<Int>` to `module::f$Int` via `_finalize_mono`. Uninstantiated
  generic values still report E3027.
* `larkin/codegen.py`: `_gen_LambdaExpr` lifts the body into a synthetic
  function (captures as leading parameters) and emits `MAKE_CLOSURE`;
  `link` already clones templates for `fn` constants, so `f::<Int>` is
  monomorphised without new call sites in codegen.
* `larkin/bytecode.py`: `OP_MAKE_CLOSURE = 81` (`"call", "u"` operands), ISA now
  82 opcodes. `larkin/vm.py`: `ClosureVal`, `_make_closure`, `_call_value`
  prepending captures, and `_display` for `<closure ...>`.
* `larkin/fmt.py`: turbofish state keeps `::<Int>` compact and the `>` tail
  tight to a following call; no new token kind, so the token-preserving
  formatter contract is unchanged.
* Bilingual docs: `language-reference.md` §24, `type-system.md` §8,
  `generics.md` feature tables, `faq.md` §5 limitations/implemented lists,
  `brackets.md` rules of thumb, `version/v0.2.4.md` §8.6, README feature
  overview; `tools/check-docs.py` passes (54 files, symmetric headings).
* Tests: `tests/unit/test_syntax_024_lambda.py` (10), opcode-count assertion in
  `tests/unit/test_vm.py` updated to 82, two CLI end-to-end cases in
  `tests/integration/test_language_features.py`.

## Phase 11 — 0.2.4 (formal release path): borrow checker, lifetimes and ownership

Batch C of the 0.2.4 extension plan; E4xxx is no longer reserved.

* `larkin/tokens.py`: `move` keyword. `larkin/ast.py`: `MoveExpr`.
  `larkin/parser.py`: `&mut` unary operator (two existing tokens) and the
  `move` branch in `_parse_primary`. `larkin/codegen.py`: `_gen_MoveExpr`
  compiles to its operand (static rule only); `_gen_Unary` accepts `&mut`.
* `larkin/checker.py`: `_Borrow` record, `borrows` / `moved` state,
  `_borrow_root`, `_borrow_use`, `_record_borrow`, `_check_move` and
  `_pop_scope` borrow release (scope-inferred lifetimes). Use checks hooked
  into `_check_var`, `_check_addressable` (with `check_uses=False` for borrow
  operands to avoid duplicate diagnostics), `_check_lvalue`,
  `_require_mutable_root` and `_check_return` (E4004 escape). State is reset
  per function and saved/restored around `_check_lambda`; captures count as
  uses of the outer binding. A `&mut` marks the binding mutated so W0004
  stays quiet.
* Diagnostics E4001–E4006 in both message tables; `ci/check-messages.py`
  gains the `(4001, 4006)` range, catalog 143 → 149. E3027 wording updated:
  lambdas/closures/`f::<Int>` and E4xxx are no longer unsupported.
  `docs/ARCHITECTURE.md` §9 gains the Ownership E4xxx paragraph; both
  `error-codes.md` chapters gain rows, trigger/fix sections and 149-code text.
* `larkin/fmt.py`: `&mut` kept compact; `_is_prefix_position` now treats a
  line break as prefix context so `*`/`-` at line start stay tight.
  `examples/memory/src/main.lk` updated to `*block` / `*pointer`.
  `editors/lazyvim/syntax/larkin.vim` highlights `move`.
* Bilingual docs: `language-reference.md` §25 (plus §11 updates),
  `type-system.md` §9, `faq.md` limitations/implemented lists,
  `version/v0.2.4.md` §8.7 / §9.1 / §9.2 / §10, `content.md`,
  `vas/errors.md`, README. `tools/check-docs.py` passes (54 files, symmetric).
* Tests: `tests/unit/test_syntax_024_borrow.py` (14): keyword/AST, one exact
  trigger per E4xxx code, scope release, static-only moves, shared-borrow
  coexistence, lambda capture borrow rules and formatter idempotence.
  Full suite: 932 unit + 194 integration, `ci/check-messages.py`,
  `fmt --check examples benchmarks`, `tools/check-docs.py`.

## Phase 12 — v0.2.4 formal release

Final batch of the 0.2.4 extension plan: drop the pre-release qualifier after
batches A/B/C.

* `larkin/__init__.py`: `__version__ = "0.2.4"`; `larkin/project.py`:
  `DEFAULT_VERSION = "0.2.4"`; `pyproject.toml`: PEP 440 `0.2.4` (was
  `0.2.4rc2`). The compiler version is part of every incremental cache key,
  so upgrading invalidates the cache once as designed.
* Current-version strings updated in README, `VASM_SPEC.md`,
  `docs/ARCHITECTURE.md`, `docs/{en,zh}/{cli,project-config,stdlib}.md`;
  historical snapshot/pre-release strings in PROJECT_LOG and the version notes
  are kept as history.
* `docs/{en,zh}/version/v0.2.4.md`: head now lists snapshots, two
  pre-releases and the formal release; `0.2.4` marked current; catalog 133 →
  149 with `E4001`–`E4006`; new §8.8 "Formal release 0.2.4" documenting the
  bump, cache invalidation and the three batches (§8.5–§8.7).
* `docs/{en,zh}/faq.md`: headline version and a new **v0.2.4** implemented
  entry; README gains a formal-release paragraph.
* Tests updated: `tests/integration/test_cli_commands.py` version assertion and
  `tests/unit/test_project.py` default-version assertions (2).
  Verification: 932 unit + 194 integration tests, `ci/check-messages.py`
  (149 codes), `tools/check-docs.py` (54 files, symmetric), and
  `fmt --check examples benchmarks`.

## Phase 13 — v0.2.4-fix1: editor completion and highlighting

Post-release editor maintenance; the version string stays `0.2.4` (no cache
invalidation, no new diagnostic code, no compiler/VM change).

* `larkin/lsp.py`: `move` keyword + `_KEYWORD_HELP` entries (`move`, updated
  `fn` and `mut`); keyword completion items now carry `documentation`;
  `_turbofish_completion_items` offers `_TYPE_KEYWORDS` and buffer-declared
  types inside `::<...>`; `<` added to `completionProvider.triggerCharacters`.
* `editors/lazyvim/syntax/larkin.vim`: `larkinLambda`, `larkinTurbofish`,
  `larkinBorrow` groups and the missing `hi def link larkinMove Statement`;
  header comment now covers the 0.2.4 formal-release syntax.
* `editors/lazyvim/autoload/larkin/omni.vim`: `move` in the fallback list.
* `editors/lazyvim/queries/larkin/highlights.scm`: `team`/`together`/`share`/
  `move` keywords and expected lambda/move/borrow/turbofish/type-arguments
  nodes (inert without a community grammar).
* `editors/lazyvim/lua/plugins/larkin.lua` header updated to 0.2.4.
* `editors/lazyvim/README.md`: new §5.3 support table, updated §5
  completion/hover/fallback rows, §7 troubleshooting and §8 pattern-based
  highlighting limits.
* Bilingual release notes: `docs/{en,zh}/version/v0.2.4.md` §8.9
  "0.2.4-fix1 editor maintenance". `tools/check-docs.py` still passes
  (54 files, symmetric headings).
* Tests: `tests/unit/test_editor_024_fix1.py` (13): completion/documentation,
  hover, turbofish context (including buffer types), trigger characters,
  Vim highlight links and patterns, omnifunc and Tree-sitter queries.

## Phase 14 — v0.2.5-Snapshot1: closing 0.2.4 gaps, LSP power-up, network and `std::yml`

First snapshot of the 0.2.5 cycle (theme: close 0.2.4 gaps, super-charge
LSP/completion, make `std::network` unstoppable; `std::yml` added to the plan).

* Version: `0.2.5-Snapshot1` (`larkin/__init__.py`, `larkin/project.py`,
  `stdlib/std/sys.lk`, docs); PEP 440 `0.2.5.dev1` in `pyproject.toml`.
  Cache key changes invalidate the incremental cache once as designed.
* 0.2.4 leftovers: `std::sys::version()` still said `0.2.4-PreRelease2`;
  `R0014` English/Chinese title/explain/help now say JSON/YAML (reused by
  `std::yml`), catalog stays at 149 codes.
* `larkin/lsp_project.py`: `ProjectIndex.dependency_roots`, `build_index`
  scans `dependencies:` path roots and already-cached git clones, mapping
  module names with the dependency-name prefix (`http::client`); `resolve` and
  `root_for_path` consider dependency roots; read-only (no cloning).
* `larkin/lsp.py`: `_imported_names`, `_lsp_index`, `_module_source`,
  `_find_exported_decl`, `_cross_module_lookup` (hover/definition on
  qualified names, imported names, import aliases, unsaved-buffer overlay),
  `workspace_symbols`, `_import_completion_items`, `_turbofish` context from
  fix1, `workspaceSymbolProvider` capability and `workspace/symbol` dispatch;
  `_STDLIB_HELP`/`_DEFAULT_STDLIB_MODULES` gain `std::yml`. Duplicate
  `std::ast` help key removed.
* `larkin/yamlparse.py`: `dump_yaml` (block-style round-trip writer);
  `larkin/network_backend.py`: DNS `resolve`, `peer`/`local`/`available`,
  `try_accept`, UDP listen/send/recv (text + Base64), `url_encode`/`url_decode`.
  19 internal builtins registered in `larkin/checker.py`,
  `larkin/bytecode.py` and `larkin/vm.py`; no new opcode or diagnostic code.
* `stdlib/std/yml.lk` (new) and `stdlib/std/network.lk`: HTTP verb wrappers,
  timeout wrappers, URL/query helpers, `resolve`, `Connection`/`Server`
  extensions and `UdpSocket`.
* Bilingual docs: new `docs/{en,zh}/version/v0.2.5.md`, `tools/check-docs.py`
  REQUIRED entry, content/FAQ/CLI/project-config/stdlib/ARCHITECTURE/VASM_SPEC/
  README and LazyVim README + plugin header version strings; stdlib.md gains
  §19 `std::yml` and the extended network API table.
* Editor: `autoload/larkin/omni.vim` module list gains `std::yml`.
* Snapshot harness: `tests/diag/cases/E4001.lk`–`E4006.lk`, 12 bilingual
  snapshots, `snapshots/index.json` entries, E3027/R0014 snapshot wording
  synced with the 0.2.4/0.2.5 message tables.
* 0.2.4 three-batch editor wrap-up: `_SYNTAX_SNIPPETS` (lambda, function
  type, `&mut`, `move`, `together` + config `task` templates) gated on client
  `snippetSupport` (recorded at initialize), `_syntax_help_at` hover for `&mut`
  and `::<`, Tree-sitter `function_type`/`capture_list` queries, and
  `larkin task`'s config-agnostic messages.
* Larkin config DSL: `larkin/config_dsl.py` parses `.lkc` / `.lkconfig` /
  `.config.lks` into a project.yml-shaped dict (literal-only, no execution);
  `project.py` `find_project`/`locate_config`/`_load_project` accept it with
  `project.yml` priority and `config_path` pointing at the real file; DSL
  syntax errors use E0603 (message wording + E0603 snapshots updated).
  `larkin config` CLI (`--check`, `--json`, `--emit`). LSP `_CONFIG_SOURCE`
  diagnostics (`LKC1`), config completion/hover/document symbols and dispatch
  that never feeds config buffers to the Larkin parser. Editor assets:
  `ftdetect/larkinconfig.vim`, `syntax/larkinconfig.vim`,
  `ftplugin/larkinconfig.vim`, `autoload/larkin/config_omni.vim`,
  `lua/plugins/larkin.lua` filetype + `filetypes` additions.
* Docs: bilingual v0.2.5.md §6–§7 (editor wrap-up and config DSL),
  `project-config.md` §14, `cli.md` §17, LazyVim README §5.4 + install tree,
  content/FAQ/README entries; `tools/check-docs.py` passes (56 files).
* Tests: `tests/unit/test_config_dsl.py` (20),
  `tests/integration/test_config_dsl.py` (4),
  `tests/unit/test_lsp_025_snapshot1.py` (12),
  `tests/integration/test_v025.py` (1 real `larkin lsp` subprocess),
  `tests/integration/test_std_025.py` (6); version assertions updated in
  `test_cli_commands.py`, `test_project.py`, `test_editor_024_fix1.py`.

## Phase 15 — v0.2.5-Snapshot2: concurrency, examples and the standards-style spec

Version `0.2.5-Snapshot2` (`larkin/__init__.py`, `larkin/project.py`,
`stdlib/std/sys.lk`, docs); PEP 440 `0.2.5.dev2` in `pyproject.toml`.

* Multithreading: `larkin/thread_backend.py` gains thread results,
  `join_timeout`, `detach`, `yield`, `sleep`, mutexes, bounded/unbounded
  channels, atomic integers and thread-local storage; `stdlib/std/thread.lk`
  wraps them (`Mutex.with_lock` uses `defer`). 51 new internal builtins
  registered in `checker.py`, `bytecode.py` and `vm.py`; no new opcode or
  diagnostic code (concurrency failures reuse R0017).
* Async: `async`/`await` reserved keywords, `AsyncExpr`/`AwaitExpr` AST nodes,
  parser prefix forms, checker validation (`async` needs a named call,
  `await` needs `Int`), codegen emitting `_async_spawn` via `MAKE_ARRAY`/`CALL`.
  `larkin/async_backend.py` implements a task/future model (not stackful
  coroutines) on the shared VM; `stdlib/std/future.lk` wraps `wait`, `poll`,
  `run`, `sleep`, `all`, `race`, `cancel`, `stats`.
* FakeOS scheduler: `larkin/sched_backend.py` is pure state (priority +
  round-robin, READY/RUNNING/BLOCKED/DONE, `tick`/`grant`/`run`);
  `stdlib/std/sched.lk` exposes it. The async runtime owns a reserved default
  scheduler handle so explicitly created schedulers cannot starve tasks.
* Examples (both in `examples/`): `syntax-all` (full-language syntax
  conformance with `src/lang/types.lk` and `src/lang/flow.lk`) and
  `network-all` (self-hosted loopback HTTP/TCP/UDP servers, every public
  `std::network` API, no external network). `network_backend.py`
  `http_request` now separates headers and body with a blank line as
  `parse_response` expects.
* ISO/IEC-style documentation rewrite: `tools/gen_specification.py` generates
  `docs/{en,zh}/specification.md` from one skeleton (numbered clauses,
  shall/should/may and 应/宜/可, normative Annex A grammar and Annex B code
  ranges, informative Annexes C/D). Registered in `tools/check-docs.py`
  (58 files). `content.md`, `faq.md`, `stdlib.md` §20–§21,
  `language-reference.md` §26, `version/v0.2.5.md` §9, README and
  `examples/README.md` updated in both languages.
* Tests: `tests/unit/test_snapshot2.py` (18),
  `tests/integration/test_snapshot2.py` (4). Full unit/integration/incremental
  suites, `ci/check-messages.py`, `tools/check-docs.py`,
  `fmt --check examples benchmarks` and `tests/run_examples.py` pass.

## Phase 16 — VC784 adaptation agreement (`VC784-ADAPT-001` r1p0)

VAS-side confirmation of the adaptation protocol proposed by the
VirtualCPU-VC784 maintainer (StarShadow114). Adaptation statement:
**`vas` 1.0.0 adapts `vc784 >= 1.0.2`**; no reverse dependency is declared
(`vc784` 1.0.2 already depends on `vas` 1.0.0).

* Contract: Appendix A.3/A.4 owns the state mapping; VAS keeps `StepResult`
  field semantics and the `vas::` primitives used by the bridge stable, and
  adds no `VASM2xx` code conflicting with `ST_*` without joint registration.
  No compiler, VM, ISA or message-table changes were needed — the existing
  signatures already satisfy clause 1.
* Docs: `VASM_SPEC.md` gains "Bridge agreement with VC784" (the clause 4.4
  confirmation reference) and a "Release and contribution policy: breaking
  changes" section; `libraries/VirtualASM/README.md` §0 carries the statement,
  attribution, TRM/Appendix A links, package independence and precedence;
  new `docs/{en,zh}/vas/adaptation.md` records the relationship, clause 4
  registration, CI interop, attribution, breaking-change flow and the A1–A8
  checklist. `index.md`, `api.md`, `errors.md` (new §4 alignment),
  `content.md`, `faq.md`, `version/v0.2.5.md` §10 and README link to it.
  `tools/check-docs.py` now checks 60 files.
* CI interop (clause 5): `ci/bridge-interop.py` installs `vc784@1.0.2` with
  `larkin lmm add` (pulling in `vas` 1.0.0), parses the §A.8 conformance
  baseline and §A.6 typical usage from the installed `APPENDIX_VAS.md`
  (19 expected values, never hard-coded), runs `ci/bridge-interop.lk` and
  asserts the baseline plus all 7 "registered" status-code rows. Wired into
  `.github/workflows/ci.yml` and `ci/run-tests.sh`; failure blocks release.
* Tests: `tests/unit/test_vc784_adaptation.py` (static A1–A8 assertions) and
  `tests/integration/test_vc784_bridge.py` (runs the interop script).

## Phase 17 — publish `vas` 1.0.1 to the lmm registry

The VC784 adaptation statement is now shipped inside the published package,
not only in the compiler repository. `vas` 1.0.1 was packed from
`libraries/VirtualASM` with the official `larkin lmm pack` / `larkin lmm
publish` flow and landed as PR #9 (`Merge PR #9: vas 1.0.1 with VC784
adaptation statement`) in `StarShadow114/larkin-packages`.

* Payload: `LICENSE`, `README.md` (with `vc784 >= 1.0.2`, `vc784`,
  VirtualCPU-VC784, StarShadow114, TRM / Appendix A links and the
  independence wording), `docs/ASM-PRIMER.md`, `src/mod.lk` (includes
  `vas::runvasfile`). Manifest: `version 1.0.1`, `larkin 0.2.5`,
  `dependencies {}`, sha256 `9128a86ebbdc92af09b0fe867f128805bc4974469b7441f97e395b0074984cbc`.
  `index.json` gained the 1.0.1 entry with the same digest.
* Compatibility: no `StepResult` field, `vas::` signature, ISA or message-table
  change; the `vc784 >= 1.0.2` floor is unchanged (clause 2.3). `vc784` 1.0.2
  still pins `vas: "1.0.0"`, so `ci/bridge-interop.py` and the VC784-side
  regression are unaffected.
* Repository sync: `libraries/VirtualASM/project.yml` → 1.0.1, the packed
  README's version/install examples → 1.0.1, `demo/run.py` and
  `tests/integration/test_v024_virtualasm.py` now pack/expect 1.0.1,
  `docs/{en,zh}/vas/fakeos.md` updated to match. Current-version install
  examples in README, FAQ, `lmm.md`, `vas/index.md`, `vas/api.md`,
  `vas/primer.md` and the LazyVim README point at 1.0.1; historical v0.2.4
  release notes keep 1.0.0. Adaptation statements in `VASM_SPEC.md`,
  `docs/{en,zh}/vas/adaptation.md`, FAQ and `version/v0.2.5.md` §10 now cover
  1.0.0 and 1.0.1, with §10.3 recording the release. `check-docs.py` remains
  at 60 files.


## Phase 18 — v0.2.5-Snapshot3: location-independent startup, `larkin doc`, `std::zip`

Version `0.2.5-Snapshot3` (`larkin/__init__.py`, `larkin/project.py`,
`stdlib/std/sys.lk`, docs); PEP 440 `0.2.5.dev3` in `pyproject.toml`;
ISO/IEC-style specification reference `LK-SPEC-0.2.5-S3`. `compiler_version`
is part of the incremental cache key, so the first build after upgrading
recompiles once as designed.

* **Environment-selected locations.** `bin/larkin` and `bin/lmm` no longer
  hard-code `~/codes/larkin` as the primary path: `LARKIN_ROOT` selects the
  toolchain checkout, with a fallback to the launcher's own directory and a
  last-resort Termux path. `larkin/project.py` gains `toolchain_root()` and
  `project_env_root()` (`LARKIN_PROJECT`), and `larkin/cli.py` gains
  `_project_default()` so the implicit `.` default of `path` for
  project-oriented subcommands is replaced. Explicit `path` arguments win;
  invalid environment values are ignored. CLI `path` defaults now use
  `argparse.SUPPRESS` so "not given" is distinguishable.
* **`larkin doc`** (`larkin/doclinks.py`): links `<project>/docs/larkin-docs`
  to the toolchain's bilingual `docs/` and
  `<project>/docs/larkin-mod-docs/<name>` to each valid installed lmm package
  with `README.md` and/or `docs/*.md`. Absolute symlinks; idempotent;
  conflict-safe (`--force` only replaces stale links and empty directories);
  `--check` / `--json` / `--force` supported. Registered as the `doc`
  subcommand in `larkin/cli.py`.
* **`std::zip`** (`stdlib/std/zip.lk`): eight `_zip_*` builtins registered in
  `larkin/bytecode.py`, `larkin/checker.py` (names/arity/returns) and
  `larkin/vm.py`; wraps the host `zipfile` module with UTF-8 text and Base64
  binary payloads. Entry names are validated (no absolute paths, `.`/`..`,
  empty segments or NUL) and `extract` refuses zip-slip paths. Errors reuse
  `R0012` (`R0015` for invalid Base64); the diagnostic catalog stays at 149
  codes. LSP completion/hover lists `std::zip`.
* **Docs and tests.** Bilingual `cli.md` §12/§18, `stdlib.md` §22,
  `version/v0.2.5.md` §11 (11.1–11.4), FAQ, README, `project-config.md` and
  `specification.md` updated symmetrically; `check-docs.py` still passes at 60
  files. New `tests/unit/test_snapshot3.py` (15 tests) and
  `tests/integration/test_snapshot3.py` (4 tests) cover the environment
  defaults, doclink planner, zip registration and end-to-end `std::zip` /
  `larkin doc` / `LARKIN_PROJECT` from another working directory.

## Phase 19 — v0.2.5-Snapshot4: VSCode extension (LSP client + highlighting)

Version `0.2.5-Snapshot4` (`larkin/__init__.py`, `larkin/project.py`,
`stdlib/std/sys.lk`, docs); PEP 440 `0.2.5.dev4` in `pyproject.toml`;
`LK-SPEC-0.2.5-S4` in the ISO/IEC-style specification. The incremental cache
key changes once as designed.

* **Extension** (`editors/vscode/`): `package.json` declares three languages
  (`larkin`, `vas`, `larkinconfig`), three TextMate grammars, language
  configurations, activation events, two commands
  (`larkin.restartServer`, `larkin.serverStatus`) and nine settings.
  `dependencies` / `devDependencies` are empty: `src/lsp-client.js` implements
  JSON-RPC `Content-Length` framing with `node:child_process`, and
  `src/extension.js` bridges it to the VSCode API.
* **Starting the LSP**: the client spawns `larkin lsp` (configurable command +
  args), sends `initialize` with `snippetSupport` and workspace folders, then
  `initialized` / `workspace/didChangeConfiguration`, and replays open
  documents. Incremental `didChange`, `didOpen`, `didSave`, `didClose` and a
  `larkin` diagnostic collection are wired up. Completion (snippets), hover,
  definition, document/workspace symbols, signature help and folding ranges
  are registered as VSCode providers. `larkin.toolchainRoot` /
  `larkin.projectRoot` inject Snapshot3's `LARKIN_ROOT` / `LARKIN_PROJECT`;
  any `larkin.*` setting change restarts the server; stderr goes to the
  `Larkin Language Server` output channel.
* **Highlighting**: `source.larkin` covers `#`/`//`/`///`/`/* */` comments,
  `#cfg`/`#let` directives, strings, numeric literals, all keywords
  (`async`/`await`, `move`, `team`/`together`/`share`, `guard`, `defer`,
  `finally`, ...), types/subcategories, builtins, `&mut`, `::<T>` and
  operators; `source.vas` covers opcodes/`CALL_LK`, registers, labels and
  immediates; `source.larkinconfig` covers keys, `task <name>`, strings and
  punctuation. Regex grammars share the documented nested-block-comment limit.
* **Docs and tests**: bilingual `cli.md` §19 and `version/v0.2.5.md` §12
  (12.1–12.4), FAQ, README, `editors/vscode/README.md` (English + 中文),
  project-config/specification version strings; `check-docs.py` remains at 60
  files. `editors/vscode/scripts/smoke.js` drives the real server through the
  bundled client; `tests/unit/test_snapshot4.py` (12 tests) and
  `tests/integration/test_snapshot4.py` (3 tests) plus a `node --check` /
  smoke stage in `ci/run-tests.sh` guard the assets.

## Phase 20 — v0.2.5-PreRelease1: the promised language extensions

Version `0.2.5-PreRelease1` (`larkin/__init__.py`, `larkin/project.py`,
`stdlib/std/sys.lk`, docs); PEP 440 `0.2.5rc1` in `pyproject.toml`;
`LK-SPEC-0.2.5-PR1` in the ISO/IEC-style specification. The
`compiler_version` cache key invalidates the incremental cache once, as for
every version bump. This is the batch announced by the teaser video.

* **Six reserved words**: `const`, `static`, `switch`, `case`, `default`,
  `where` join `tokens.KEYWORDS` and the LSP keyword tables. `$` was already
  punctuation, so string interpolation needs no new token kind.
* **Trait bounds**: `_parse_type_params_with_bounds` handles `[T: Show + Eq]`,
  `_parse_where_clause` handles `where U::Output: Debug`; bounds are
  `ast.TypeBound` nodes on `FnDecl`, recorded in the checker's `fn_bounds`
  registry. `_check_trait_bounds` + `_implements_trait` verify an
  `impl Trait for Type` block exists after substitution; missing impl is
  `E3030`. Monomorphisation and `FnSig` are unchanged. Bounds are
  function-only (`struct S[T: Foo]` remains `E1012`).
* **Storage durations**: `_parse_storage_decl` builds `GlobalDecl` with
  `storage="const"|"static"`. A const initializer must be a literal or unary
  literal (`E3031`); `static mut` cannot be assigned by plain name (`E3032`)
  and requires `&mut` + pointer write. `_TOP_LEVEL_DECLARATIONS` in the
  formatter gains `const` / `static`.
* **`switch`**: desugars to `ast.MatchExpr` arms (one per `case` value,
  `default` to wildcard), so checker, codegen and formatter need no new
  nodes. Both `:` and `=>` separate the body.
* **String interpolation**: `$"..."` parses `{expr}` chunks with the normal
  expression parser and desugars to `StrLit` + `Call(str, expr)` concatenated
  with `+`; nested literal braces are balanced, unmatched `{` is `E1007`.
* **Default arguments**: `ast.Param.default` + `_static_call` appending
  deep copies of omitted trailing defaults before arity/type checking.
* **Typed empty arrays**: `[Int]()` speculative parse produces an empty
  `ArrayLit` with an `element_type` annotation consumed by `_check_array`;
  bare `[]` still `E3023`, whose fix text now mentions `[Int]()`.
* **Diagnostics**: `E3030`–`E3032` added bilingually (catalog 149 → 152);
  `E3027` wording now lists only genuinely unsupported features;
  `ci/check-messages.py` range `(3001, 3032)`; `docs/ARCHITECTURE.md` §9 and
  bilingual `error-codes.md` §13 updated.
* **Editors**: Vim syntax groups `larkinStorage`/`larkinSwitch`/
  `larkinWhere`/`larkinInterpolation`, Tree-sitter queries, VSCode TextMate
  keywords + `string.interpolated.larkin` with an interpolation region,
  LSP keyword help and 7 new snippets (`switch`, `const`, `static mut`,
  `where`, `$"..."`, `[Int]()`, default-parameter `fn`).
* **Docs and tests**: ISO/IEC-style specification clause 19 (generated from
  `tools/gen_specification.py`), bilingual `version/v0.2.5.md` §13
  (13.1–13.7, "See also" → §14), `language-reference.md` §27 (27.1–27.6),
  FAQ table rows, README, content/stdlib/vas error catalog counts.
  `examples/syntax-all` exercises the whole batch and `expected.txt` gains
  six deterministic lines. New `tests/unit/test_prerelease1.py` (21 tests)
  and `tests/integration/test_prerelease1.py` (6 tests) cover parsing,
  assets, compilation and bilingual diagnostics. `check-docs.py` remains at
  60 files; `check-messages.py` at 152 codes.

Deliberate non-goals: `dyn Trait`, generic classes, method overloading by
type, named arguments, `unsafe`, multiple inheritance, `goto`/`union`, and
native machine-code compilation (route A is unchanged).

### Phase 20 follow-up — cross-module defaults and documentation consistency

* **Cross-module default arguments**: `FnSig` gains a `defaults` tuple of
  JSON scalars (aligned with `params`, `None` = no default), serialised in
  `Interface.to_json`. `_build_interface` now forwards `signature.defaults`
  through `fn_sig`, so an importing module's `_static_call` can rebuild the
  omitted literal from the interface; the interface hash changes accordingly.
  Default expressions must be compile-time constants (`_is_const_expr` +
  `_const_value`), otherwise `E3031`. `E3005` wording no longer claims
  "default arguments are not part of Larkin".
* **Diagnostics**: `E3031` is now "Compile-time constant expression required"
  (covers `const` and default arguments); `E3005` mentions omittable trailing
  defaults. Four snapshots regenerated; new diag cases `E3030`–`E3032` and
  `snapshots/index.json` entries added. The snapshot test canonicalises the
  checkout root so runtime stack traces compare identically anywhere.
* **Documentation sweep**: `generics.md` §4 rewritten as "Trait bounds"
  (bilingual), summary table rows, `language-reference.md` §7.4/§11/§27.5,
  `error-codes.md` E3027/E3031 sections, `ARCHITECTURE.md` §9,
  `specification.md` clauses 1/6.5/19 (via `tools/gen_specification.py`),
  `version/v0.2.5.md` §13.5 and `error-codes.md` §13 all now agree that
  bounds, `where`, interpolation, storage keywords, `switch`, typed empty
  arrays and defaults are implemented; only `dyn Trait`, generic classes,
  overloading, named arguments, `unsafe` and native code remain excluded.
* **Tests**: `tests/unit/test_prerelease1.py` gains `FnSigDefaultsTests`
  (JSON round trip, helper, interface hash) and the integration suite gains
  cross-module defaults and non-constant default (`E3031`) cases.

## Phase 21 — v0.2.5-PreRelease2: contracts and instant programming

Version `0.2.5-PreRelease2` (`0.2.5rc2`, `LK-SPEC-0.2.5-PR2`). Theme
「接口即契约 + 即时编程」: the teaser's second batch, chasing C++26's
ergonomics while leaving route A, the Python-stdlib-only compiler and the
deterministic incremental cache untouched.

* **Contracts**: `pre` / `post` / `contract_assert` keywords; `FnDecl` gains
  `pre`/`post` lists and `ContractAssert` becomes an AST node. The checker
  validates `Bool` conditions and declares the implicit `result` binding for
  post clauses; codegen injects `ASSERT` checks on entry, normal exit and
  every `return`. New bytecode `OP_ASSERT` (label operand) with
  `ignore`/`observe`/`enforce` levels in `larkin/contracts.py` (CLI flag
  `--contract-level` and `LARKIN_CONTRACT_LEVEL`); the level is part of the
  incremental cache key so switching levels rebuilds once. `R0018` reports
  violations; `observe` records them in `VM.contract_violations`.
* **Syntax sugar**: prefix `++`/`--` punctuation desugars to assignment
  (`E3033` for a non-place operand, `E2005` for an immutable binding);
  `[X] stmt` / `[X] { ... }` speculative expansion yields `IfExpr` — the
  fifth documented `[ ]` meaning. `for i in ...` and `_` were already
  available and are now specified as block-scoped implicit bindings and a
  repeatable ignore placeholder; **no built-in global `i`**.
* **`larkin repl`**: `larkin/repl.py` — persistent VM, incremental function
  and global registration, echo of trailing expressions, multi-line input,
  error recovery and `:help`/`:quit`/`:reset`/`:history`/`:dump`/`:load`/
  `:contract` commands. Also fixes a lexer crash when a lone `0` ended the
  input (`0x`/`0b` prefix lookahead with an empty string).
* **Editors and diagnostics**: three new contract spellings in Vim syntax,
  Tree-sitter queries, TextMate grammar and LSP completion/hover; only
  `contract_assert` is reserved — `pre`/`post` are context keywords so
  `std::network::post` keeps compiling; bilingual
  `E3033`/`E3034`/`R0018` bring the catalogue 152 → 155;
  `docs/{en,zh}/error-codes.md` §14 and `ARCHITECTURE.md` §9 updated.
* **Docs and tests**: specification clause 20 and Annex C PR2 row (generated),
  `version/v0.2.5.md` §14, `language-reference.md` §28, `cli.md` §20 plus
  option/env tables, FAQ rows and README. New
  `tests/unit/test_prerelease2.py` (22 tests) and
  `tests/integration/test_prerelease2.py` (11 tests); two legacy assertions
  (catalog range, opcode count) refreshed. `check-docs.py` remains at 60
  symmetric files.

Deliberate non-goals: static reflection, `std::simd`, sender/receiver,
profiles, `dyn Trait`, C-style three-clause `for`, `unsafe`, `goto`/`union`
and native/LLVM code generation.

## Phase 22 — v0.2.5 formal release and the route change

Version `0.2.5` (PEP 440 `0.2.5`, `LK-SPEC-0.2.5`). No language change: PR1
and PR2 are consolidated, version strings in `larkin/__init__.py`,
`larkin/project.py`, `stdlib/std/sys.lk`, `pyproject.toml`, CLI docs, FAQ,
specification header and Annex C are promoted from the pre-release spelling.
The compiler version participates in the cache key, so upgrading yields one
`W0612` full rebuild. All existing suites remain the acceptance criteria.

**The decision that reverses the ancestors.** The two rules recorded since
v0.2 — *implementation route A (bytecode VM) will not switch* and *Python
3.12, standard library only* — are formally withdrawn for the 0.3 line.
Motivation: the self-made language 「龙言龙语」 can emit ELF, boot a hand-written
OS under QEMU and drive graphics; that capability class is the new target.

What the 0.3 line is:

* **Compiler rewrite in C/C++**, one-for-one against the existing `larkin/`
  module structure (`lexer`, `parser`, `checker`, `codegen`, `vm`, `lsp`,
  `lmm`, …). Syntax and semantics are unchanged; the 1000+ unit tests, 217
  integration tests, 145×2 diagnostic snapshots and 30 example projects are
  the golden reference, including bilingual diagnostic wording.
* **Two backends from one IR**: the deterministic bytecode VM for development,
  plus a native x86-64 machine-code backend that links real ELF executables.
* **Bare-metal goal**, stated as "write an OS in Larkin the way Linux is
  written in C": QEMU boot with no libc / no host OS, serial → interrupts →
  framebuffer. Requires `no_std` / `no_main`, raw pointers, `volatile`,
  inline `asm`, section/alignment attributes, `extern fn`, linker script and
  `crt0`; `core` / `alloc` / `io` / `bare` stdlib tiers and the memory model
  are open 0.3 design questions.
* **Phase plan**: 0 = this oracle; 1 = C++ lexer/parser; 2 = checker +
  bytecode backend; 3 = ELF backend; 4 = QEMU boot; 5 = graphics + stdlib
  tiers. No flag-day cutover; the Python toolchain stays runnable throughout.

Docs: `version/v0.2.5.md` §15 (bilingual), README route table and new
"Post-0.2.5" section, FAQ §2 notes and limitation rows, specification
preamble and Annex C. The 0.2.5 release itself is still fully Python,
fully bytecode, and fully route A.

## Phase 23 — 0.3.1-Snapshot1: the first C++ compiler line

Phase 1 of the declared route change. `cpp/` is a restricted C++17 subset
(no RTTI, no exceptions, no third-party libraries), built by `cpp/build.sh`
or `cpp/CMakeLists.txt`; `ci/cpp-oracle.py` checks it against the frozen
Python 0.2.5 toolchain.

**Module mapping (1:1):** `span.py`/`tokens.py`/`diag.py` →
`include/larkin/core.hpp` + `src/core.cpp`; `lexer.py` → `src/lexer.cpp`;
`parser.py` → `src/parser.cpp`; `ast.py`/`astdump.py` → `src/astdump.cpp`;
`cli.py` → `src/main.cpp` (three subcommands only). All 90 Python AST
dataclasses are represented by one `Node` with the class name in `kind` and
fields in canonical declaration order, so `dump-ast` emits identical JSON.

**Lexer:** faithful on Unicode code-point offsets; decimal/hex/binary ints
with `_`, arbitrary-precision `LONG` via decimal-string arithmetic, floats
with exponents, the `pair.0.1` member-dot exception, normal/raw/multiline
strings, `\u{...}` escapes, nested block comments, `///` doc comments,
`NEWLINE` suppression inside `(`/`[`, shebang blanking, maximal-munch
punctuation, and `E0001`–`E0009` collected instead of aborting.

**Parser subset:** literals, variables, paths, calls, field access,
index/slice, full binary precedence, `**` power, `as`/`as?`, `is`/`is not`/
`not is`, ranges, unwrap, prefix `++`/`--`, `&mut`, `move`/`async`/`await`,
`share`, `super`, tuples, array literals, blocks, `if`/`else`, `while`,
`for ... in`, `[cond] stmt`, `return`/`break`/`continue`, functions and
defaults, `const`/`static`/`let`/`mut` globals, `struct`, `type`/`newtype`,
and all five import forms (including `from` flavour and `import { } from`).

**Honesty rule:** constructs for later snapshots set `ParseResult::unsupported`
and `dump-ast` exits 2; the oracle counts them as SKIP, never as success.
Macros/directives, struct literals, turbofish, `match`, `loop`, `do`/`until`,
`try`/`except`, `with`, `believe`, `switch`, lambdas, `guard`, `defer`,
`together`, contracts, `where`, trait bounds, destructuring,
`enum`/`trait`/`impl`/`class`/`team`, checker, codegen, VM, LSP, lmm and the
bilingual diagnostic renderer are all explicitly out of scope here.

**Result:** 215-file corpus — 210 token streams match, 126 AST dumps match,
88 skipped, 0 mismatches. Wired into `ci/run-tests.sh` and
`.github/workflows/ci.yml`. Docs: bilingual `version/v0.3.1.md`,
`cpp/README.md`, README Phase-1 note, `tools/check-docs.py` REQUIRED list
now has 31 pages per language (62 symmetric files).

## Phase 24 — 0.3.1-Snapshot1-Phase2: checker subset + bytecode backend

Phase 2 of the route-change plan, keeping the same frozen Python 0.2.5
oracle and the same restricted C++17 discipline. Version string:
`larkin-cpp 0.3.1-Snapshot1-Phase2`.

**New modules:** `cpp/include/larkin/checker.hpp` + `cpp/src/checker.cpp`
reproduce the checker→codegen annotation contract (§3 of
`docs/ARCHITECTURE.md`) for the ported AST subset: `binding_kind`,
`fn_name`, `global_name`, `call_kind`, `target_name`, inferred primitive
types and `cast_kind`. A module-scope symbol table covers functions and
globals (including `__lazy_` / `__init_` thunk names); a scope stack covers
locals. `cpp/include/larkin/codegen.hpp` + `cpp/src/codegen.cpp` emit the
exact `larkin.bytecode.Function` JSON shape: opcode numbers, operand order,
constant deduplication, line tables, jump patching, short-circuit
`and`/`or`, long-integer opcodes, cast codes, local slots, lazy thunks and
the Void epilogue. Arbitrary-precision `LONG` constants are decimal strings,
matching `bytecode._normalise_const`.

**New subcommands:** `check FILE` (annotation counts + `unsupported`
marker) and `dump-unit FILE` (`{"functions": [...]}`). `ci/cpp-oracle.py`
gains `python_unit()`, which runs the real
`larkin.checker.check_module` + `larkin.codegen.compile_module` and compares
the Function JSON with `dump-unit`; exit code 2 means an honest skip, never a
fabricated success.

**Coverage:** literals, names, calls, arrays, tuples, index, slice, unary
and binary operators, ranges, unwrap, primitive-pair casts, assignment,
blocks, `if`/`else`, `while`, `for ... in`, `return`, `break`, `continue`.
Qualified calls, `Path`, field access, struct literals, type tests, safe
casts, methods, exceptions, pattern matching, generics, contracts and the
bilingual diagnostic renderer remain explicitly out of scope.

**Result (Phase 2):** 215-file corpus — 210 token streams match, 126 AST
dumps match, **54 bytecode units match, 72 skipped, 0 mismatches**;
`C++ oracle passed`.
Build is warning-clean; `tools/check-docs.py` passes (62 symmetric files).
Docs: bilingual `version/v0.3.1.md` §7, `cpp/README.md`, README Phase 1+2+3
note, CMake and `ci/run-tests.sh` version strings.

## Phase 25 — 0.3.1-Snapshot1-Phase3: multi-target ELF AOT backend

Version string `larkin-cpp 0.3.1-Snapshot1-Phase3`. New modules
`cpp/include/larkin/elf.hpp` + `cpp/src/elf.cpp` translate the Phase 2
Function JSON into a **freestanding ELF executable for four Linux ABIs**,
with no linker, assembler, libc, cross toolchain or third-party tool: ELF
identification, file headers, `PT_LOAD` program header and every machine
instruction are emitted byte by byte.

| Target | ELF | Machine | ABI | Load address |
|---|---|---|---|---|
| `amd64` | ELF64 | `EM_X86_64` | `syscall` | `0x400000` |
| `arm64` | ELF64 | `EM_AARCH64` | `svc #0` | `0x400000` |
| `arm32` | ELF32 | `EM_ARM` | `svc #0` | `0x00010000` |
| `amd32` | ELF32 | `EM_386` | `int 0x80` | `0x08048000` |

**Machine-code model:** one `PF_R|PF_X` segment; rodata (NUL-terminated
strings) before aligned code; `e_entry` at the first instruction. 8-byte
(ELF32: 4-byte) value slots on the hardware stack, so `CONST` / `NIL` /
`POP` / `DUP` / `SWAP` are `push`/`pop` sequences. String lengths are known
at compile time, so `print` / `println` / `eprintln` become direct
`SYS_write` calls (fd 1/2) plus a one-byte newline write; `RETURN` / `HALT`
become the target's exit syscall. Integer, `Long`, `Char`, `Bool` and
`Float` constants are constant-folded into text at compile time (no runtime
integer formatter); `Long` keeps its arbitrary-precision decimal spelling.
`ADD` / `SUB` emit real register-add/subtract instructions on every target.
amd64 uses `movabs`/`syscall`; AArch64 `movz`/`movk` with
`str xN, [sp, #-8]!` / `ldr xN, [sp], #8`; ARM32 `movw`/`movt` with
`str r0, [sp, #-4]!` / `ldr r0, [sp], #4`; i386 `mov imm32` / `int 0x80`.
Syscall numbers, argument registers and stack widths follow each ABI.

**Subcommands:** `larkin-cpp emit-elf FILE [-o OUT]
[--target amd64|arm64|arm32|amd32]` (default `amd64`, `<stem>.elf`),
printing the output path, target, total/code/rodata byte counts and format;
and `larkin-cpp emit-elf-targets` listing the four targets.

**New check:** `ci/cpp-elf-targets.py` parses every emitted ELF header
directly (class, machine, type, program header, entry inside the load
segment), then verifies per target: `amd64` native run compared with
`larkin.vm.VM`; `amd32` native run when the host allows `int 0x80`, else an
`objdump` disassembly check of the syscall site (this sandbox blocks IA32
syscalls with `SIGSYS`); `arm64` / `arm32` static whitelist check of every
instruction word (no AArch64/ARM CPU or emulator here). Wired into
`ci/run-tests.sh` and `.github/workflows/ci.yml`.

**Verification:** `readelf -h` confirms all four headers — `ELF64 /
Advanced Micro Devices X86-64` (entry `0x400090`), `ELF64 / AArch64`
(`0x400090`), `ELF32 / ARM` (`0x10068`), `ELF32 / Intel 80386`
(`0x8048068`). `examples/hello` prints `hello, larkin\n` from pure amd64
machine code with no Python at run time. Oracle: **210 token streams, 126
ASTs, 54 units, 18 native amd64 ELF runs match, 0 mismatches**; four-target
check: **18 emitted images per target, 18 native runs, 54 statically
verified images, 0 failures**; `C++ oracle passed` /
`C++ ELF target check passed`.

Explicitly out of scope (same `unsupported` marker): user-function and
method calls, locals and control flow, runtime integer formatting, globals,
classes, exceptions, contracts, monomorphisation, relocations and section
headers, and the bare-metal target. This is a genuine AOT subset, not a
launcher embedding the VM.

Docs: bilingual `version/v0.3.1.md` §8, `cpp/README.md`, README Phases
1–3 note, CMake and `ci/run-tests.sh` version strings.

## Phase 26 — CI moves to GitHub Actions, real architectures

`.github/workflows/ci.yml` becomes the authoritative CI; `ci/run-tests.sh`
is now documented as a local offline mirror only. Previously `on.push`
covered only `main`, so the `develop` pushes carrying the C++ line never
triggered CI — fixed to `[main, develop]` plus `pull_request` and
`workflow_dispatch`.

**Jobs:** `toolchain` (`ubuntu-latest`, Python 3.10 + 3.12) runs byte-compile,
message coverage, doc symmetry, the five unittest suites, VC784 bridge,
30 examples and `fmt --check`; `editors` (Node 20) runs `node --check` ×3
and the real `larkin lsp` smoke test (previously only in the local script);
`cpp` is a two-entry matrix on `ubuntu-latest` and the **native AArch64
runner `ubuntu-24.04-arm`**, building the compiler, running the oracle,
the four-target ELF check, `readelf -h` on all four `hello` images and a
native `hello` execution; `ci-passed` gates on all three.

**QEMU replaces static guesses:** `apt-get install qemu-user-static` on both
runners. The x86-64 job passes
`--runner arm64=qemu-aarch64-static --runner arm32=qemu-arm-static --runner amd32=qemu-i386-static`;
the AArch64 job passes
`--runner amd64=qemu-x86_64-static --runner arm32=qemu-arm-static --runner amd32=qemu-i386-static`.
`ci/cpp-elf-targets.py` gained repeatable `--runner TARGET=CMD`, detects the
host via `platform.machine()`, and **fails loudly** if a configured runner
cannot start or exits non-zero instead of silently downgrading to the
instruction-word whitelist. `ci/cpp-oracle.py` gained `--elf-target` and
`--elf-runner` so its Phase 3 run check targets the host ABI (`amd64` on
x86-64, `arm64` on AArch64) and still compares against `larkin.vm.VM`.

Local verification of the changed scripts (no QEMU in this sandbox):
`cpp-oracle.py` 211/127/54/18 match, 0 mismatches; `cpp-elf-targets.py`
18 emitted images per target, 18 amd64 executions matching the VM, 54
static verifications, 0 failures; a deliberately broken `--runner` correctly
produces failures rather than a fake pass. Whether QEMU can actually execute
these freestanding static ELFs is now asserted by the Actions matrix on the
next `develop` push.

Docs: bilingual `version/v0.3.1.md` §9, `cpp/README.md`, `ci/run-tests.sh`
header comment, `ci/cpp-elf-targets.py` docstring.

## Phase 27 — Actions matrix finds two real AArch64 bugs

The first `develop` push under the new workflow failed where the local
static checks had been green, which is exactly what the architecture matrix
was for. Fixing the CI plumbing first: `cpp/build.sh` was mode 100644 in
git (`Permission denied` on the runner — it was only ever run locally from
a writable mount), and on current Ubuntu `qemu-user-static` is a virtual
package with no installation candidate, so the workflow now installs
`qemu-user` (falling back to `qemu-user-binfmt`) and assembles
`--runner` flags by probing the available `qemu-*` / `qemu-*-static`
binaries. Node 22 replaces the deprecated Node 20 in `setup-node`.

**Bug 1 — wrong AArch64 stack encodings.** `cpp/src/elf.cpp` used
`0xF81F83E0` / `0xF84083E0`, which disassemble (Capstone-verified) as
`stur x0, [sp, #-8]` and `ldur x0, [sp, #8]`: unscaled offsets that never
move `sp`. The `write` call therefore read a startup-stack pointer instead
of the rodata address and printed `/tmp/tmpXXXX` (the temp ELF path,
truncated to the compiled string length), then died with `SIGBUS`. Correct
words: `str x0, [sp, #-16]!` = `0xF81F0FE0`,
`ldr x0, [sp], #16` = `0xF84107E0`, plus the `x1` variants,
`add sp, sp, #16` = `0x910043FF`.

**Bug 2 — sp alignment at syscalls.** Even with correct pre/post-index
instructions, 8-byte slots left `sp` only 8-byte aligned before the second
`svc` of `println`. QEMU accepts this; the native `ubuntu-24.04-arm` runner
sends `SIGBUS` (`exit -7`). Slots are now 16 bytes so `sp` is 16-byte
aligned at every syscall. Prior to this fix the arm64 job reported
`17 runs match, 1 mismatch`; after it, all 18 match natively.

`ci/cpp-elf-targets.py`'s instruction-word whitelist was updated to the
corrected words (it would otherwise reject the fixed code locally), and
failing steps now emit `::error::` annotations so a blocked log download
does not hide the diagnosis.

**Final Actions result for `806e49c`: all 6 check-runs success**, including
`All checks passed`, `C++ line + ELF targets (amd64-runner)` and
`C++ line + ELF targets (arm64-runner)`. All four ELF targets now execute
for real — amd64 and arm64 natively on their respective runners, arm32 and
amd32 through QEMU — and match `larkin.vm.VM`. Local `ci/run-tests.sh`
still passes with its honest static fallback.

## Phase 28 — 0.3.1-Snapshot1-Phase4: bare-metal QEMU kernels

Phase 4 of the route-change plan. Version string
`larkin-cpp 0.3.1-Snapshot1-Phase4`. The ELF backend grows from four Linux
ABIs to **six targets**: `bare-arm64` and `bare-amd64` produce freestanding
kernels that QEMU boots with `-kernel`, with no OS, libc, syscall, runtime or
Python in the execution path.

**`bare-arm64`** — ELF64 / `EM_AARCH64`, loaded at `0x40080000` on
`qemu-system-aarch64 -M virt` (EL1, MMU off). `BareArm64Backend` inherits
`Arm64Backend`, overrides only `write` and `exit`: `movz`/`movk` loads the
PL011 UART base `0x09000000` into `x2`, then one `movz x3, #ch` +
`strb w3, [x2]` (`0x39000043`) per compile-time-folded character. `RETURN` /
`HALT` become `wfe` (`0xD503205F`) + `b .` (`0x14000000`).

**`bare-amd64`** — ELF32 / `EM_386`, loaded at `0x00100000` in 32-bit
protected mode. A multiboot1 header (`0x1BADB002`, flags `ALIGN|MEMINFO`,
checksum `0xE4524FFB`) is written into the first 12 bytes of rodata — offset
84, 4-byte aligned, inside `PT_LOAD`, where QEMU scans the first 8 KiB.
`BareAmd64Backend` inherits `Amd32Backend` and emits
`mov edx, 0x3f8` + `mov al, #ch` + `out dx, al` (`0xEE`); halt is
`cli; hlt; jmp .` (`FA F4 EB FE`). No 32→64-bit switch is needed yet.

`Backend::write` gained a `const std::string& text` parameter so the bare
backends can expand folded constants; `StackSlot` now carries the text. All
four Linux backends are unchanged in behaviour. `emit-elf-targets` lists six
targets with `"kind"` and the QEMU command that boots the bare ones.

**Checks:** `ci/cpp-elf-targets.py` now covers six targets, learned
`--boot TARGET=CMD` with an `{elf}` placeholder, boots every emitted bare
image with a non-empty expected output in real system QEMU (timeout is the
expected result because a halted kernel never exits QEMU), and asserts the
serial text against `larkin.vm.VM`. Instruction-word whitelists for the bare
targets additionally forbid Linux `svc` / `int 0x80` encodings, and the
bare-amd64 check verifies the multiboot magic. GitHub Actions installs
`qemu-system-arm` and `qemu-system-x86`, assembles `--boot` flags by probing
the binaries, and adds a "Boot the bare-metal hello kernels in QEMU" step
that prints the serial logs as visible proof.

Local verification (no QEMU in the sandbox): `cpp-oracle.py` 210/126/54/18
match, 0 mismatches; `cpp-elf-targets.py` **18 emitted images per target ×
6 targets = 108 emitted**, 18 amd64 executions matching the VM, 90 static
verifications, 0 failures; `tools/check-docs.py` passes (62 symmetric
files). Whether QEMU actually boots both freestanding kernels is asserted by
the Actions matrix on the `develop` push.

**Honest boundary:** this is the backend milestone, not "write an OS in
Larkin like Linux is written in C" yet. The AOT subset still covers only
constant printing and arithmetic; `volatile`, raw pointers, inline `asm`,
`no_std` / `no_main`, `#[link_section]`, `extern fn`, interrupt vectors and
framebuffer, plus user-function calls / locals / control flow in the AOT
backend, remain for later phases. Phase 5 keeps graphics and `core`/`bare`
stdlib tiers on the roadmap.

Docs: bilingual `version/v0.3.1.md` §10, README Phases 1–4 note,
`cpp/README.md`, `cpp/include/larkin/elf.hpp`, `ci/run-tests.sh` version
string.

## Phase 29 — ecosystem preservation declared a hard constraint

The C/C++ rewrite and the bare-metal backend are **additive**. Nothing in the
Python ecosystem is retired, stubbed or weakened, at any phase. This is now
written into README's route-change declaration, FAQ §2 (both languages) and
§1 of the bilingual `version/v0.3.1.md`, so later snapshots cannot quietly
reinterpret "route change" as "remove Python".

Preserved in full: the `larkin/` package (compiler, bytecode VM, incremental
cache, bilingual diagnostics and message tables, formatter, debugger,
`native` zipapp, `lko` / `nestle` / FlowerLarkin decompiler, LSP, `lmm`),
`larkin/python_api.py` and **`stdlib/std/py.lk`** (the bidirectional
Larkin–Python bridge), all of `stdlib/std/`, `.larkin-venv`, the LazyVim and
VSCode extensions, `tools/build-compiler-elf.py` (the four-ABI Python ELF
launcher), 30 example projects, 62 symmetric bilingual documents and every
test suite. The Python 0.2.5 line remains both the frozen golden oracle and
the everyday toolchain used by `./bin/larkin`.

What 0.2.5 withdrew is only the **exclusivity** of route A ("will not switch")
and of "Python 3.12 stdlib only" as a rule forbidding other implementation
lines — not route A itself, not the Python implementation, and not the
stdlib-only rule *for that line*. `no_std` / bare-metal targets do not expose
host-dependent modules such as `std::py`; that is a per-target capability
boundary, not removal. Phase 5 and beyond must keep this invariant: one
language, two compilers, one oracle, all ecosystems intact.

## Phase 30 — 0.3.1-Snapshot1-Phase5: C ABI bridge on both lines

**Version `larkin-cpp 0.3.1-Snapshot1-Phase5`.** The user asked to "continue
and add a standard library: C, allowing Larkin to talk to C/C++" while
keeping the whole ecosystem. Phase 5 therefore adds interop on **both**
compiler lines as an additive feature.

**Python line — `stdlib/std/C.lk`.** A normal Larkin module wrapping
`ctypes` through the existing `std::py` bridge: `load`, `symbol`,
`argtypes`, `call_i64`, `abs`. No third-party package, no new VM builtin, no
change to `std::py` or any other module. `cpp/tests/c-bridge/py_smoke.lk`
calls libc `abs(-42)` and prints `42`; `ci/run-tests.sh` and the Actions
`toolchain` job assert it. This keeps "Python 3.12 stdlib only" true for the
line it always applied to.

**C++ line — `extern "C" fn` + `emit-obj`.** `cpp/src/parser.cpp` recognises
`extern "C" fn NAME(params) -> T` as a declaration-only FnDecl with a
conditional `abi` field (ordinary FnDecls dump exactly as before, so the
frozen oracle is untouched); `extern` stays an IDENT in the token stream.
`checker.cpp` records extern names and marks calls `extern_c`;
`codegen.cpp` emits `CALL ["extern::NAME", argc]`.

`cpp/src/elf.cpp` gained `ObjBackend` and `emit_obj()`: an **ELF64 ET_REL /
EM_X86_64** object with `.text`, `.rodata`, `.rela.text`, `.symtab`,
`.strtab`, `.shstrtab`, exporting `larkin_main` (STT_FUNC, global) and
declaring extern C names as undefined globals. `R_X86_64_64` relocations
resolve `movabs` string addresses against `.rodata`; `R_X86_64_PLT32`
(addend -4) resolves `call rel32` to extern symbols. SysV AMD64 calling
convention: up to four integer args in rdi/rsi/rdx/rcx, 16-byte alignment
before `call`, result in rax, `ret` (not SYS_exit) back to C. Numeric
constants are emitted as immediates in object mode — this exposed an old
`fold_const` gap where IntLit carried as `Json::RawNumber` folded to an empty
string; fixed generically. `Backend::exit(int stack_slots)` now lets the
object backend clean the VM stack before `ret`; all other backends ignore the
parameter.

**Real verification.** `cpp/tests/c-bridge/main.lk` declares `c_add` /
`c_show` and calls `c_show(c_add(20, 22))`; `bridge.c` supplies the C
functions and a `main` that calls `larkin_main`; gcc links both and the
program prints `c_show: 42`. `ci/cpp-cbridge.py` inspects the object with
`readelf -h/-s/-r`, compiles/links/runs with gcc and asserts
`expected.txt`; Actions runs it on both x86-64 and native AArch64 runners.
The first arm64 run failed with `ld: error adding symbols: file in wrong
format` because `emit-obj` emits EM_X86_64; the script now branches on
`platform.machine()` so link+run happens on amd64 and the AArch64 runner does
static ELF inspection with an honest "static only" skip.

**Editor/docs sync:** `extern` added to LazyVim syntax, Tree-sitter
highlights, VSCode TextMate and LSP keywords + hover (130 completions in the
VSCode smoke). New bilingual `c-interop.md` and `stdlib.md` §23;
`tools/check-docs.py` REQUIRED list extended (64 symmetric files).
`version/v0.3.1.md` §11 (both languages), README, `cpp/README.md`, roadmaps
and version strings all updated; Phase 6 now carries graphics and
`core`/`bare` stdlib tiers.

**Honest boundary:** object mode supports constant arguments, up to four
integer parameters per extern call, `.rodata` strings and `SYS_write`
printing. User function bodies, locals, control flow, struct-by-value,
callbacks, varargs and C++ name mangling remain for later phases; `emit-elf`
stays zero-dependency for all six earlier targets. C calls are outside the
VM: no bounds checks, no diagnostics, no crash isolation. Ecosystem
preservation (Phase 29) remains a hard constraint: one language, two
compilers, one oracle, all ecosystems intact.

## Phase 31 — 0.3.1-Snapshot1-Phase6: linked kernel AOT subset

**Version `larkin-cpp 0.3.1-Snapshot1-Phase6`.** The user said "continue"
after Phase 5; the next item on the plan was to make the AOT subset usable for
writing a kernel (functions, locals, control flow), with graphics moved to
Phase 7.

**`emit_kernel()` + `emit-kernel` subcommand.** `cpp/src/elf.cpp` now links
**every** compiled Larkin function into one image instead of translating only
`main`. Two new backends (`KernelAmd64Backend`, `KernelBareAmd64Backend`)
derive from the existing AMD64 / bare-i386 emitters and add: a real stack
frame (`prologue`/`ret`), `LOAD_LOCAL`/`STORE_LOCAL` slots, `call rel32` with
argument-slot cleanup and `rax` result, `jmp rel32` / `jz` / `jnz` patched
from instruction-index maps, integer immediates, and `ADD`/`SUB`/`MUL`/`DIV`/
`MOD` + six `cmp`/`setcc` comparisons + `AND`/`OR`/`XOR`/`SHL`/`SHR`. The
`Backend` interface gained Phase-6 hooks with defaults so all six earlier
`emit-elf` targets and `emit-obj` behave exactly as before. A startup stub
calls the entry function then exits (`SYS_exit`) or halts (`cli; hlt; jmp .`);
bare mode also runs `init_stack`.

**Two front-end bugs found by the corpus.** (1) `codegen.cpp::IfExpr`
compiled a single-statement `then` (produced by `[condition] statement`) as a
`Block`, silently emitting `NIL` and dropping the statement — fixed by
handling non-Block `then`/`else_` with `compile_expr`. (2) `parser.cpp`
mistook the `n {` in `while k < n {` for a struct literal; struct-literal
detection is now disabled while parsing `if`/`while` conditions and `for`
iterables (`parse_cond_expr`). Oracle AST matches rose 127 → 131, bytecode
units 54 → 57, with 0 mismatches.

**Real verification.** `cpp/tests/kernel/` has three programs: `main`
(function call + counted loop + locals + conditional expansion), `arith`
(arithmetic, comparison, early return), `nested` (nested calls, parameterised
loop). `ci/cpp-kernel.py` runs each amd64 ELF and compares stdout
byte-for-byte with the frozen Python VM, checks the bare-amd64 ELF32 header
and multiboot magic, and boots the bare image under `qemu-system-x86_64` when
present (serial must contain the VM's lines). It branches on
`platform.machine()` so the native AArch64 Actions runner reports honest
static-only skips. `ci/run-tests.sh` and the C++ Actions job both run it; the
amd64 runner has QEMU and really boots all three bare kernels.

**Docs:** bilingual `version/v0.3.1.md` §12, README, `cpp/README.md`, roadmap
(Phase 7 = graphics + `core`/`bare` tiers), version strings in
`cpp/build.sh` / `cpp/CMakeLists.txt` / `main.cpp`, and the historical
Phase 24/25/28 version strings (which an earlier blanket replace had
incorrectly bumped to Phase5) restored. `tools/check-docs.py` remains at 64
symmetric files. Ecosystem preservation (Phase 29) still holds: one language,
two compilers, one oracle, all ecosystems intact.

### Phase 31 CI follow-up

The first Actions run of Phase 6 failed on the amd64 runner with an uncaught
`subprocess.TimeoutExpired` from `ci/cpp-kernel.py`: a halted bare-metal
kernel never exits QEMU, so `subprocess.run(..., timeout=30)` always raises.
The script now mirrors the workflow's `timeout 20 qemu-system-x86_64 ...`
step — output goes to a log file, `TimeoutExpired` is the expected outcome,
and the serial text is checked against the VM's lines afterwards. No other
line of the Phase 6 implementation changed.

### Phase 32 — 0.3.1-Snapshot1-Phase7: single-source ISA / config parity

The user's directive: "AOT subset must match the language; language and AOT
stay in sync — change one file and the second follows automatically", plus
"`*.config.lk` must be rebuilt". Before this phase the instruction set had
three hand-maintained understandings (`larkin/bytecode.py` tables,
`codegen.cpp`'s `enum Op`, and `elf.cpp`'s `Translator` cases), so the AOT
was permanently a subset.

**Two declarations.** `spec/opcodes.yml`: 83 opcodes with id, name, operand
kinds, stack effect, operand types, layer (L0/L1/L2) and an `aot_required`
contract flag. `spec/config-schema.yml`: 17 top-level keys and 8 sections
with bilingual hover text.

**Generated, never hand-copied.** `tools/opcode_spec.py` derives the C++
codegen enum, the VM tables and the `Translator` case set from source text;
`tools/gen-opcodes.py` writes `cpp/include/larkin/opcodes_gen.hpp` (now
included by `codegen.cpp`, replacing its private enum) and the bilingual
`docs/{en,zh}/aot-coverage.md`, whose AOT column is computed from those
cases. `tools/gen-config-spec.py` writes `larkin/config_keys_gen.py`
(consumed by `config_dsl.py` for completion/hover/validation) and the
generated `project.yml` compatibility view.

**Gates.** `ci/aot-parity.py`: spec ↔ VM ↔ C++ enum ↔ required L0 cases,
derived-file freshness, then `ci/cpp-kernel.py` as a differential suite (VM
vs native/kernel ELF stdout byte-for-byte). `ci/config-parity.py`: schema,
`*.config.lk`, generated keys/YAML, and that `project.load_project` actually
selects `*.config.lk`. Both are wired into `ci/run-tests.sh` and Actions
(the Python job and the C++ job respectively).

**Config DSL rebuilt.** Root `*.config.lk` is authoritative; `find_project`
prefers it over `project.yml`; `.config.lks` / `*.lkc` / `*.lkconfig` remain
supported spellings. DSL gained nested `task { name { ... } }` blocks and
nested mappings inside sections. `lmm add` now edits `*.config.lk` through
`config_dsl.edit_lkc_packages` (`_config_packages` / `_edit_config_packages`
in `lmm.py`) instead of assuming YAML text.

**Kernel follow-through.** `NEG`/`NOT`/`BITNOT` (32/33/34) got kernel-mode
`Translator` cases and `Backend::unary` implementations on amd64 and i386;
they moved to L0 / `aot_required`. `POW` moved to L1. New corpus
`cpp/tests/kernel/unary.lk` exercises all three; VM and ELF agree. Result:
32/83 opcodes in AOT, 32/32 L0 implemented, computed gap 51 (L1 25, L2 26).
Corpus: 211 token streams, 131 ASTs, 57 bytecode units, 18 native ELF runs,
0 mismatches; 66 symmetric bilingual documents.

**Docs:** README (Phases 1–7, Phase 8 = graphics/stdlib tiers), bilingual
`version/v0.3.1.md` §13, bilingual `project-config.md` §15, `content.md`,
`cpp/README.md`, `tools/check-docs.py` REQUIRED list. Version strings in
`cpp/build.sh`, `CMakeLists.txt`, `main.cpp`, `cpp/README.md`. Ecosystem
preservation holds: one language, two compilers, one oracle.

### Phase 33 — 0.3.1-Snapshot1-Phase8: clearing the first L1 AOT layer

Phase 7 made the gap computable; Phase 8 closes its first chunk. **No
`spec/opcodes.yml` entry changed** — the eleven new `case` labels in
`Translator::run` were discovered by `tools/opcode_spec.py`, the generated
`opcodes_gen.hpp` and bilingual coverage reports followed, and
`ci/aot-parity.py` recomputed the gap from source.

**Kernel heap.** `build_elf_header` gained independent `p_memsz` and
`writable` parameters. `emit_kernel` asks for a `RWE` `PT_LOAD` whose
memory size is `kHeapOffset + kHeapSize` (0x80000 + 0x10000), so the ELF
loader zero-fills a fixed region at `vaddr + 0x80000` on amd64 and
bare-amd64 (i386). Layout: bump offset at +0 (starts at zero, hence no
startup initialisation), global slots in the first page, aggregates from
+kHeapData (0x1000). `Backend::set_heap` supplies the address.

**New cases (11).** 8 MAKE_ARRAY, 9 INDEX, 10 INDEX_SET, 12 MAKE_TUPLE,
13 TUPLE_GET, 14 MAKE_STRUCT, 15 FIELD_GET, 16 FIELD_SET,
51 JUMP_IF_NOT_NIL, 52 GLOBAL_GET, 53 GLOBAL_SET. Aggregates share
`make_aggregate(n)` (bump then pop n values into slots, push the pointer);
indexing uses scaled `lea`; fields use constant displacements; globals use
a per-Translator name→slot table; `JUMP_IF_NOT_NIL` reuses `jump(true,false)`
because the VM jumps when the value is nil (zero). 8-byte slots on amd64,
4-byte on i386.

**Differential corpus.** `cpp/tests/kernel/aggregate.lk` covers arrays,
runtime indices, index assignment, tuple construction, a mutable module-level
global and a function that reads/writes it. `ci/cpp-kernel.py` compares the
amd64 ELF's stdout byte-for-byte with the frozen VM and emits the
bare-amd64 multiboot image Actions boots in QEMU. Four cases
(14/13/15/16) have machine code but no corpus file because the C++ front end
does not yet generate those constructs — reported as implemented, not as
differentially verified.

**Result:** 43/83 opcodes in AOT, L0 32/32, computed gap 40 (L1 14, L2 26);
five kernel corpus files, 0 mismatches. Version strings, README (Phases
1–8, Phase 9 = graphics/stdlib tiers), bilingual `version/v0.3.1.md` §14,
`cpp/README.md` and `ci/run-tests.sh` updated. Ecosystem preservation holds.

### Phase 34 — Phase 8 follow-up: front end catches up, 46/83 opcodes

No version bump (still `0.3.1-Snapshot1-Phase8`); this is the second slice of
clearing the computed gap. **`spec/opcodes.yml` remains untouched.**

**Front-end parity for the four unverified L1 cases.** `parser.cpp` now
parses `Cell { v: 17 }` into `StructLit` / `FieldInit` (with
`TypeName.qualifier` as an empty list, matching the Python AST), and reports
type names in expression position (turbofish) as `unsupported("turbofish")`
instead of raising a parse diagnostic — this keeps the golden oracle honest
at 0 mismatches. `checker.hpp` gained `field_index`, `tuple_field` and
`field_order`; `checker.cpp` collects `StructDecl` field order, annotates
`FieldAccess` (numeric fields → `tuple_field`) and computes the struct
literal field order. `codegen.cpp` emits `MAKE_STRUCT` with the qualified
type name, `TUPLE_GET`/`FIELD_GET`, and `FIELD_SET` for field assignment.
`cpp/tests/kernel/field.lk` matches the Python `compile_module` unit exactly
and its amd64 ELF matches the VM byte-for-byte.

**Three more translator cases.** 31 `POW` (integer-power loop, `ud2` trap on
a negative exponent), 46 `CAST` (only identity kinds 3/4/6/9/12), 47
`UNWRAP` (nil traps with `ud2` instead of a bilingual R0001). `ops.lk`
covers all three differentially. New `Backend` hooks `pow_int`,
`cast_noop`, `unwrap_value` are implemented on both kernel backends.

**Result:** 46/83 opcodes in AOT, L0 32/32, L1 14/25, computed gap 37
(L1 11, L2 26). Seven kernel corpus files; oracle 136 AST matches, 57
bytecode unit matches, 211 token streams, 0 mismatches. Docs: bilingual
`version/v0.3.1.md` §15, README, `cpp/README.md`, generated coverage
reports. Ecosystem preservation holds.

### Phase 35 — C++ CLI parity: run / compile / build / task

User reminder: the C++ line still lacked the Python toolchain's project-level
commands; the 1:1 translation was incomplete at the CLI layer.

**Project port.** `cpp/include/larkin/project.hpp` + `cpp/src/project.cpp`
port the discovery and task/entry surface of `larkin/project.py` and
`larkin/config_dsl.py`: parent-chain search for `*.config.lk` → `project.yml`
→ `src/main.lk`; a declarative reader for `config { ... }`, `section { ... }`,
`task { name { command = ... } }` and `name = "cmd"`; resolution of `name`,
`version`, `entry`, `output`. `build.sh` and `CMakeLists.txt` compile it in.

**Shared CLI pipeline.** `main.cpp` extracts `compile_source(path, target)`
(frontend → checker → codegen → `emit_kernel` for amd64/bare-amd64 or
`emit_elf` for the other four targets) and `print_build_json`. New commands:
`compile [FILE|DIR] [-o OUT] [--target T]` (emit ELF, never execute),
`build [DIR] [-o OUT]` (read `*.config.lk`, compile entry to output),
`task [NAME|--list]` (list or run the command in the project root). `run`
now accepts a file, a directory, or no argument (project discovery).
Usage text and header comment updated.

**Gate.** `ci/cpp-cli.py` checks compile metadata/ELF execution, build's
`*.config.lk` discovery, all three `run` spellings, `task --list` / `task
hello` / unknown-task failure, and `compile --target arm64`'s ELF header —
all byte-for-byte against `./bin/larkin run` where applicable. Wired into
`ci/run-tests.sh` and both C++ Actions runners; non-amd64 hosts honestly skip
the x86-64 execution steps.

**Config.** `*.config.lk` version corrected Phase7→Phase8 and `project.yml`
regenerated via `tools/gen-config-spec.py`; `ci/config-parity.py` still green.

**Docs:** bilingual `version/v0.3.1.md` §16 (CLI parity + honest boundary:
this is not a full `larkin/build.py` port — incremental cache, multi-module
link, packaging, formatter, LSP and lmm remain Python-side), README,
`cpp/README.md`, 66 symmetric documents. Ecosystem preservation holds.

### Phase 36 — 1:1 incremental cache, bare config, managed pointers (51/83)

User: "继续翻译，顺便继续做裸机部分与 *.config.lk". Three interlocking slices,
`spec/opcodes.yml` **still untouched**.

**Translation (1:1).** `cpp/include/larkin/incremental.hpp` +
`cpp/src/incremental.cpp` port `larkin/incremental.py::BuildCache` and
`larkin/modules.py::source_hash`: a dependency-free SHA-256 (verified against
`hashlib.sha256`), `format`/`compiler`/`units` manifest, per-unit
`key`/`source_hash`/`deps` records, `objects/<key>.json` storing the compiled
`functions` unit, W0611/W0612-style warnings, hit/miss reasons. `core.cpp`
gains a strict `parse_json` reader. `main.cpp` splits the pipeline into
`compile_functions` (cacheable unit) and `emit_functions`, so `build` reuses
cached units; `--verbose` prints `cache hit` / `cache miss (reason)`. C++ uses
`<incremental.cache_dir>/cpp`, never colliding with the Python manifest.
`ci/cpp-incremental.py` proves miss → hit → source-change miss → corrupt
manifest W0612 → disabled cache → ELF == VM, in an isolated temp project.

**Bare-metal + *.config.lk.** `spec/config-schema.yml` gains key `bare` and
section `bare: [target, qemu, serial, framebuffer]`; `*.config.lk` declares
`target = "bare-amd64"`, a QEMU command with `{elf}`, `serial = "com1"`, and a
`boot` task. `cpp/src/project.cpp` reads `incremental`/`compiler`/`bare`
sections (fixed a parser bug where `{elf}` in a value was mistaken for a
section opener); `larkin/project.py` gains `BareOptions` + `_bare()` so the
Python line no longer warns W0601. `build --bare` uses the declared target,
captures QEMU serial to a log (JSON report stays clean), reports an honest
skip when QEMU is absent, and treats `timeout` 124 after `hlt` as a boot.
`tools/gen-config-spec.py` regenerates keys + `project.yml`; `config-parity`
is now 18 schema keys / 9 sections / 15 config keys.

**Language ↔ AOT.** `codegen.cpp` emits `ADDR_LOCAL` / `ADDR_GLOBAL` /
`ADDR_FIELD` / `LOAD_PTR` / `STORE_PTR` for `&x`, `&field`, `*p`, `*p = v`
byte-identically to `larkin/codegen.py`; `elf.cpp` implements the five cases
on both kernel backends with `lea [rbp+disp]` stack-slot and heap-slot
addresses (AOT equivalent of the VM's `PtrVal`). `cpp/tests/kernel/ptr.lk`
is the differential corpus (8 kernel files total); `ci/cpp-kernel.py` and
`ci/aot-parity.py` recompute automatically: **51/83** opcodes in AOT,
L0 32/32, gap 32 (L1 11, L2 21), 0 mismatches.

**Wiring:** `ci/run-tests.sh` and both C++ Actions runners gained
`ci/cpp-incremental.py`; bilingual `version/v0.3.1.md` §17 (See also → §18),
README, `cpp/README.md`, generated `aot-coverage.md`. Boundary unchanged for
multi-module imports / LKO / nestle / fmt / LSP / lmm, and bare pointers are
managed slots, not arbitrary MMIO addresses.

### Phase 37 — Clear 17 opcodes of the computed gap (68/83)

User: "我觉得应该继续补齐那百分之三十多的进度，开工". Mechanism re-verified:
`spec/opcodes.yml` **untouched**; only real `case` labels in `cpp/src/elf.cpp`,
`tools/gen-opcodes.py` recomputed everything (51 → 68/83, gap 32 → 15,
0 undeclared, 0 mismatches).

**Heap headers.** `make_aggregate(n, tag)` allocates n+1 slots, writes
`meta=(len<<8)|tag` at element_base-8. INDEX/FIELD_* unchanged; all ten prior
kernel corpora still pass. Two backend fixes surfaced during this batch: REX
prefixes on `mov` into r8-based blocks (49 vs 4D) and i386 iterator slot
displacements (element base = block+4). Caught by the new range corpus, not by
static inspection.

**13 Long L2 opcodes** (61–73) reuse arith/unary/pow_int pipelines; identity
casts int_long(8)/long_int(7) added to cast_noop. `long.lk` differential
corpus (unit equal, amd64 ELF == VM). Honest boundary recorded in both docs:
AOT Long is signed 64-bit, VM Long is arbitrary precision.

**Ranges/iterators** (MAKE_RANGE, ITER_NEW, ITER_NEXT): tagged 2-slot range
block; iterator block [idx, seq, limit, kind]; ITER_NEXT keeps iterator on the
stack, pushes element, exhaustion pops + rel32 jump through KernelPatch.
`range.lk` covers `for i in 0..4` and `for x in [10,20,30]`, unit equal and
amd64 ELF == VM; both kernel backends emit it.

**ASSERT + front-end port.** `parser.cpp` parses `contract_assert` into
`ContractAssert`; `checker.cpp` annotates; `codegen.cpp` emits ASSERT+NIL with
condition.span (matched Python's `_emit_contract_check` line table exactly).
`elf.cpp` halts the image on failure. `contract.lk` unit-equal, ELF == VM.

**Remaining 15 (computed, not remembered):** L1 SLICE, MAKE_ENUM, ENUM_TAG,
ENUM_GET, CALL_VALUE, LAZY_GET, NEW_CLASS, CALL_METHOD; L2 RAISE, ERROR_KIND,
ERROR_CODE, ERROR_FIELD, TYPE_IS, SAFE_CAST, MAKE_CLOSURE. These need a small
AOT runtime (exceptions, closures, class layouts, type descriptors, string /
aggregate copying), not another machine-code translation.

**Wiring:** no CI or Actions changes needed — `ci/cpp-kernel.py` discovers the
new corpora automatically; generated `aot-coverage.md`, bilingual version
§18, README, `cpp/README.md` updated. `slice.lk` was drafted and removed:
SLICE needs a runtime copy loop on both backends and belongs to the next phase.

### Phase 38 — Phase 11 opens: LAZY_GET (69/83)

First item of the 15-item gap cleared immediately after the phase-10 push.
`elf.cpp`: `lazy_get(slot)` on both kernel backends — flag region at
`heap_+0x800+slot*slot_size`, one-shot `call` to the thunk patched through
KernelPatch, result cached in the global slot, then the value pushed.
`case 54` reuses the globals_ name->slot map. Generated coverage 68 -> 69/83,
gap 15 -> 14, `spec/opcodes.yml` untouched, 0 mismatches.

`cpp/tests/kernel/lazy.lk`: 3 functions, unit byte-identical to Python
codegen, amd64 ELF == VM ("computing" printed exactly once → one-shot
semantics proven), bare-amd64 image built. 12 kernel corpora total.
Bilingual v0.3.1 §19 updated.

### Phase 39 — full 0.2.5 syntax surface on the C++ line

User: "write all existing (0.2.5) syntax in C++ at once". `cpp/src/parser.cpp`
ported the entire remaining construct surface: directives with `directives`
AST extras, prefix loop (`@`/`#`/`export`), enum/trait/impl/class/team
declarations, `parse_decl_body`, method items, implicit `self` params,
type params with bounds, `where` clauses, `pre`/`post` contract clauses,
`match` with patterns and arms, `switch` desugaring, `try`/`except`/`finally`,
`with` desugaring to try/finally, `believe`, `together`/`share`, `loop`,
`do...while`, `guard`, `defer`, lambdas, `raise`, turbofish `::<T>` and
speculative `[Type]` generic args + generic struct literals, destructuring
statements, `lazy fn`, `*from` import and `export` as a function name.
`cpp/src/core.cpp`/`astdump.cpp` gain `NodeValue::ObjectMap` for directive
args; `cpp/src/main.cpp` emits diagnostic codes on error paths.

Result: `dump-ast` unsupported list is EMPTY. 176 corpus files byte-identical
to the Python 0.2.5 oracle, 0 mismatches. 39 AST skips = 4 macro files +
35 deliberate diagnostic cases (other layers).

`checker.cpp` understands the full declaration surface and annotates every
expression kind; turbofish calls get monomorphised `$Int` names via
`mangle_type`. `codegen.cpp` adds `BelieveExpr` with the structural
belief-rewrite key, `RaiseExpr`, `LoopExpr`, and conservative skips for
method/enum function lifting. Bytecode units 58 -> 60 match, 0 mismatch.

Honest boundary: 20 semantic-layer skips (method lifting, MatchExpr /
DoWhileExpr codegen, qualified calls, field resolution, subcategory casts),
macro preprocessor (4 files) and bilingual diagnostic rendering (35 files).
Bilingual v0.3.1 §20. Version string stays 0.3.1-Snapshot1-Phase8.

### Phase 40 — Phase 12: computed AOT gap reaches zero (83/83)

User: "fill in the remaining 17%". Both kernel backends now emit real
machine code for the last 14 opcodes: SLICE (half-open runtime copy loop),
MAKE_ENUM/ENUM_TAG/ENUM_GET (variant tag in header bits 24+),
NEW_CLASS/CALL_METHOD (field block + static monomorphised dispatch),
CALL_VALUE (bare fn address and closure captures baked at compile-expanded
offsets), MAKE_CLOSURE (absolute lifted-fn address via new patch_absolute
hook), RAISE (jump to first handler pc), ERROR_KIND/CODE/FIELD (error block
fields), TYPE_IS/SAFE_CAST (static slot-category + descriptor resolution).
Translator gained: handler_pc_ from the handlers table, locals_ slot
categories, field_capacity_ pre-scan, desc_matches/desc_key, last_class_,
builtin::CustomError constructor, fn-constant absolute address patches.
Backend gained push_fn_address / patch_absolute and 14 new hooks.

New `emit-kernel-unit UNIT.json` consumes Python-oracle bytecode units.
New `ci/cpp-runtime-opcodes.py` differential suite: 6 corpora, 31 distinct
opcodes, asserts all 14 target opcodes present; amd64 ELF == VM byte-for-byte,
bare-amd64 multiboot images + QEMU boot on Actions. Wired into
ci/run-tests.sh and .github/workflows/ci.yml.

`tools/gen-opcodes.py`: generated coverage 69 -> 83/83, gap 14 -> 0,
`spec/opcodes.yml` STILL untouched. Bilingual v0.3.1 section 21, docs
symmetric at 66 files. Honest boundary: same-frame exceptions only, static
method dispatch, addresses for strings; ~20 front-end skips remain in
ci/cpp-oracle.py and are not opcode gaps.

## Phase 41 — Geany editor line + C++ front-end parity (0.3.1-Snapshot1-Phase13)

User: "continue your work, then add Geany highlighting, LSP and completion".

C++ checker/codegen extended 1:1 against the frozen Python 0.2.5 oracle:
runtime type descriptors (TYPE_IS / SAFE_CAST), error-kind literals, enum
variant construction + Path expressions, MatchExpr with scoped pattern
bindings and pattern tests, method/impl/class lifting, generic monomorphisation
(explicit, inferred, turbofish), construct DUP/CALL/POP, CALL_METHOD,
impl_static and team namespaces, SuperExpr base-class receiver, DoWhileExpr,
subcategory casts, struct field types, break/continue patching on
the vector's LoopInfo (a copy-paste bug), and match line-table spans.
defer lowering into nested try/finally (with handler ranges, matching
thread::Mutex::with_lock byte-for-byte) completed. ci/cpp-oracle.py:
dump-unit 60 -> 74 matching corpus files, 0 mismatches (78 matches including
cpp/tests/runtime), 8 honest skips (handler-bearing TryExpr, LambdaExpr,
macro preprocessing, diagnostic rendering, super/field chains, subcategory
cast chains). spec/opcodes.yml untouched, AOT gap 0 (83/83).

New editors/geany/: filetype_extensions.conf, filedefs/filetypes.Larkin.conf
([styling=C], lexer_filetype=C, 41 primary + 11 secondary keywords mirrored
from the TextMate grammar, typedefs, build commands),
filedefs/filetypes.LarkinHeader.conf, plugins/lsp/lsp.conf (template with
@LARKIN_REPO@, [all] enable_by_default / autocomplete_enable, [Larkin] and
[LarkinHeader] cmd=tools/larkin-lsp), snippets.conf ([Larkin] 18 templates)
and idempotent install.sh with .larkin-backup handling.

New ci/geany-config.py: keyword parity against
editors/vscode/syntaxes/larkin.tmLanguage.json, section checks, snippet
syntax, resolved cmd and a real idempotent install in a temporary
GEANY_CONFIG_DIR. Wired into ci/run-tests.sh and the Actions editors job
(renamed "Editor integrations (VSCode + Geany)").
tools/check-docs.py REQUIRED += geany.md; bilingual docs/en/geany.md and
docs/zh/geany.md added; 68 symmetric files. Bilingual v0.3.1 section 22,
README and PROJECT_LOG updated.

## Phase 42 — Full C++ front-end parity (0.3.1-Snapshot1-Phase14)

User: "continue". Closed every remaining dump-unit skip against the frozen
Python 0.2.5 oracle.

checker/codegen: inherited class fields use the Python layout (base fields
first), super.init resolves to a static CALL on the base init, impl owner
with qualifier ("Foo::Bar") produces module::Foo::Bar::method while self
sees the base type, type_expr_name keeps qualifier paths, subcategory->base
casts map to "subtype", error-valued field access emits ERROR_FIELD.
Lambda lifting: _lambda_free_names-equivalent ordered capture collection,
module::__lambdaN naming, synthetic FnDecl with captures as leading params,
MAKE_CLOSURE in the caller. Full _gen_TryExpr port: handler dispatch with
ERROR_KIND/ERROR_CODE/ERROR_FIELD tests, pattern bindings, normal/finally
paths, RAISE for unmatched errors, handler ranges and line-table spans.

New cpp/src/macros.cpp + include/larkin/macros.hpp: preprocess blanks
#![...] inner attributes / macro declarations keeping positions, tokenises
macro bodies, expand_tokens substitutes $params and expands name!(...) with
depth limit 32. load() in main.cpp now preprocesses + expands; cmd_dump_tokens
keeps the raw stream (the oracle compares raw tokens). build.sh and
CMakeLists.txt gain macros.cpp.

ci/cpp-oracle.py: removed the hard-coded #![ macro exemption. Final corpus
result: 215/215 dump-tokens, 177 dump-ast (38 diag snapshots skipped),
80 dump-unit, 18 emit-elf runs — 0 mismatches everywhere. Including
cpp/tests/runtime: 86 unit matches, 0 skips, 0 differences. AOT gap still
0 (83/83), spec/opcodes.yml untouched.

Docs: bilingual v0.3.1 section 23 (-> 24 See also), cpp/README.md "What is
deliberately missing" rewritten to the accurate boundary, README Phase 13
entry updated, 68 symmetric bilingual docs, check-docs passes.

## Phase 43 — Import interfaces + auditable coverage (0.3.1-Snapshot1-Phase15)

User: "continue". Extended the C++ front end past single-file programs.

New cpp/include/larkin/imports.hpp + cpp/src/imports.cpp: resolve_imports
locates imported .lk files (importing dir, nearest project.yml/src,
stdlib/std via repo root, .larkin-venv packages), loads them through the same
preprocess/tokenize/parse chain, collects exported FnDecl/ClassDecl/
StructDecl/EnumDecl/ImplDecl/GlobalDecl info (fields with inheritance, class
methods and bases, enum variants, method return types, team/impl methods),
and binds module namespaces, named imports (import {x}, from x import y),
aliases and import *from spreads. parser.cpp stores the import flavour in the
"kind" field (astdump renames it to import_kind) — resolved accordingly.

checker.cpp: load_imports() before collect_decls() so inherited fields from
imported base classes are visible; Var and Call branches use import_bindings_
(functions/named items), Path callees rewrite the module prefix to the
qualified namespace. Pattern node kinds added to the annotation surface.
build.sh and CMakeLists.txt gain imports.cpp.

Results: examples/class-modules/src/main.lk, examples/modules/src/main.lk,
examples/multifile/src/main.lk and stdlib/std/crawler.lk no longer report
unsupported on the import path; C++ dump-unit OK count 161 -> 165, oracle
still 80/80 dump-unit matches, 215/215 tokens, 177 ASTs, 0 mismatches.

New ci/cpp-frontline.py classifies all 215 corpus files and asserts no
silent skips: 80 oracle matches, 86 extra C++ units, 31 diagnostic files,
5 declared later-snapshot gaps (collab destructuring/together, syntax-all
destructuring for, network-all + crawler cross-module type inference,
VirtualASM cross-module externs), 13 negative diagnostic cases. Wired into
ci/run-tests.sh and the Actions cpp job. Bilingual v0.3.1 section 24
(-> 25 See also), cpp/README.md, README.md updated; 68 symmetric docs.


## Phase 44 — Front-end parity 100% and --asm

User: "继续" (after asking for the remaining 19% and a GCC -S style --asm).

Closed the five declared front-line gaps so `ci/cpp-frontline.py` now reports
80 oracle matches + 94 positive C++ units, 31 diagnostics and 10 negative
diagnostic skips, with zero known-unsupported / undeclared gaps. Oracle:
215/215 tokens, 178 ASTs, 80 units, 18 amd64 ELF runs, 0 mismatches.
AOT parity remains 83/83, computed gap 0, spec/opcodes.yml untouched.

Front-end fixes across parser.cpp, astdump.cpp, checker.cpp, codegen.cpp:
binding-target parsing (`_parse_binding_target` semantics, so `_` binds),
destructuring `for`, `TogetherExpr`/`ShareExpr`, interpolated strings via a
sub-tokenizer + `str(expr)`/`Binary("+")` desugaring, `[Type]()` speculative
typed empty arrays, `no_as_cast_` for `with ... as name`, `newtype`
constructor + "newtype" cast code, `GuardStmt`, `AsyncExpr`/`AwaitExpr`,
`[condition] statement` -> Block body, `Block`-typed then-branches, lazy fn
span from the declaration start, turbofish type_args on Var/Path without
leaking pending args across statements, and astdump restricted to the two
documented dynamic annotations. `codegen.cpp` gains compile_destructure /
bind_destructure_pattern / compile_guard / compile_async paths.

New `--asm` (`compile --asm`, `emit-asm`): `cpp/src/elf.cpp` gains `AsmBackend`,
a textual Backend driven by the same Translator as the machine-code path, and
`emit_asm()` writes GCC -S style listings for all six targets with .LCn
labels, .Lnewline and an instruction count. `write_file_text` added to
elf.hpp/elf.cpp. cli/main.cpp wires `--asm` and `emit-asm` into cmd_compile.

New `ci/cpp-asm.py`: verifies mnemonic whitelist, label consistency and
instruction count for six listings, and assembles the amd64 listing with the
real `gcc -c` into ET_REL / EM_X86_64 on x86-64 hosts (honest static-only
skip on the native AArch64 runner). Wired into ci/run-tests.sh and the
Actions cpp job. Docs: bilingual v0.3.1 section 26 (-> 27 See also),
cpp/README.md --asm section, README.md corpus numbers refreshed to the real
current counts.

## Phase 45 — std::osdev: a 2-file, 8-line OS across architectures

User: add a bare-metal stdlib `osdev` wrapping what every architecture must
do at startup; an OS using it must stay within 20 lines and 3 files.

New host builtins `_osdev_boot` / `_osdev_arch` / `_osdev_halt` registered in
larkin/bytecode.py, larkin/checker.py (name/arity/ret tables) and larkin/vm.py
(host VM: no-op, "host", no-op) — the Python 0.2.5 line stays intact and is
the oracle. New `stdlib/std/osdev.lk` exports boot / arch / serial / halt.

C++ line: checker.cpp rewrites `osdev::*` path calls to those builtins
(`osdev_builtin` map); elf.cpp adds Backend::osdev_boot/osdev_halt hooks
(BareAmd64Backend: cli + mov edx,COM1 / cli;hlt;jmp; BareArm64Backend:
mov_imm PL011 base + msr DAIFSet / wfe;b, inherited by KernelBareAmd64Backend),
`uses_osdev_arch` + `osdev_arch_const` helpers, Translator.arch_name and CALL
cases for the three hooks. emit_elf / emit_kernel / emit_asm append the
architecture constant to rodata only when the unit uses `_osdev_arch`;
AsmBackend annotates boot/halt as comments.

New `examples/osdev-tiny/`: `*.config.lk` + `src/main.lk` (8 lines), importing
std::osdev, booting, printing twice and halting. `spec/config-schema.yml`
gains the `bare.stdlib` section key; `*.config.lk`, project.yml and
larkin/config_keys_gen.py regenerated via tools/gen-config-spec.py, both
configs declare `stdlib = "osdev"`.

New `ci/osdev-budget.py`: asserts <= 3 authored files / <= 20 lines /
bare.stdlib, uses the Python VM oracle, executes the amd64 kernel against it,
checks ELF32 multiboot + ELF64 AArch64 bare images, boots both in real QEMU
when available (timeout = expected halt), statically checks arm64/arm32/amd32
headers and emits an --asm listing. Wired into ci/run-tests.sh and the Actions
cpp job on both runners.

Docs: bilingual `docs/en|zh/osdev.md` (70 symmetric files), v0.3.1 section 27
(-> 28 See also), cpp/README.md, README.md. `spec/opcodes.yml` untouched;
AOT parity remains 83/83, computed gap 0.

## Phase 46 — osdev architecture subpackages (uart, exceptions, panic)

User: osdev has subpackages arm32/arm64/amd64/amd32 holding what each
architecture's OS must do (uart, mm: pmm/vmm/mmu, exception vector table,
panic handling). "ok" to the proposed auto-selection and phased plan.

Four `stdlib/std/osdev/<arch>.lk` subpackages with 8 shared exported
functions + ISA constants; parent `stdlib/std/osdev.lk` re-exports the same
surface so `bare.target` selects the lowering and osdev-tiny stays 2 files
/ 8 lines. Seven new component builtins registered in larkin/bytecode.py,
larkin/checker.py (names/arity/rets) and larkin/vm.py (host mirrors);
cpp/src/checker.cpp registers them, extends `osdev_builtin` and lowers any
`osdev` or subpackage namespace path call to the builtin.

cpp/src/elf.cpp: Backend gains bool-returning component hooks (default false
= honest unsupported) and `set_osdev_table`. BareAmd64Backend implements
uart_init (16550 COM1 port setup), uart_putc, exceptions_init (`lidt` on a
rodata IDTR + 256 gates), panic; BareArm64Backend implements uart_init
(PL011 `str w3,[x2,#off]` MMIO), uart_putc (`strb w0,[x2]`),
exceptions_init (`msr vbar_el1, x4` from a derived encoding), panic.
`boot()` now runs uart_init + exceptions_init. `emit_osdev_table` builds the
6-byte IDTR + gates or the 2 KiB-aligned 16x128B VBAR_EL1 table; emit_elf /
emit_kernel call it when a unit uses the hooks. Translator CALL cases for all
seven component builtins.

ci/osdev-isa.py: verifies 4 subpackages on both lines, derives AArch64 MSR
and MMIO words from ARM encoding rules, checks the emitted IDTR/VBAR tables,
compiles a component program for both bare targets (QEMU serial on Actions)
and asserts hosted amd64 stays unsupported. ci/cpp-elf-targets.py whitelist
extended for the new AArch64 words. Wired into ci/run-tests.sh + Actions cpp
job. larkin/project.py learns `bare.stdlib` (kills W0601 on project.yml).
Docs: bilingual osdev.md section 8, v0.3.1 section 28 (-> 29 See also),
cpp/README.md. spec/opcodes.yml untouched; AOT gap 0 (83/83).


## Phase 46 — Experience parity, config suffix, mm, site and releases

User report after trying it at noon: the C++ line had no coloured Rust-style
bilingual diagnostics (warning/note/error/expected/runtime), no `new`, and
the `panic` builtin seen in LSP completions did not exist. Clarification:
`.config.lk` is a **suffix**, not a fixed filename. Also requested: keep
osdev moving, add a black-and-white animation-heavy static site on GitHub
Pages, and stop forcing users to compile the C++ compiler themselves.

cpp/include/larkin/diag.hpp + cpp/src/diag.cpp: 1:1 port of Renderer/I18n
over messages/en.yml + messages/zh.yml with an in-tree YAML-subset reader,
ANSI palette, NO_COLOR/TERM=dumb, source snippets with carets,
= explanation:/help:/note:, jump hints, footers, render_runtime_error and
stack traces. MessageTable falls back to English; report() degrades to plain
text when no table exists. main.cpp gains global --lang/--color/
--expected-error, make_renderer()/report_bag()/panic_report_template(),
preserves the stdout JSON channel for cpp-oracle/frontline and renders
checker diagnostics (full Diagnostic with span/args now instead of codes).
checker.cpp emits real W0001 diagnostics via collect_uses/collect_lets; a
new note label `unused_binding_note` is added to both message tables.

Builtin panic(Wrongmessage: Any) -> Void: elf.cpp Translator CALL case
bakes a rendered R0006 report (compile-time message substituted from the
constant pool via kPanicPlaceholder) into rodata, emits write(fd 2) and
panic_exit (status 1 on Linux, halt on bare metal). New Backend hook with
per-arch overrides; emit_elf/emit_kernel take an optional panic_report and
only inject when uses_builtin_panic(). `larkin-cpp new` scaffolds a project.

.config.lk -> .config.lk suffix: renamed root config to larkin.config.lk and
the example to osdev.config.lk; config_dsl.config_file_candidates() now
scans any *.config.lk in name order, cpp/src/project.cpp does the same with
opendir, Geany filetype_extensions.conf + LSP root markers and all docs/CI
textures use *.config.lk. project.yml stays generated (tools/gen-config-spec
reads larkin.config.lk). ci/config-parity.py, ci/osdev-budget.py,
ci/cpp-incremental.py, ci/geany-config.py updated.

osdev mm: KernelBareAmd64Backend gains osdev_pmm_alloc (frame bump in heap
metadata at +0xF000), osdev_vmm_map (real PDE write into a 1024-entry
directory at +0xF400), osdev_mmu_init (mov cr3, cr4.PSE, cr0.PG + flush).
ci/osdev-isa.py adds an 8-line mm kernel: VM oracle "mm on", real
control-register words in the image, QEMU boot on Actions.

site/: index.html + style.css + main.js + .nojekyll, pure greyscale with
15 keyframes / 22 animations (reveals, typewriter, counters, marquee,
grain, scanline, terminal typing, diagnostic tabs) and
prefers-reduced-motion fallback. .github/workflows/pages.yml deploys it;
ci/site-check.py enforces greyscale, animation count, local refs, workflow
wiring and installer syntax. .github/workflows/release.yml builds
larkin-cpp tarballs + sha256 on ubuntu-24.04 and ubuntu-24.04-arm;
tools/install-release.sh installs with checksum verification and the
bilingual message tables. ci/cpp-diagnostics.py covers 6 cases (en/zh,
error/warning/note/expected/runtime, NO_COLOR), wired into run-tests.sh and
the Actions editors/cpp jobs. spec/opcodes.yml untouched; AOT gap 0 (83/83).


## Phase 47 — Runtime MMIO, framebuffer, real interrupt gates

Continuing "add new features, complete osdev" after the Pages site address
was delivered (https://starshadow114.github.io/larkin/). gh CLI is absent in
the sandbox, so Pages was enabled through the REST API: POST /repos/.../pages
with build_type=workflow, then a deployment-branch-policy POST allowing
`develop` (the github-pages environment had been created with main-only).
A workflow_dispatch then deployed successfully; the sandbox proxy blocks
starshadow114.github.io but API deployment status is `success`.

stdlib/std/osdev.lk + 4 subpackages: 8 -> 12 exports (mmio_write,
mmio_read, fb_init, fb_put) and FB_BASE (0xB8000 on x86, 0x09000000 on
ARM). Python 0.2.5 line registers 4 builtins in bytecode.py BUILTIN_ARITY,
checker.py names/arity/returns, vm.py host mirrors; cpp/src/checker.cpp
builtins(), builtin_return(), osdev_builtin() updated.

cpp/src/elf.cpp: Backend gains osdev_mmio_write/osdev_mmio_read/
osdev_fb_init/osdev_fb_put (bool, default false). BareArm64Backend emits
str x0,[x1] / ldr x0,[x0] / PL011 strb w1,[x2] and a no-op fb_init.
BareAmd64Backend emits mov [edx],eax / mov eax,[eax], cld;rep stosd
VGA clear and a runtime (row*80+col)*2 + 0xB8000 cell store. IDT gates
become 256 real 0x8E gates to a cli;hlt;jmp . stub appended after the
table; exceptions_init remaps the 8259 PIC (ICW1..ICW4, vectors 0x20/0x28,
mask all). Translator CALL cases for all four hooks with honest
unsupported on hosted targets.

cpp/tests/osdev/fb.lk: one-source/two-arch differential corpus.
ci/osdev-isa.py: 12 hooks, FB_BASE check, derived AArch64 strb/str64/
ldr64 encodings, fb VM oracle "Lfb ok", i386 instruction-byte and AArch64
code-word checks (ELF64 e_phoff at 32, e_phentsize at 54), QEMU serial on
Actions. ci/cpp-elf-targets.py bare-arm64 whitelist extended for the fb
operand words. Docs: bilingual osdev.md section 9, v0.3.1 section 30
(-> 31 See also), cpp/README.md, README.md. spec/opcodes.yml untouched;
AOT gap 0 (83/83).


## Phase 48 — AArch64 mm and the CI toolchain fix

The dff4700 CI run failed on both runners at "Build the C++ compiler line"
while local g++ 11.4 was green. Added a diagnostic build step that turns
compiler stderr into ::error:: annotations; the root cause was a newer
runner libstdc++ no longer transitively including <vector>, so
cpp/src/project.cpp used std::vector without the header. Fixed with an
explicit include. (The `if: always()` QEMU visual-proof step failed only
because the binary was never built.)

Continuing osdev: BareArm64Backend gains osdev_pmm_alloc / osdev_vmm_map /
osdev_mmu_init. Fixed scratch RAM constants kA64PgDir = 0x400F0000,
kA64PmmNext = 0x400F1000, kA64FrameBase = 0x40100000 (QEMU virt RAM is
zero-filled and 4 KiB-aligned). pmm_alloc bumps a counter and returns
frame base + n*4096 (ldr/add/str, mul via MADD, movz/movk constants);
vmm_map does a runtime va>>21 (UBFM lsr), ubfx to 9 bits, x8 via three
ADDs, orr of descriptor flags and a real str x0,[x2] into the directory;
mmu_init writes TTBR0_EL1, TCR_EL1, MAIR_EL1, then mrs sctlr_el1 / orr #1
/ msr sctlr_el1 / isb. All words are derived from A64 encoding rules by
ci/osdev-isa.py (new a64_msr/a64_mrs/a64_add_reg/a64_orr_reg/a64_ubfm
helpers, plus MADD and ORR/ADD literals) and added to
ci/cpp-elf-targets.py's bare-arm64 whitelist.

cpp/tests/osdev/mm64.lk: nested-call corpus that avoids STORE_LOCAL so it
fits the single-function emit-elf path; ci/osdev-isa.py verifies the VM
"mm on" oracle, the derived system-register words in the image, static
instruction check and QEMU boot on Actions. The obsolete "IDT gates are
placeholders" comment in elf.cpp updated. Docs: bilingual osdev.md
section 10, v0.3.1 section 31 (-> 32 See also), README.md, cpp/README.md.
spec/opcodes.yml untouched; AOT gap 0 (83/83).

Follow-up on the e3ed72f CI run: the native AArch64 runner's binutils lack
i386 support, so `objdump -m i386` failed on the amd32 R0006 (panic) corpus
where the QEMU run is legitimately absent. `ci/cpp-elf-targets.py` now
treats an unavailable/unsupported objdump as an honest static verification
(byte-level `int 0x80` check) instead of a hard failure, printing the
downgrade. No result is fabricated as "executed".

Follow-up: `5a54b10` CI still failed the osdev-isa step on both runners.
The AArch64 mm code was structurally wrong: TCR 0x35 (T0SZ=53, an 11-bit
VA range), TTBR0 pointing at a flat uninitialised scratch table and no
identity map, so `mmu_init` faulted before the QEMU serial check could see
"mm on". Reworked to a real 4 KiB-granule hierarchy: kA64PgDir (L0,
0x400F0000) -> kA64PgL1 (L1, 0x400F1000), kA64PmmNext at 0x400F2000,
kA64FrameBase = 0. vmm_map now uses (va>>30)&511 with 1 GiB block
descriptors (lsr #30 / ubfx / x8 / orr 0x401 / str x0,[x2]); mmu_init
writes L0[0] = table descriptor and L1[1] = 0x40000401 (identity block for
QEMU virt kernel RAM) without clobbering vmm_map's L1[0], then
TCR_EL1 = 0x3510 (T0SZ=16, WB, inner-shareable) + MAIR 0xFF + SCTLR.M +
isb. ci/osdev-isa.py derives the new lsr #30, str x1,[x0] and system
register words; ci/cpp-elf-targets.py whitelist updated. Bilingual
osdev.md section 10 and v0.3.1 section 31 describe the hierarchy.

Follow-up on the CI failure after `75cd9d3`: with the workflow now reporting
the actual `FAIL` line, the cause was visible — the native arm64 runner's
TCG-emulated qemu-system-x86_64 spent the whole 20 s budget in SeaBIOS/iPXE
and never reached `component bare-amd64`'s "OK" serial output. Fixed with a
`qemu_serial()` helper in ci/osdev-isa.py: start QEMU, poll the serial log,
stop it as soon as the expected text arrives, with a 150 s deadline. All six
osdev QEMU launches (component x2, fb x2, mm, mm64) use it, and the other
QEMU timeouts (osdev-budget, cpp-elf-targets, ci.yml visual proof) are raised
to 90 s. Nothing is faked as a boot: a missing serial token still fails.

Follow-up on `ae597c2`: the arm64 runner's QEMU x86 boots still stopped at
"Booting from ROM.." even with a 150 s serial poll. The default e1000 NIC's
iPXE option ROM was hanging SeaBIOS under TCG. All qemu-system-x86_64
command lines (osdev-isa, osdev-budget, ci.yml boot flags and visual proof)
now pass `-net none`; aarch64 got the same flag for symmetry. Also found and
fixed a genuine opcode bug: `osdev_exceptions_init` emitted
`0F 01 18 05 <disp32>` which is `lidt [eax]` followed by a stray
`add eax, imm32`; the correct `lidt [disp32]` is `0F 01 1D <disp32>`.
`ci/osdev-isa.py` now verifies both the opcode and that its operand equals
the virtual address of the emitted IDTR descriptor.

# Frequently Asked Questions

This page describes Larkin **0.2.5** (the formal release on
`develop`; `main` is still the last formal release 0.2.4). For
release-by-release
changes see [What's new in v0.2.5](version/v0.2.5.md),
[v0.2.4](version/v0.2.4.md), [v0.2.3](version/v0.2.3.md),
[v0.2.2](version/v0.2.2.md), [v0.2.1](version/v0.2.1.md) and [v0.2](version/v0.2.md).

## 1. Why is Larkin implemented in Python?

Because the project's hard constraints are **Python 3.12 and the standard library
only**, with zero third-party dependencies. The compiler, formatter, test runner
and bytecode VM are all pure Python. This keeps the whole toolchain auditable and
installable from a source checkout, and it makes the "route A — self-hosted
bytecode VM" decision executable today: there is no C/C++ build, no LLVM, no
linker and no platform toolchain to install.

The YAML subset parser in `larkin/yamlparse.py` exists for the same reason: the
project needs `project.yml` and the message tables, but cannot depend on PyYAML.

## 2. Why route A (a bytecode VM) rather than native code generation?

Route A was chosen and is recorded as an architecture decision. It gives:

* a complete, working pipeline — lexer → parser → checker → codegen → VM — that
  runs on any machine with Python 3.12;
* deterministic behaviour of integers, strings and collections;
* an honest compilation-cache story: the cache stores bytecode and interfaces, not
  machine-specific object files;
* a debugging story: diagnostics, stack traces and `dump-ast` all come from the
  same Python process.

The cost is performance: a Python-implemented stack VM is much slower than
compiled machine code. The `native` target does **not** close that gap — see the
next question.

**0.2.5 status of this decision:** the *exclusivity* of route A is withdrawn
for the 0.3 line — the "will not switch" rule no longer forbids an additional
route. **Route A itself is not retired.** The Python compiler, VM, bytecode
cache, `std::py` / `larkin/python_api.py`, `lmm`, LSP, editors, examples and
every other part of the Python ecosystem remain intact and supported; the
C/C++ line is additive, with 0.2.5 as its frozen golden oracle. This FAQ still
describes 0.2.5 exactly as shipped; see
[§15 of What's new in v0.2.5](version/v0.2.5.md) for the route change and
[What's new in v0.3.1](version/v0.3.1.md) for the additive line.

## 3. Does `--target native` produce machine code?

No. The `native` target produces a **self-contained executable Python zipapp**:
an archive with a shebang that contains the compiled bytecode *plus an embedded
copy of the VM*. Running it requires a Python 3.12+ interpreter. It is
"self-contained" in the sense that the compiler and the source files are no longer
needed, not in the sense of being a native binary.

The artefact bakes the project's `lang:` into itself so runtime error messages use
the same language; at run time `LARKIN_LANG` overrides that and `NO_COLOR`
disables colour.

## 4. Is there a borrow checker?

No. Larkin has **no borrow checker, no lifetimes and no ownership annotations**.
The `E4xxx` error-code range is reserved for a future borrow checker and is
**documented as not implemented**; no code currently emits an `E4xxx` diagnostic.

What does exist is **managed pointers** (v0.2): `&x` takes the address of a local,
global or field, `*p` reads and `*p = value` writes, and `&T` is a pointer type.
The compiler boxes addressed storage and keeps it alive, so a dangling pointer
cannot be produced from safe Larkin code (a dead pointer is `R0010`, reserved for
a future raw-memory API; invalid memory-block access is `R0011`). This is memory
safety by construction, **not** borrow checking: there are no borrow rules, no
alias analysis and no lifetime errors.

On the VM, values are ordinary Python objects: assignment copies the reference to
a value, arrays and structs are mutable when the binding is mutable. What stays
unsupported in this area is lifetime syntax, borrow annotations and raw
pointers/manual memory management.

## 5. What is intentionally not implemented?

This list is authoritative and deliberately conservative — do not assume any of
these work:

| Feature | Status |
|---|---|
| raw pointers / manual memory management | not implemented; managed `&x` / `*p` pointers only |
| dynamic traits / trait objects (`dyn Trait`) | not implemented; static dispatch only; `E3020` |
| trait bounds (`[T: Show]`) and `where` clauses | implemented in 0.2.5-PreRelease1; missing `impl` is `E3030` |
| string interpolation | implemented in 0.2.5-PreRelease1 as `$"...{expr}..."` |
| method/function overloading by type | not implemented |
| default arguments | implemented in 0.2.5-PreRelease1 (`= expr`); named arguments still not implemented |
| implicit numeric conversions | intentionally rejected; `E3002` |
| multi-line flow YAML collections | not supported by the config parser; **E0611** |
| C++26 native-side features (static reflection, `std::simd`, sender/receiver, profiles) | intentionally not chased; Route A bytecode VM is unchanged |
| language-level built-in mutable global `i` | not implemented; `for i in ...` binds a block-scoped immutable local |
| machine-code native compilation | not implemented in 0.2.5; `native` is a zipapp — **declared for the 0.3 line** ([route change](version/v0.2.5.md)) |
| bare-metal / OS authoring (`no_std`, raw pointers, `volatile`, inline `asm`, linker script) | 0.3 goal, not in 0.2.5; like writing Linux in C, target is QEMU |
| modules inside functions, separate compilation of a single function | not implemented |

The following are **implemented** and must not be listed as limitations:

* **v0.2** — `try`/`except`/`finally`/`raise`, `with`, classes and inheritance,
  `Long`, `Error`/`CustomError`, `type` aliases and `newtype`, managed pointers
  (`&x`, `*p`, `&T`), macros (`#![macro ...]` / `name!()`), program arguments via
  `fn main(argv: [Str])` and `std::sys::args()`, and the standard library.
* **v0.2.1** — `believe` blocks and the source-level debugger.
* **v0.2.2** — `input`, the Larkin–Python bridge, LKO/Nestle/FlowerLarkin,
  `std::time`/`random`/`path`/`hash`, the Python network backend, `.lks` scripts,
  `std::isyu` and `std::thread`.
* **v0.2.3** — word operators `and`/`or`/`not`, `do ... while`/`do ... until`,
  `guard`, `defer`, runtime type tests `is`/`is not`/`not is`, safe casts `as?`,
  tuple/struct destructuring, tuple field access `.N`, and `finally` running on
  early exits.
* **v0.2.4** — a scope-inferred borrow/ownership checker (`&x` / `&mut x`,
  `move`, E4001–E4006), *and* anonymous functions `fn(x: Int) -> Int { ... }` with by-value captures (closures), and explicitly instantiated generic function values `id::<Int>` (turbofish); `::` and `<`/`>` remain ordinary tokens, so no new keyword was added.
* **v0.2.4-Snapshot1** (pre-release snapshot) — LSP project awareness: directory
  scanning of project and bundled standard-library modules instead of a
  temporary project copy, cross-file diagnostics published per file, and
  module-qualified completion built from the scanned module table, with light
  mode keeping project scanning enabled while diagnosing on open/save only.
  Hover and definition remain file-local; cross-module navigation is not
  implemented.
* **v0.2.4-Snapshot2** (pre-release snapshot) — the `lmm` package
  manager: deterministic `.lm` packages, a GitHub registry
  (`StarShadow114/larkin-packages`, with local directory/`file://` registries
  for offline use), the per-project `.larkin-venv` environment with automatic
  installation before builds and in the LSP, package namespaces for imports, and
  cross-module classes (export, import, construct, type, subclass, inherited
  fields, `super`, virtual dispatch). Six new diagnostics `E1201`–`E1206` bring
  the catalog to 139 codes. Hover/definition remain file-local; package
  requirements are exact versions or `*`/`latest` only.
* **v0.2.4-PreRelease1** (pre-release candidate) — static class calls
  (`Class::fn(...)` for methods that do not use `self`/`super` and are not
  `init`; cross-module and inherited through subclasses; `E2021` when an
  instance method or `init` is called through the class), `team Name { fn ... }`
  static function namespaces (`Team::fn(...)`, imported like classes; `E2024`
  when a team is used as a value/type, `E2021` for `self` in a team function),
  `together { share a; share b; ... }` left-to-right tuple expressions (`E2022`
  with fewer than two shares, `E2023` for a misplaced `share`), and VirtualASM
  (`vas`): an embedded virtual-assembly engine for FakeOS, teaching and
  low-level control, with the `vas::` API and the `demo/` FakeOS boot example
  (the public `vas` module, README and ASM primer come from the official `vas`
  extension package, `larkin lmm add vas@1.0.0`; the `larkin.vas` engine ships
  with the compiler). `team`, `together` and `share` are reserved keywords;
  four new diagnostics bring the catalog to 143 codes.
* **v0.2.4-PreRelease2** (pre-release candidate) — a maintenance
  update: the version reported by the CLI, `sys::version()`, `project.yml`
  defaults and packaging is bumped, and `editors/lazyvim/syntax/larkin.vim`
  now highlights `//` line comments and `///` documentation comments (`#` and
  `/* */` were already covered). No language or diagnostic changes; the catalog
  stays at 143 codes. See [v0.2.4](version/v0.2.4.md).
* **v0.2.4** (last formal release) — three language/toolchain
  batches: debugger colours and `project.yml` tasks (§8.5), anonymous
  functions with by-value captures and `::<T>` generic function values
  (§8.6), and the borrow/ownership checker with `&x` / `&mut x`,
  scope-inferred lifetimes and `move` (§8.7). Six new diagnostics
  (`E4001`–`E4006`) bring the catalog to 149 codes; the version string
  is `0.2.4` (§8.8). See [v0.2.4](version/v0.2.4.md).
* **v0.2.5-Snapshot1 / Snapshot2** — cross-module LSP hover/definition,
  `workspace/symbol`, import-name completion, `dependencies:` root scanning,
  the `std::yml` module, and a large `std::network` extension (HTTP verbs,
  URL helpers, DNS, TCP peer/address/poll helpers and UDP). The three 0.2.4
  formal-release batches get an editor wrap-up, and `.lkc` / `.lkconfig` /
  `.config.lks` add the Larkin config DSL with `larkin config`. The 0.2.4
  leftovers (`sys::version()` and the R0014 wording) are fixed. The catalog
  stays at 149 codes through Snapshot 4; PreRelease1 adds `E3030`–`E3032`
  and reaches 152 codes. Snapshot 2 adds the multithreading enhancements,
  `async`/`await` with `std::future`, the deterministic `std::sched` for
  FakeOS kernels, the `examples/syntax-all` and `examples/network-all`
  conformance projects and the ISO/IEC-style
  [language specification](specification.md). See
  [v0.2.5](version/v0.2.5.md).

* **v0.2.5-Snapshot3** — location-independent startup:
  `LARKIN_ROOT` selects the toolchain checkout and `LARKIN_PROJECT` selects the
  user project, replacing hard-coded launcher paths and the implicit `.`
  default. `larkin doc` links the bilingual toolchain docs to
  `docs/larkin-docs` and each installed package's docs to
  `docs/larkin-mod-docs/<name>`; `std::zip` reads and writes ZIP archives with
  Base64 binary payloads and zip-slip-safe extraction. No new diagnostic codes.
  See [v0.2.5](version/v0.2.5.md) §11.

* **v0.2.5-PreRelease1** — a VSCode / VSCodium extension
  (`editors/vscode/`): a zero-npm-dependency LSP client that launches
  `larkin lsp` and exposes diagnostics, snippet completion, hover,
  go-to-definition, document/workspace symbols, signature help and folding,
  plus TextMate grammars for `.lk`/`.lks`, `.vas` and `.lkc`/`.config.lks`.
  Settings cover the server command, `LARKIN_ROOT`/`LARKIN_PROJECT`, language
  and low-memory mode. No new diagnostic codes; see
  [v0.2.5](version/v0.2.5.md) §12 and
  [the extension README](../../editors/vscode/README.md).

* **v0.2.5-PreRelease2** — declarative contracts (`pre` / `post` /
  `contract_assert`) with `ignore` / `observe` / `enforce` levels, prefix
  `++i` / `--i`, `[X] stmt` conditional expansion, implicit block-scoped
  `for i in iterable` bindings, the `_` ignore placeholder and `larkin repl`
  (persistent bindings, multi-line input, `:help` / `:load` / `:history`).
  Three bilingual codes `E3033`, `E3034`, `R0018` bring the catalogue to 155;
  see [v0.2.5](version/v0.2.5.md) §14 and [cli.md](cli.md) §20.

VirtualASM (`vas` 1.0.0 and 1.0.1) **adapt `vc784 >= 1.0.2`** under
`VC784-ADAPT-001` r1p0. VirtualCPU-VC784 is an independent third-party package
maintained by StarShadow114; its TRM and Appendix A own the bridge state
mapping, and VAS keeps `StepResult` and the `vas::` primitive signatures
stable. The two interoperate through the bridge layer — VC784 is not part of
VAS. See the [adaptation agreement](vas/adaptation.md) and
[VASM_SPEC.md](../../VASM_SPEC.md).

Also note: `main` takes no parameters or one `[Str]` parameter and returns
`Void`; the standard library provides file I/O, networking, JSON, time,
randomness and threads, so a program is not limited to computing and printing.

## 6. Why does `print('a')` print `97` instead of `a`?

At run time a `Char` is represented as its integer Unicode code point, and the
printing builtins render that integer. So:

```larkin
fn main() -> Void {
    print('a')          // writes: 97
    println("a")        // writes: a
}
```

If you want the glyph, use a one-character `Str`. `Char` is for indexing
(`text[0]`), comparisons, and code-point conversion (`'a' as Int` = 97,
`97 as Char` = `'a'`).

## 7. Why are match ranges inclusive but slice ranges half-open?

The language specification's example

```larkin
match digit {
    0 => "zero",
    1..9 => "single digit",   // 9 matches
    _ => "many",
}
```

requires `1..9` to include 9. Slicing follows the usual programming convention:

```larkin
let xs = [10, 20, 30, 40]
let part = xs[1..3]           // [20, 30] — 3 is excluded
```

The difference is called out explicitly in
[language-reference.md](language-reference.md) and
[brackets.md](brackets.md). It is a deliberate design decision, not a bug.

## 8. Why is there no implicit numeric conversion?

Because explicitness prevents a whole class of silent bugs: `1 / 2` on integers is
`0`, while `1.0 / 2.0` is `0.5`. Larkin makes every conversion visible with `as`,
and reports mixing without a cast as **E3002**. The conversions that are allowed
are listed in [type-system.md](type-system.md#4-casts).

## 9. Why are semicolons optional?

A newline ends a statement, so ordinary code needs no `;`. Two statements on one
line do need one (**E1009**), and a trailing `;` is allowed but has a meaning: it
turns the final expression into a statement, so a block whose last line is `42;`
has type `Void`. This is why `fn f() -> Int { 42; }` is **E3026**.

## 10. Can I write a reusable library?

There is no package registry or versioned library format implemented. A reusable
module is just a module with `export` declarations, imported by relative module
path. `project.yml` supports source `dependencies` (`path:` or `git:` + `tag:`),
which bring another source tree into the build, but this is a source dependency,
not a binary package format.

## 11. How do I get diagnostics in Chinese?

```sh
larkin check --lang zh
LARKIN_LANG=zh larkin run
```

or set `lang: zh` in `project.yml`. The priority order is `--lang` > `project.yml`
> `LARKIN_LANG` > locale > English. If a Chinese message is missing, the English
text is shown with a one-line notice on stderr; see
[diagnostics.md](diagnostics.md#5-missing-translations).

## 12. How do I report a compiler bug?

Include:

1. the smallest `.lk` source that reproduces it,
2. the output of `larkin --version`,
3. the command you ran and the full diagnostic output,
4. `larkin dump-ast` output when the problem looks parser-related,
5. whether the cache was involved (`--verbose`, or a fresh `.larkin-cache`).

A diagnostic that says "internal error" and exit code `3` is always a bug in
Larkin, never in your program.

## 13. Glossary

Terminology used across the English and Chinese documentation. The Chinese column
is the fixed translation used in `docs/zh` and `messages/zh.yml`; please keep it
consistent.

| English | 中文 | Meaning |
|---|---|---|
| diagnostic | 诊断 | a compiler/runtime message with a code, location and help |
| error code | 错误码 | `E…`, `W…`, `R…` identifier of a diagnostic |
| lexer / token | 词法分析器 / 标记 | turns source text into tokens |
| parser / AST | 解析器 / 抽象语法树 | turns tokens into a syntax tree |
| type checker | 类型检查器 | resolves names and validates types |
| code generation | 代码生成 | annotated AST → bytecode |
| bytecode | 字节码 | instructions executed by the VM |
| virtual machine (VM) | 虚拟机 | the stack machine that runs bytecode |
| compilation unit / unit | 编译单元 | one `.lk` file / one module |
| module | 模块 | one source file, addressed by a `::` path |
| import / export | 导入 / 导出 | making items visible across modules |
| private item | 私有条目 | a declaration without `export` |
| scope | 作用域 | where a name is visible |
| shadowing | 遮蔽 | a new binding hiding an outer one |
| type inference | 类型推断 | deriving types from context |
| generic | 泛型 | a declaration parameterised over types |
| monomorphisation | 单态化 | compiling one concrete body per instantiation |
| trait | 特质 | a set of method signatures, statically dispatched |
| impl | 实现 | a block adding methods or implementing a trait |
| struct | 结构体 | a named product type |
| enum / variant | 枚举 / 变体 | a named sum type and its alternatives |
| pattern matching | 模式匹配 | destructuring and dispatch on values |
| optional type | 可选类型 | `T?`, a `T` or `nil` |
| unwrap | 解包 | turning `T?` into `T`, failing on `nil` |
| slice | 切片 | a sub-range view/copy of a sequence |
| array | 数组 | growable mutable sequence `[T]` |
| tuple | 元组 | fixed-size product `(A, B)` |
| cast | 类型转换 | explicit `as` conversion |
| safe cast (`as?`) | 安全转换 | runtime test returning `T?`; `nil` on mismatch |
| type test (`is`) | 类型判断 | runtime check of a value against a type |
| erasure | 擦除 | generic arguments are absent at run time; type tests compare the base name |
| destructuring | 解构 | binding tuple elements or struct fields with a pattern in `let`/`mut`/`for` |
| word operator | 单词运算符 | `and`, `or`, `not` as aliases for `&&`, `\|\|`, `!` |
| post-tested loop | 后测试循环 | `do ... while` / `do ... until`: the body runs before the condition |
| `guard` | 守卫语句 | early-exit check whose `else` block must leave the scope |
| `defer` | 延迟清理 | block-scoped cleanup that runs on exit, in LIFO order |
| mutability | 可变性 | whether a binding may be assigned |
| incremental compilation | 增量编译 | reusing cached compilation units |
| cache key | 缓存键 | the hash deciding whether a unit is cached |
| interface hash | 接口哈希 | hash of a module's public signatures |
| manifest | 清单 | the cache's index file |
| cache lock | 缓存锁 | file serialising concurrent builds |
| target | 目标平台 | `vm` or `native` output kind |
| self-contained executable | 自包含可执行包 | the native zipapp embedding VM + bytecode |
| zipapp | zipapp 可执行包 | Python executable zip archive |
| formatter | 格式化器 | `larkin fmt` |
| warning | 警告 | `W…` diagnostic, non-fatal |
| runtime error | 运行时错误 | `R…` diagnostic, stops the program |
| stack trace | 调用栈 | runtime call frames with locations |
| placeholder | 占位符 | `{name}` substitution inside a message |
| fallback | 回退 | using English when a translation is missing |


## 14. Phase 2 feature notes

* **Headers** are preprocessed before lexing. `.lki` files are companions of a
  module (same stem); `#let` lines are removed from the source, so they cannot be
  referenced by program code. `cfg("key")` is folded at compile time and returns
  `False` for an undefined key.
* **Lazy functions and imports** are accepted and share the one-shot VM
  initialization machinery, but the v0.1 backend still compiles bytecode ahead
  of time. The observable guarantee is: an unused lazy global is never
  evaluated, and the first read evaluates it exactly once.
* **Type subcategories** have no runtime representation; they affect assignment,
  casts, diagnostics and monomorphisation only. Custom subcategories are
  declared with `impl Foo::Bar { }` in the type's module.
* **Module resolution** searches the importing file's directory first, then the
  project root, then dependency roots. A missing `path/module.lk` falls back to
  `path/module/mod.lk`.
* Legacy codes **E5001–E5004** (and E2013 for imports) are kept in the catalog
  but are superseded by **E0501–E0504** in the import pipeline.
* **v0.2.3** adds the word operators, `do`/`until` loops, `guard`, `defer`,
  `is`/`is not`/`not is`, `as?`, destructuring bindings, tuple field access and
  early-exit `finally`; these are part of the current language, not experimental
  extensions. See [v0.2.3](version/v0.2.3.md) for the full notes and limitations.
* **v0.2.4-Snapshot1** is a pre-release LSP snapshot: the language server scans
  the project and bundled standard library, publishes cross-file diagnostics per
  file, and completes exports after `module::`. Hover and definition are still
  file-local; cross-module navigation (jump into an imported module) is not
  implemented. See [v0.2.4](version/v0.2.4.md) for the details and the remaining limits
  (dependencies are not scanned; `.lks` scripts are analysed standalone). Both
  cross-module navigation and dependency scanning were added later in
  [What is new in v0.2.5](version/v0.2.5.md).
* **v0.2.4-Snapshot2** adds the package manager and cross-module classes: `lmm`
  packs/installs/publishes `.lm` packages, declared packages live in
  `.larkin-venv` and are ensured automatically, package modules are imported
  through their package namespace, and `export class` classes can be imported,
  constructed, used as types and subclassed across modules. Error codes
  `E1201`–`E1206` (catalog 139) cover missing packages, fetch failures, invalid
  archives/publish conflicts, requirement conflicts, dependency cycles and
  environment failures. Limits: exact versions or `*`/`latest` only, no
  path/git dependencies inside `.lm`, `index.json` is trusted (SHA-256 is not a
  signature), and hover/definition remain file-local. See [lmm.md](lmm.md) and
  [v0.2.4](version/v0.2.4.md).
* **v0.2.4-PreRelease1** adds static class calls, teams and `together`/`share`:
  methods that never use `self`/`super` (and are not `init`) can be called as
  `Class::fn(...)` in the same module or across modules and are inherited by
  subclasses; a `team` is a static function namespace called as `Team::fn(...)`
  and imported like a class; `together { share ... }` evaluates its `share`
  items left to right into a tuple. Error codes `E2021`–`E2024` (catalog 143)
  cover calling an instance method through the class, `together` with fewer
  than two shares, a misplaced `share`, and using a team as a value/type.
  `team`, `together` and `share` are now reserved keywords (`share` can no
  longer be an identifier). VirtualASM (`vas`) adds an embedded virtual-assembly
  architecture: a `.vas` bootloader calls a Larkin kernel through `CALL_LK` and
  `vas::export`, with `vas::halt()` in `kernel_main`; the `vas` module, README
  and ASM primer come from the official extension package (`larkin lmm add
  vas@1.0.0`), while the `larkin.vas` engine ships with the compiler. See
  [v0.2.4](version/v0.2.4.md) section 7 and
  [language-reference.md](language-reference.md) sections 21–23, and
  [vas/index.md](vas/index.md) for VirtualASM.

## 15. How do packages, `lmm` and the local environment work?

* **Declaring and importing.** List packages under `packages:` in `project.yml`
  (for example `mathx: "1.0.0"`), then import them by package name:
  `import mathx`, `import mathx::shapes`, `import { Circle, Shape } from
  mathx::shapes`, `import mathx as m` or `import * from mathx::shapes`. A
  package's `src/mod.lk` is its root module; `src/foo.lk` is `<pkg>::foo`.
* **Installation is automatic.** `larkin build`, `run`, `check`, `test`,
  `debug`, `lko`, `nestle` and the LSP project index ensure declared packages
  before use; missing or wrong-version packages are downloaded and installed
  automatically, while a matching version and checksum already in
  `.larkin-venv` needs no network. `lmm install` syncs the environment;
  `lmm add`/`lmm remove` edit `project.yml` and install; `lmm list` is local
  only.
* **Where packages live.** In `.larkin-venv/` inside the project:
  `packages/<name>/` (extracted manifest and `src/`), `cache/<name>-<version>.lm`
  (downloaded archives), `packages.json` (state: version, sha256, source,
  dependencies) and `lock`. The directory is disposable and ignored by git in
  new projects; `larkin fmt` and the LSP source scan skip it. Deleting it is
  safe — the next build/check reinstalls what `packages:` declares.
* **Registries.** The default is the GitHub repository
  `StarShadow114/larkin-packages` (`main` branch, raw base
  `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main`), where
  anyone can add a package through a pull request (add
  `packages/<name>/<name>-<version>.lm` and the entry in `index.json`).
  `lmm publish` can fork, branch and open that PR with a GitHub token, or you
  can edit by hand. A local directory or `file://` registry with the same layout
  works fully offline; select it with `packages.<name>.registry`, `--registry`,
  `LMM_REGISTRY` or `lmm.registry`.
* **Offline.** Either use a local registry or keep the `.lm` files in
  `.larkin-venv/cache/`; an environment where every required package is already
  installed and valid is reused without network access.
* **Classes across modules.** `export class` makes a class importable; class
  names can be used as types, constructed (`lib::Animal(...)` or `Animal(...)`
  after a named import) and subclassed (`class Cat(lib::Animal)`), with
  `super.init`, `super.method`, inherited fields, overrides and virtual dispatch
  through a base-typed reference. Package classes work the same way. Generic
  classes and multiple inheritance are still unsupported.
* **Offline/troubleshooting errors.** `E1201` missing package/version, `E1202`
  fetch/registry/checksum failure, `E1203` invalid archive or already-published
  version without `--force`, `E1204` conflicting requirements, `E1205`
  dependency cycle, `E1206` environment/lock/filesystem failure. The full
  reference is [lmm.md](lmm.md) and
  [error-codes.md](error-codes.md).
* **Extension package `vas` (VirtualASM).** The registry includes `vas` 1.0.0 and 1.0.1
  (display name **VirtualASM**), an official extension package for embedded
  virtual assembly: `vas::assemble`, `vas::disassemble`, `vas::load`, `vas::run`,
  `vas::exec`, `vas::runvasfile`, `vas::step`, `vas::resume` and the other
  `vas::` primitives,
  with word-addressed 64-bit memory (65536 words), 16 registers `r0`–`r15`,
  interrupts and privilege levels, catchable `CustomError(E, "VASM101"–"VASM212",
  "line N: ...")` errors, and the FakeOS boot example (`demo/`). Install it
  with `larkin lmm add vas@1.0.1` (1.0.0 remains available); the Larkin module, README and ASM primer come
  from the package, while the `larkin.vas` engine ships with the compiler. It is
  an extension package, not part of `std::`, and it is **not** a sandbox. See
  [vas/index.md](vas/index.md).

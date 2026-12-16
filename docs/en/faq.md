# Frequently Asked Questions

This page describes Larkin **0.2.4-Snapshot1** (the current pre-release
snapshot; the previous formal release is 0.2.3). For release-by-release changes
see [What's new in v0.2.4](v0.2.4.md), [v0.2.3](v0.2.3.md),
[v0.2.2](v0.2.2.md), [v0.2.1](v0.2.1.md) and [v0.2](v0.2.md).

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
| borrow checker / lifetimes / ownership | **not implemented**; `E4xxx` reserved |
| raw pointers / manual memory management | not implemented; managed `&x` / `*p` pointers only |
| lambdas, closures, anonymous functions | not implemented; `E3027` |
| dynamic traits / trait objects (`dyn Trait`) | not implemented; static dispatch only; `E3020` |
| trait bounds (`[T: Show]`) and `where` clauses | not implemented; `E3027` |
| generic function values | not implemented; `E3027` |
| string interpolation | not implemented |
| `async`/`await` | not implemented |
| method/function overloading by type | not implemented |
| default or named arguments | not implemented |
| implicit numeric conversions | intentionally rejected; `E3002` |
| multi-line flow YAML collections | not supported by the config parser; **E0611** |
| machine-code native compilation | not implemented; `native` is a zipapp |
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
* **v0.2.4-Snapshot1** (pre-release snapshot) — LSP project awareness: directory
  scanning of project and bundled standard-library modules instead of a
  temporary project copy, cross-file diagnostics published per file, and
  module-qualified completion built from the scanned module table, with light
  mode keeping project scanning enabled while diagnosing on open/save only.
  Hover and definition remain file-local; cross-module navigation is not
  implemented.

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
  extensions. See [v0.2.3](v0.2.3.md) for the full notes and limitations.
* **v0.2.4-Snapshot1** is a pre-release LSP snapshot: the language server scans
  the project and bundled standard library, publishes cross-file diagnostics per
  file, and completes exports after `module::`. Hover and definition are still
  file-local; cross-module navigation (jump into an imported module) is not
  implemented. See [v0.2.4](v0.2.4.md) for the details and the remaining limits
  (dependencies are not scanned; `.lks` scripts are analysed standalone).

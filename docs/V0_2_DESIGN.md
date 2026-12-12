# Larkin v0.2 design (working specification)

Status: accepted for implementation. This page is the normative design for
v0.2; implementation notes live in `PROJECT_LOG.md`, user documentation is
updated in `docs/en`/`docs/zh` once features land.

## 1. Goals

v0.2 turns Larkin from a systems-flavoured language into a practical
application language:

1. Python-like statements: `try`/`except`/`finally`, `with`, `class`.
2. `raise` and `CustomError(kind, code, message)` with `E`/`W`/`R` kinds.
3. `Long` arbitrary-precision integers.
4. User-defined types: `type Alias = T`, classes, `newtype`.
5. Safe managed pointers (`&x`, `*p`) and a managed memory-block API.
6. A standard library: `io`, `os`, `sys`, `json`, `base64`, `ast`, `network`,
   `crawler`.
7. File I/O and `main(argv: [Str])` command-line arguments.
8. `#!` script support and inner attributes/macros `#![...]`.
9. A language server (`larkin lsp`) plus a LazyVim extension with syntax
   highlighting and basic completion.
10. An `elf` build target: a real ELF launcher produced with the system C
    compiler, embedding bytecode and messages.

Everything remains Python-3.12-standard-library only on the compiler side.

## 2. Lexical additions

* `#!/...` on the first line is a shebang and is ignored by the lexer; it makes
  the file executable when the project is installed.
* Keywords: `try`, `except`, `finally`, `raise`, `with`, `class`, `newtype`,
  `type` (statement context), `super`, `as` (already exists).
* Type keywords: `Long`, `Error`; `Any` stays.
* Long literals: decimal literal with `L` suffix, e.g. `12345678901234567890L`.
* `#![...]` inner attributes/macros are handled by the file preprocessor
  before parsing (see §9).
* Macro invocation token: `name!( ... )` (identifier, `!`, parenthesised token
  sequence). The expansion happens before the parser sees the tokens.

## 3. Errors and `try`

```larkin
try {
    let value = risky()
} except CustomError(E, 2001) as err {
    println("handled: {err.message}")
} except R as err {
    println("runtime: {err.code}")
} except {
    println("anything else")
} finally {
    cleanup()
}
```

* `raise expr` raises an `Error` value. `CustomError(E, 9001, "message")`
  constructs one; `code` is `Int` or `Str` (an integer is rendered after the
  kind prefix, a string is used as-is), `message` is `Str`.
* Kinds: `E` (user error), `W` (warning), `R` (runtime). Uncaught `E`/`R` are
  fatal diagnostics; an uncaught `W` prints a warning and execution continues
  at the end of the `raise` statement.
* `except` patterns: `except <kind>` (`E`, `W`, `R`), `except CustomError(<kind>,
  <code>)` where `<code>` is a literal or `_`, `except <pattern> as name`, and
  bare `except` catches everything. Clauses are tested in order; the first
  match wins. `finally` always runs, including on `return`/`break`/`continue`
  and on a re-raised exception.
* `try` is an expression whose value is the value of its body block (or of the
  handler block) when used in expression position.
* Built-in runtime failures (`R0001`…) are catchable as `Error` values with
  `kind == R`, `code == "R0001"`.

New diagnostic codes for this area: `E2xxx` (type/placement errors), `R0xxx`
(runtime) reuse existing conventions; user codes are free-form `E/W/R` + code.

## 4. `with`

```larkin
with open("data.txt", "r") as file {
    println(file.read())
}

with lock() as guard, open("x", "w") as out {
    out.write("hello")
}
```

Semantics: evaluate the manager, call `manager.enter()`, bind the result to the
name, run the body, then always call `manager.exit()` (also while unwinding).
`exit` receives no arguments and cannot swallow an exception in v0.2. Multiple
managers nest left to right. `with expr { }` (no `as`) is allowed.

## 5. `class`

```larkin
class Animal {
    let name: Str
    mut energy: Int

    fn init(name: Str) -> Void {
        self.name = name
        self.energy = 100
    }

    fn speak(self) -> Str { return "..." }
}

class Dog(Animal) {
    fn speak(self) -> Str { return "woof" }
    fn init(name: Str) -> Void {
        super.init(name)
    }
}
```

* Instances have reference semantics and identity; `==` on class values is
  identity in v0.2 (`equals` can be overridden later).
* Fields: `let` (read-only after `init`) and `mut`; all fields are declared in
  the class body. Field layout is base fields first, then derived fields.
* Methods: `fn name(self, ...)`; `self` is implicit for calls. Single
  inheritance (`class Dog(Animal)`); overrides are virtual, resolved from the
  runtime class. `super.method(args)` calls the base implementation.
* Construction: `Dog(name)` allocates the object (fields zero-initialised) and
  invokes the `init` method if defined; `init` returns `Void`. Classes without
  `init` can be constructed with no arguments.
* Classes may implement traits by listing them: `class Dog(Animal) impl Named {
  ... }`. `with` uses `enter`/`exit` methods.
* Classes and their members are public by default; `export class` exposes the
  class to importers. Generic classes are not part of v0.2.

## 6. `Long`, custom types

* `Long` is an arbitrary-precision signed integer. Literals use the `L` suffix.
  `Int` and `Long` never convert implicitly except in mixed arithmetic, which
  promotes to `Long`. `as Int` checks the 64-bit range at runtime (`R0009`).
* `type UserId = Int` declares an alias (erased at runtime). `newtype Meters =
  Float` declares a distinct nominal type; values must be constructed with
  `Meters(3.5)` and unwrapped with `as`.
* Type aliases may be generic: `type Pair[T] = (T, T)`.

## 7. Pointers and memory

* Safe managed pointers: `&x` takes the address of an addressable local or
  class field; `*p` reads it, `*p = value` writes it. The compiler boxes
  addressed locals into heap cells, so a pointer never dangles; a pointer to a
  dead/freed cell raises `R0010`.
* `Ptr[T]` is the pointer type; pointers are not integers and cannot be
  cast to `Int`.
* Memory blocks: `mem_alloc(size: Int) -> Ptr[Byte]`, `mem_free(ptr)`,
  `mem_read(ptr, offset: Int) -> Int`, `mem_write(ptr, offset: Int, value: Int)`
  and `mem_len(ptr) -> Int`; operations on a freed block raise `R0011`. The
  block is zero-initialised and bounds-checked. Blocks are managed by the VM
  (reference counted); `mem_free` marks them freed immediately.

## 8. Standard library

Delivered as source modules under `stdlib/` (compiled on demand) plus native
builtins implemented in `larkin/vm.py` and registered in `larkin/builtins.py`:

| Module | Contents |
|---|---|
| `std::io` | `File`, `open`, `read_file`, `write_file`, `append_file`, `read_line`, `print`/`println` re-exports |
| `std::os` | `getenv`, `setenv`, `getcwd`, `chdir`, `listdir`, `exists`, `mkdir`, `remove`, `args` |
| `std::sys` | `argv`, `exit`, `platform`, `version`, `stdout`, `stderr` |
| `std::json` | `parse(Str) -> Json`, `stringify(Json) -> Str`, `get`, `as_*` helpers |
| `std::base64` | `encode`, `decode` |
| `std::ast` | `dump(source: Str) -> Str`, `json(source: Str) -> Str` |
| `std::network` | `get(url, headers?) -> Response`, `post(url, body, headers?) -> Response`, `Response` class |
| `std::crawler` | `links(html) -> [Str]`, `crawl(url, depth) -> [Str]` |

`network` performs HTTP/HTTPS client requests with the Python standard library
(`urllib`), supports headers, timeouts and JSON bodies, and never starts
servers. `crawler` is implemented in Larkin on top of `network` and simple
string scanning.

`main` may be declared as `fn main(argv: [Str]) -> Void`; the CLI passes the
arguments after `--` (or after the script path) as strings.

## 9. `#!` and `#![...]`

* Shebang lines are ignored. `larkin run script.lk arg1` and executable
  `./script.lk` both work after `larkin install` (or a `#!/usr/bin/env larkin`
  line with `bin/larkin` on `PATH`).
* Inner attributes at the top of a file:

```larkin
#![allow(E2013, W0002)]
#![deny(W0002)]
#![warn(E2013)]
#![cfg("release")]
#![entry("start")]
#![macro twice(stmt) { $stmt; $stmt }]
```

`allow` suppresses listed diagnostic codes for the file, `deny` turns warnings
into errors, `warn` restores the default level, `cfg("key")` is equivalent to
`head_define::cfg`, `entry("name")` selects the entry function, and `macro`
declares a declarative token macro. Macro parameters are referenced with
`$name`; invocation is `twice!(println("hi"))`. Macros expand before parsing
and are file-scoped; recursive expansion is depth-limited (`E0901`).

## 10. Tooling

* `larkin lsp`: JSON-RPC 2.0 language server over stdio; initialize, text
  document sync, publishDiagnostics, completion, hover, definition, document
  symbols and shutdown/exit. Standard library only. Diagnostics come from the
  normal compiler pipeline.
* LazyVim extension under `editors/lazyvim/`: a `lua/plugins/larkin.lua` spec
  that registers the server with `nvim-lspconfig`, a Vim syntax file for
  highlighting, and setup instructions. Completion uses the LSP plus a
  keyword fallback.
* `larkin build --target elf`: compile the program, bundle bytecode plus
  messages, then invoke `cc` to build a C launcher with the payload embedded;
  the resulting ELF is self-contained except for a system `python3` (documented
  limitation). `larkin build --target native` remains the zipapp.

## 11. Diagnostic codes (new in v0.2)

| Code | Kind | Meaning |
|---|---|---|
| E0901 | error | macro expansion recursion / expansion failure |
| E0910 | error | malformed `#![...]` attribute |
| E2001 | error | `except`/`finally` placement error |
| E2002 | error | invalid error kind (not E/W/R) |
| E2003 | error | class inheritance cycle or unknown base |
| E2004 | error | duplicate field/method in class |
| E2005 | error | `init` must return Void / wrong signature |
| E2006 | error | `super` used outside a class or without a base |
| E2007 | error | `with` manager missing enter/exit |
| E2008 | error | pointer target is not addressable |
| E2009 | error | type alias cycle / duplicate alias |
| E2010 | error | invalid newtype construction/unwrap |
| E2014 | error | malformed custom error code (reserved) |
| R0009 | runtime | Long to Int overflow |
| R0010 | runtime | use of a dead pointer |
| R0011 | runtime | invalid memory-block access |
| E2011 | error | stdlib module/name not found |
| E2012 | error | wrong main signature |


`E2013` remains reserved for private-import diagnostics; malformed custom
error codes reuse existing argument diagnostics (`E2002`/`E3006`). Exact
numbering is fixed in `messages/*.yml`.

## 12. Delivery criteria

* All v0.2 features have unit tests, at least one example project per area and
  bilingual documentation.
* Existing v0.1/phase-2 behaviour and tests stay green.
* CI: compile, messages, docs, formatter, examples, unit/integration/diag/
  incremental/concurrency suites, plus new v0.2 suites.
* GitHub push and a fresh `/sdcard/Download/DSH-Go/larkin-0.1.0.zip` containing
  `.git`, docs, examples, stdlib and the LazyVim extension.

# Larkin Language Specification
**Reference**: LK-SPEC-0.2.5. **Edition**: 0.2.5.
**Status**: normative specification of the language, toolchain and runtime.

This document is the standards-style rewrite of the Larkin documentation. It
states requirements on implementations and on programs using the vocabulary of
ISO/IEC directives: **shall** denotes a requirement, **should** a
recommendation, **may** a permission, and **can** a possibility. The guides
under `docs/en/` remain informative companion material; where a guide and this
specification differ, this specification is authoritative.

## Foreword
Larkin is a statically typed, systems-oriented programming language with
optional type annotations, expression-oriented syntax, first-class incremental
compilation, bilingual diagnostics and a self-hosted bytecode virtual machine.

The reference implementation is written in Python 3.12 using only the standard
library. It chooses implementation route A (a deterministic bytecode VM) and
does not depend on LLVM, a C toolchain or a JIT. The `native` build target
produces a self-contained Python zipapp embedding the VM, the bytecode and the
message tables; it is not machine code. This edition is the formal 0.2.5
release, the final one of the Python / route A line; the clauses below remain
the normative description of the language that the subsequent C/C++ compiler
line shall keep compatible.

This edition incorporates, by normative reference, all language batches up to
v0.2.4 and the two v0.2.5 snapshots: cross-module language-server navigation,
the configuration DSL, the standard-library YAML and network extensions,
multithreading enhancements, task-based asynchronous execution, the deterministic
scheduler, and the two conformance example projects, and the v0.2.5-PreRelease1 language
extensions (string interpolation, default arguments, trait bounds, `const` /
`static` storage, `switch` and typed empty arrays).

## Introduction
The specification is organised as numbered clauses followed by annexes. Clauses
1 to 4 establish scope, references, terminology and conformance. Clauses 5 to 13
define the language proper. Clauses 14 to 18 define concurrency, configuration,
diagnostics, the VirtualASM interface and the normative standard-library module
set. Annex A is a normative grammar summary; Annex B is a normative diagnostic
code-range table; Annexes C and D are informative.

Requirements on an **implementation** are stated as "the implementation shall";
requirements on a **program** are stated as "a program shall" or by defining a
construct as ill-formed. Diagnostic codes cited in parentheses are normative
references to the message tables in `messages/en.yml` and `messages/zh.yml`.

## 1 Scope
This specification defines:

* the lexical grammar, type system, expressions, statements, declarations,
  patterns, generics, error handling, memory model and ownership rules of the
  Larkin programming language;
* the semantics of threads, mutexes, channels, atomics, task-based asynchronous
  execution and the deterministic scheduler;
* the Larkin configuration DSL and the `larkin config` command;
* the diagnostics model, incremental compilation model, VirtualASM interface and
  the normative set of standard-library modules.

This specification does not define machine-code native compilation, dynamic
trait objects, method or function overloading, generic classes, named
arguments, `unsafe` blocks or implicit numeric conversions. These are outside
the scope of this edition and are listed as intentional limitations in
`faq.md`. Clause 19 defines trait bounds, `where` clauses, string
interpolation and default arguments.

## 2 Normative references
The following documents are indispensable for the application of this
specification. For dated references, only the edition cited applies.

* `docs/ARCHITECTURE.md` — compiler pipeline, AST annotations, bytecode ISA,
  module graph and error-code catalog.
* `VASM_SPEC.md` — VirtualASM instruction set, registers, interrupts and
  VASM2xx error codes.
* `messages/en.yml`, `messages/zh.yml` — normative diagnostic text for all 155
  codes.
* `docs/en/language-reference.md`, `docs/en/type-system.md`,
  `docs/en/generics.md`, `docs/en/brackets.md`, `docs/en/modules.md` —
  informative guides describing the constructs specified here.
* `docs/en/version/v0.2.4.md`, `docs/en/version/v0.2.5.md` — edition history.

Where a normative reference and an informative guide disagree, the normative
reference shall prevail.

## 3 Terms, definitions and notation

### 3.1 Terms and definitions
For the purposes of this specification, the following terms apply.

**unit** — one source module compiled to one serialisable bytecode unit.
**bundle** — the linked set of units executed by the VM.
**interface hash** — the digest of a unit's exported surface used in cache keys.
**managed pointer** — a VM-managed `&T` value created by `&x` or `&mut x`.
**borrow** — a statically tracked alias of a local binding, released at the
closing brace of its checker scope.
**task** — an admitted unit of asynchronous work represented by an `Int` handle.
**future** — the result cell of one task.
**tick** — one indivisible step of the deterministic scheduler.
**diagnostic** — an error, warning or runtime message identified by a code.

### 3.2 Notation
Syntax is described with a BNF-like notation in Annex A. Terminal tokens are
written in their source spelling; non-terminals in lower case; `|` separates
alternatives; `[ ]` denotes an optional element; `{ }` denotes repetition; and
`( )` groups elements. Code examples use `larkin` fenced blocks and are
illustrative, not exhaustive.

Source positions are 1-based line and column pairs. Diagnostic codes use the
form `E1234` (compile-time error), `W1234` (warning) and `R1234` (runtime
error), with `VASM2xx` reserved for the VirtualASM machine.

### 3.3 Conformance keywords
The keywords **shall**, **shall not**, **should**, **should not**, **may** and
**can** shall be interpreted as in ISO/IEC directives: requirement, prohibition,
recommendation, discouraged practice, permission and possibility respectively.
The Chinese equivalents are 应、不应、宜、不宜、可、能. A clause worded as a
definition of semantics states a requirement without repeating "shall".

## 4 Conformance

### 4.1 Implementation conformance
A conforming implementation shall:

* accept every program that is well-formed under clauses 5 to 15 and produce the
  observable behaviour defined there;
* emit a diagnostic with the normative code for every ill-formed program, in the
  language selected by `lang`, `--lang` or `LARKIN_LANG`;
* implement the bytecode ISA of `docs/ARCHITECTURE.md`, including `MAKE_CLOSURE`
  (opcode 81, 82 opcodes in total);
* provide `build`, `run`, `check`, `fmt`, `test`, `task`, `config`, `lsp`,
  `lmm`, `debug`, `lko`, `nestle`, `decompile`, `dump-tokens`, `dump-ast` and
  `new` subcommands;
* keep the compiler version in the incremental cache key, so a version bump
  invalidates cached units once.

An implementation may offer additional standard-library modules, editor support
or optimisations, provided they do not change the semantics of well-formed
programs.

### 4.2 Program conformance
A conforming program shall not rely on unspecified evaluation order, shall not
use a reserved keyword as an identifier (E1015), and shall not require implicit
numeric conversion (E3002). A strictly conforming program shall in addition use
only the constructs of clauses 5 to 15 and the normative modules of clause 18,
and shall not depend on the `native` target producing machine code.

A program that triggers a diagnostic is ill-formed for error-severity codes.
Warnings do not make a program ill-formed unless `warnings_as_errors` is set.

## 5 Lexical elements
Source files shall be UTF-8 encoded. The lexer shall suppress `NEWLINE` tokens
inside `(` and `[` and shall preserve them inside `{`, so blocks depend on line
structure while call arguments and array literals may span lines.

### 5.1 Keywords
The reserved keywords shall be: `fn`, `let`, `mut`, `if`, `else`, `while`, `for`,
`in`, `return`, `break`, `continue`, `loop`, `struct`, `enum`, `impl`, `trait`,
`match`, `import`, `export`, `as`, `from`, `true`, `false`, `nil`, `lazy`,
`try`, `except`, `finally`, `raise`, `with`, `class`, `newtype`, `type`,
`super`, `believe`, `and`, `or`, `not`, `do`, `until`, `guard`, `defer`, `is`,
`team`, `together`, `share`, `move`, `async`, `await`, `const`,
`static`, `switch`, `case`, `default`, `where`. Type keywords shall be
capitalised and case-sensitive: `Int`, `Float`, `Bool`, `Char`, `Str`, `Void`,
`Any`, `Long`, `Error`.

`repeat` shall be an ordinary identifier, not a keyword. `::<` shall not be a
token of its own: the lexer emits `::` followed by `<`.

### 5.2 Literals
Implementations shall accept decimal, hexadecimal (`0x`) and binary (`0b`)
integers with `_` separators, `LONG` literals, floats with exponents, character
literals, escaped strings, raw strings (`r"..."`), multiline strings, `\u{...}`
escapes, `true`, `false` and `nil`. `Int` arithmetic shall wrap at 64 bits;
`Int` division shall truncate toward zero and shall report R0003 on division by
zero.

```larkin
let a = 0xF + 0b10 + 1_000
let text = "escape: \n end"
let raw = r"raw\n"
```

### 5.3 Comments and whitespace
`#`, `//` and `/* */` comments shall be accepted; block comments shall nest.
`///` shall introduce a documentation comment. Whitespace shall be insignificant
except that a newline ends a statement (5.6). In the configuration DSL, `#`,
`//` and `/* */` shall also be comments.

### 5.4 Operators and punctuation
Multi-character punctuation shall be recognised by maximal munch, longest
first: `...`, `**`, `==`, `!=`, `<=`, `>=`, `&&`, `||`, `->`, `=>`, `::`, `..`,
`+=`, `-=`, `*=`, `/=`, `%=`, `<<`, `>>`, followed by single-character
operators and delimiters. Two adjacent `*` prefix operators tokenize as one
`**` and shall be desugared into two nested unary `*` operators by the parser.

### 5.5 Attributes, macros and directives
An implementation shall support `@...` attributes (`@inline`, `@test`,
`@deprecated(...)`), declarative token macros introduced by
`#![macro name(params) { ... }]` and invoked as `name!(...)`, and compiler
directives of the form `#cfg(target: "...")`. File-level macro directives shall
appear before the declarations they control. Header definitions (`#let` in
`.lk` headers and companion `.lki` files) shall provide compile-time keys with
the reserved keys `test`, `entry`, `no_std` and `lang`.

### 5.6 Optional semicolons
A newline shall terminate a statement; `;` shall be optional at end of line.
Two statements on one line shall be separated by `;` (E1009). The formatter
shall preserve every line break of the input and shall be idempotent.

## 6 Types
The type system shall be static with optional annotations, and shall reject
implicit numeric conversions (E3002). Generic functions shall be
monomorphised; `impl` blocks and methods may declare their own type parameters.

### 6.1 Primitive and composite types
Primitive types shall be `Int`, `Float`, `Bool`, `Char`, `Str`, `Void`, `Any`,
`Long` and `Error`. Composite types shall include arrays `[T]`, tuples, function
types `fn(T) -> U`, structs, enums, classes, traits, optional types `T?` and
managed pointer types `&T`. Instances of `&T` shall be created by `&x` or
`&mut x` and dereferenced by `*p`.

### 6.2 Type aliases and newtypes
`type Name = T` shall introduce an alias; `newtype Name = T` shall introduce a
distinct type whose single-value construction is a call with `call_kind`
`newtype`. An explicit cast shall be required to return to the base type.

### 6.3 Type subcategories
Type subcategories shall include `Int::Signed`, `Int::Unsigned`,
`Float::Finite`, `Float::Infinite`, `Str::Utf8`, `Str::Raw`, nested
subcategories and custom subcategories introduced by `impl Foo::Bar`. An
implicit upcast from a subcategory to its base type shall be permitted; a
downcast shall require `as` (E0711).

### 6.4 Optionals and casts
`T?` shall denote a value that can be `nil`; postfix `!` shall unwrap it. `as`
shall perform an explicit cast and `as?` a safe cast. Runtime type tests shall
use `is`, `is not`, `not is`.

### 6.5 Traits and implementations
Traits shall use static dispatch. `impl Trait for Type` shall provide a trait
implementation; `impl Type` shall provide inherent methods. Dynamic trait
objects are outside the scope of this edition (E3020); function type-parameter
bounds and `where` clauses are defined in clause 19.3 (E3030).

### 6.6 Expression orientation
Blocks, `if`, `match` and loops shall be expressions: the last expression of a
function shall be its result when no `return` is present. A `match` shall be
exhaustive (E3012).

## 7 Expressions

### 7.1 Operator precedence
Full operator precedence shall be implemented. `**` shall be right-associative
and bind tighter than unary operators. Word operators `and`, `or`, `not` shall
be equivalent to their symbolic counterparts.

### 7.2 Calls and turbofish values
Direct calls, method calls, value calls and enum-variant construction shall be
distinguished by the checker's `call_kind` annotation. `name::<T>` shall
explicitly instantiate a generic function as a first-class value; an
uninstantiated generic function value shall be E3027. `id::<Int>(x)` shall be
accepted as a call.

### 7.3 Lambdas and closures
A lambda shall be spelled `fn(params) -> T { body }`. Free locals shall be
captured by value at closure creation in an ordered capture list; the checker
shall record a synthetic lifted name `module::__lambdaN` and codegen shall emit a
lifted function with captures as leading parameters plus `MAKE_CLOSURE`.
`return`, `break` and `continue` shall stay scoped to the lambda.

### 7.4 Array, slice and tuple expressions
`[ ]` shall have three meanings — array literal, postfix indexing or
half-open slicing, and generic type arguments — disambiguated by the documented
speculative-parse algorithm in `brackets.md`. Slices shall be half-open
(`a[1..3]` keeps indices 1 and 2), while `match` range patterns shall be
inclusive. Tuple fields shall be accessible as `pair.0`, `pair.1`.

### 7.5 Control-flow expressions
`if`/`else if`/`else`, `while`, `for ... in`, `loop`, `do ... while`,
`do ... until` and `match` shall be expressions. `break` and `continue` shall be
scoped to the nearest loop; `return` shall exit the enclosing function or
lambda.

### 7.6 `together` and `share`
`together { share a; share b }` shall evaluate its share expressions and yield a
tuple of their values. `share` shall only appear inside a `together` block.

### 7.7 `async` and `await`
`async f(args)` shall admit a named function call as a task and evaluate
immediately to an `Int` task handle. The operand of `async` shall be a call to a
named function (E1002 otherwise). `await expr` shall wait for the task handle
and yield an opaque `Any` value; awaiting a value that is not an `Int` shall be
E3007.

The implementation shall be a task/future model, not stackful coroutines: the
synchronous stack VM cannot suspend and later resume a bytecode frame. While
waiting, the runtime shall continue to drive the scheduler so that other ready
tasks make progress.

### 7.8 `believe` and compile-time rewrites
A `believe` block shall rewrite a compile-time expression. `cfg("key")` shall
be folded by codegen into a compile-time constant. These rewrites shall not
change the semantics of the remaining expressions.

## 8 Statements and control flow

### 8.1 Bindings and assignment
`let` shall introduce an immutable binding, `let mut` a mutable one. Assignment
operators shall include `=`, `+=`, `-=`, `*=`, `/=`, `%=`. Destructuring
`let`/`for` bindings shall be supported for tuples and structs; `_` shall be a
wildcard in patterns, not a usable binding.

### 8.2 `guard`, `defer` and early exits
`guard cond else { ... }` shall be a statement whose `else` block shall exit
the scope. `defer` shall register LIFO cleanup that runs on every exit of its
block, including `return`, `break` and `continue`. `finally` shall run on
`return`, `break` and `continue` as well as normal completion.

### 8.3 Loops
`while`, `for ... in`, `loop`, `do ... while` and `do ... until` shall be
supported. `break` and `continue` shall be usable in every loop form. A loop
used as an expression shall yield the value produced by its body or `break`.

### 8.4 Statement termination
See 5.6. A newline inside `{` shall be a real `NEWLINE` token; the parser shall
treat it as a statement terminator.

### 8.5 Attributes on declarations
`@test` shall mark a function for `larkin test`; `@inline` and `@deprecated(...)`
shall be recognised by the checker. Unknown attributes shall be diagnosed.

## 9 Declarations and module structure

### 9.1 Functions and methods
`fn name(params) -> T { ... }` shall declare a function. Method declarations
may use `self` and `super`. A class method whose body does not reference `self`
or `super` and which is not `init` shall be static and callable as
`Class::fn(args)`; calling an instance method through the class shall be E2021.

### 9.2 Structs, enums, classes and teams
`struct`, `enum`, `class` and `team` declarations shall be supported. Class
inheritance shall use `class Derived(Base)`. Enum variants may carry payloads.
A `team` shall group functions whose sibling calls resolve before module
functions.

### 9.3 Imports and exports
Five import forms shall be supported, with `::` and `.` path equivalence.
`export` shall mark a declaration as part of a module's interface. Directory
modules shall be `mod.lk` files. Import cycles shall be reported with the full
chain (E0501); missing modules shall be E0502; removed exports shall be E0503.

### 9.4 Module-level bindings and `lazy`
Module-level `let` and `mut` globals shall be shared between threads. `lazy fn`,
`lazy let`, `lazy mut` and `lazy import` shall use a VM one-shot state machine
with thread-safe first-access semantics; cycles shall be E0801.

### 9.5 Scripts and entry points
A `.lks` script shall execute top-down inside a synthetic `__script` function
and shall not require `fn main` or a project file. A project entry shall be
`src/main.lk` by default; `fn main(argv: [Str])` shall receive program
arguments.

### 9.6 Header definitions
`#let` keys and companion `.lki` files shall be merged into the project model.
Reserved keys shall be `test`, `entry`, `no_std`, `lang`; custom keys shall be
queryable by `cfg("config::key")`. Violations shall use E07xx/W07xx codes.

## 10 Patterns and matching
Patterns shall include literals, inclusive ranges, bindings, guards,
wildcards, tuples, enum variants and `nil`. Exhaustiveness shall be checked
(E3012). A guard (`if expr`) shall be checked after the pattern binds and shall
be of type `Bool`. Match arms shall be evaluated in source order; the first
matching arm shall determine the value.

## 11 Generics and monomorphisation
Generic functions, structs, enums, traits and `impl` blocks shall be
monomorphised. Generic functions shall be compiled once as templates named
`module::fn`; the linker shall clone a template for every concrete
instantiation `module::fn$Int` requested by any unit. `fn` constants shall count
as call sites for template instantiation. Explicit (`identity[Int](7)`) and
inferred (`identity(8)`) type arguments shall both be supported. A generic
function calling another generic function shall dispatch to the callee's
template when the type argument is itself a type parameter.

## 12 Errors, exceptions and cleanup
`try`/`except`/`finally`/`raise` shall be supported. `CustomError(E|W|R, code,
message)` shall construct an error value; an uncaught `W` error shall print a
warning and continue, an `E` error shall be catchable, and an `R` error shall
be a runtime failure. `with expr as name { ... }` shall desugar to
`try`/`finally` so that `exit` also runs while unwinding; `enter` shall provide
the bound value. Error-kind literals shall use `E`, `W`, `R`.

## 13 Memory model and ownership
Memory shall be VM-managed. Managed memory blocks shall be allocated with
`mem_alloc`, read with `mem_read`, written with `mem_write`, measured with
`mem_len` and freed with `mem_free`; use after free shall be R0011. Raw
pointers and manual memory management shall be outside scope.

`&x` shall be a shared borrow and `&mut x` a mutable borrow; both shall produce
`&T` managed-pointer values with unchanged VM semantics. A mutable borrow shall
be exclusive. Active borrows shall be released by the checker at the closing
brace of their block, so lifetimes are inferred from checker scopes without
annotation syntax. Conflicts shall be E4001 (second `&mut`), E4002 (`&` of a
mutably borrowed value), E4003 (use of the original name while borrowed), E4004
(a borrow escaping the owning function) and E4005 (`&mut` of an immutable
binding).

`move x` shall transfer ownership of a binding; reads, writes, borrows and
second moves of the original name shall be E4006 until a new `let` rebinds it.
Move/borrow state shall be isolated per function and per lambda body; lambda
captures shall count as uses of the outer binding. `move` shall compile to its
operand, so VM value semantics are unchanged.

## 14 Concurrency model
The VM shall be a synchronous recursive stack machine. Execution state (call
stacks and locals) shall be per thread; globals and lazy cells shall be shared
under locks. Worker threads shall be daemon threads; `join` shall be used to
surface failures as R0017.

### 14.1 Threads and synchronisation
An implementation shall provide `spawn(function, args)`, `Thread.join`,
`join_timeout`, `is_alive`, `detach` and `result`, plus `count`, `current_id`,
`sleep`, `yield`, thread-local `tls_set`/`tls_get`, mutexes (`lock`, `try_lock`,
`unlock`, `with_lock`), bounded or unbounded channels (`send`, `recv`,
`try_recv`, `close`, `size`) and atomic integers (`load`, `store`, `add`).
`recv` and `try_recv` shall return `nil` when the channel is closed or no
message arrived. `with_lock` shall release the lock even when the body raises.

### 14.2 Task-based asynchronous execution
See 7.7. The runtime shall admit each task as a task control block with a
priority and a time quantum, and the scheduler's grant shall authorise the
worker to start. `await` and `run` shall tick the scheduler. The `std::future`
module shall provide `wait`, `poll`, `run`, `sleep`, `all`, `race`, `cancel`,
`count`, `pending` and `stats`.

### 14.3 Deterministic scheduler
The `std::sched` module shall be pure state: no OS threads, no clocks and no
I/O. A scheduler shall own tasks identified by integer pids, each with a static
priority, a time quantum in ticks and a state in `READY = 0`, `RUNNING = 1`,
`BLOCKED = 2`, `DONE = 3`. `tick` shall consume one tick of the running task;
on quantum expiry the task shall return to `READY` and the highest-priority
`READY` task shall be selected, with round-robin within a priority group.
`grant` shall mark the selected task `RUNNING` and return its pid (or `-1` when
idle). All operations shall be guarded so that a FakeOS kernel and Larkin worker
threads may tick the same scheduler concurrently.

### 14.4 Task isolation from explicitly created schedulers
The scheduler used by `std::future` shall be a reserved default scheduler
handle; `std::sched::create` shall return an independent handle. A conforming
implementation shall ensure that the two do not share a run queue, so that a
FakeOS kernel driven by explicit ticks cannot starve asynchronous tasks.

## 15 Configuration DSL
A project may use `project.yml` or the Larkin configuration DSL. The same
declarative language shall be used by `*.config.lk`, `*.lkc`, `*.lkconfig` and
`.config.lks`. Project discovery shall search `*.config.lk` first, then
`project.yml`, then `.config.lks`, then `*.lkc`/`*.lkconfig` in name order.
A conforming implementation may treat `project.yml` as a generated
compatibility view of `*.config.lk`.

The DSL shall accept `key = value` or `key: value`, `section { ... }`,
`task <name> = "command"`, `task <name> { ... }`, `task { ... }` and an
optional `config { ... }` wrapper. Values shall be quoted strings, integers,
floats, `true`/`false`/`nil` and arrays; `;` and `,` separators shall be
optional. The parser shall accept literals only: a configuration file shall
never execute Larkin code or shell commands; commands shall run only through
`larkin task`.

The result shall be a dictionary in the shape of `project.yml`, so the existing
configuration validator supplies defaults, type checks and E060x/W0601
diagnostics. DSL syntax errors shall use E0603. `larkin config` shall provide
`--check`, `--json` and `--emit`.

## 16 Diagnostics and incremental compilation
Diagnostics shall carry a code, source excerpt with a coloured caret, an
explanation, an actionable help text, jump hints to related locations and, for
runtime errors, a call stack. `NO_COLOR`, `--color` and `--lang` shall be
honoured. The message catalogue shall contain 155 codes; DSL syntax errors and
configuration errors shall reuse existing codes rather than add new ones.

Incremental compilation shall key each unit by module, compiler version,
optimisation level, debug info, target, target triple, source hash and the
interface hashes of direct dependencies. The cache shall use an inter-process
lock with stale-lock recovery, tolerate corruption and report hits/misses with
`--verbose`. The formatter and the `project.yml` task block shall be
configuration-only and shall not touch the compiler or the cache.

## 17 VirtualASM interface
VirtualASM shall be an embedded virtual assembly language with 39 instruction
mnemonics including `HLT` and `CALL_LK`, 16 registers `r0`..`r15`, a
65536-word memory, labels, interrupts with a vector table at `0x100`–`0x1FF`,
privileged mode and `VASM2xx` diagnostics. Mnemonics and registers shall be
case-insensitive; labels shall be case-sensitive.

`CALL_LK` shall call a registered Larkin symbol synchronously with no
arguments; only an exact Python `int` return value shall be written to `r0`.
`vas::export` shall publish a Larkin function under a symbol name. A FakeOS
kernel may use `std::sched` as its tick-driven scheduler (14.3); `CALL_LK`
callbacks shall never be handed the Larkin parser.

## 18 Standard library (normative module set)
A conforming implementation shall provide the following modules: `std::io`,
`std::os`, `std::sys`, `std::json`, `std::yml`, `std::base64`, `std::ast`,
`std::network`, `std::crawler`, `std::py`, `std::time`, `std::random`,
`std::path`, `std::hash`, `std::isyu`, `std::thread`, `std::future` and
`std::sched`.

`std::network` shall provide an HTTP client (all common verbs, timeout wrappers,
binary responses, URL escaping and query helpers, DNS resolution) plus raw TCP
clients/servers, peer/local addresses, non-blocking polls and UDP datagrams.
`std::yml` shall provide YAML subset values. `std::sys::version()` shall return
the edition string `0.2.5`.

The `examples/network-all` project shall be a normative conformance test: it
shall start its own loopback servers and exercise every public network API
against them without external network access. `examples/syntax-all` shall be a
normative syntax conformance test covering the constructs of clauses 5 to 15.

## 19 Pre-release language extensions (0.2.5-PreRelease1)
19.1 **String interpolation.** A `$"..."` string may contain `{expr}`
interpolations; each expression shall be converted with `str` and concatenated
with the literal parts. Literal braces may be nested; an unmatched `{` is a
syntax error (`E1007`).

19.2 **Default arguments.** A parameter may carry `= expr`. When a call omits
trailing arguments, the checker shall append copies of the default expressions
before arity and type checking. Defaults shall be compile-time constant
expressions (literals and unary operators on literals); a non-constant default
shall be `E3031`. The constant value shall be stored in the module interface so
an importing module can supply the omitted argument. Parameters without
defaults shall precede those with defaults.

19.3 **Trait bounds.** A function's type-parameter list may declare
`[T: Show + Eq]` and a `where` clause may add further bounds before the body.
On instantiation the checker shall substitute the actual type arguments and
verify an `impl Trait for Type` block exists for each bound; a missing
implementation shall be `E3030`. Monomorphisation and the `FnSig` interface are
unchanged. Bounds on associated types are parsed and exported but not checked.

19.4 **Storage durations.** `const NAME: T = literal` is a compile-time
constant; a non-constant initializer shall be `E3031` (the same code applies
to default argument values). `static NAME: T = expr`
and `static mut NAME: T = expr` have static storage duration; assigning through
the plain name of a `static mut` shall be `E3032` and requires a `&mut` borrow
and a pointer write instead.

19.5 **`switch` expressions.** `switch subject { case v: body ... default: body }`
shall desugar to `match` arms (one arm per `case` value, `default` to a
wildcard arm). Exhaustiveness, typing and code generation are those of `match`.

19.6 **Typed empty arrays.** `[T]()` shall construct an empty array whose
element type is `T`, reusing the generic type-argument syntax; `let xs = []`
without context remains `E3023`. Delayed inference from a later `push` shall
not be performed.

19.7 **Reserved words.** `const`, `static`, `switch`, `case`, `default` and
`where` are reserved keywords (clause 5.1) and shall be reflected in the
editor syntax, completion and hover assets.

## 20 Contracts and instant programming (0.2.5-PreRelease2)
20.1 **Declarative contracts.** A function signature may carry `pre { cond }`
and `post { cond }` clauses before its body. Preconditions shall be checked on
entry; postconditions shall be checked on normal exit and on every `return`,
with `result` denoting the returned value. A `contract_assert cond` statement
shall check an invariant inside a body. Conditions shall be `Bool`
expressions; a clause containing a declaration shall be `E3034`.

20.2 **Contract levels.** The level shall be `ignore`, `observe` or `enforce`
(default `enforce`), selected by `--contract-level` or
`LARKIN_CONTRACT_LEVEL`. `ignore` shall emit no assertion bytecode;
`observe` shall record violations without terminating execution; `enforce`
shall raise `R0018` on a false condition. The level shall be part of the
incremental cache key (clause 16).

20.3 **Prefix increment and decrement.** `++e` / `--e` shall desugar to
`e = e + 1` / `e = e - 1`; `e` shall be an assignable place (local, index or
field), otherwise `E3033`. The postfix form shall not be provided. Assignment
to an immutable binding remains `E2005`.

20.4 **Conditional expansion.** In statement position `[cond] stmt` and
`[cond] { ... }` shall desugar to an `if` expression without an `else`
branch; `cond` shall use the condition grammar of clause 7. This is the fifth
meaning of `[ ]` in the speculative disambiguation of clause 5.4.

20.5 **Implicit `for` bindings.** `for name in iterable` shall bind `name` as
an immutable block-scoped binding whose type is the element type of the
iterable; `for mut name in ...` shall bind it mutably. `while` shall not
declare bindings. No language-level built-in mutable global `i` shall exist.
`_` shall be a repeatable ignore placeholder in destructuring, parameters and
loops.

20.6 **Instant-programming environment.** `larkin repl` shall compile and
execute submissions through the normal pipeline on a persistent virtual
machine, keep declarations visible, echo trailing expressions, continue
incomplete input and recover from a failing line without ending the session.

20.7 **Context keywords and non-goals.** `contract_assert` is a reserved
keyword (clause 5.1); `pre` and `post` are context keywords recognised on a
function signature only, so that ordinary identifiers such as
`export fn post(...)` remain valid. All three shall appear in the editor
assets.
Static reflection, `std::simd`, sender/receiver concurrency, profiles,
`dyn Trait`, C-style three-clause `for`, `unsafe` and a native/LLVM backend
are outside the scope of this edition; route A remains in force for 0.2.5
(see Annex C for the declared post-0.2.5 route change).

## Annex A (normative) Grammar summary
```text
file        := item*
item        := decl | import | export
decl        := fn | let | mut | struct | enum | impl | trait | class
             | team | type | newtype | lazy | "macro" | "cfg"
expr        := literal | IDENT | unary | binary | call | lambda
             | asyncExpr | awaitExpr | moveExpr | togetherExpr
             | ifExpr | matchExpr | loopExpr | block | array | tuple | slice
asyncExpr   := "async" call
awaitExpr   := "await" expr
moveExpr    := "move" expr
togetherExpr:= "together" "{" share* "}"
configFile  := configItem*
configItem  := "config" "{" configItem* "}"
             | IDENT ( "=" | ":" ) configValue
             | IDENT "{" configItem* "}"
             | "task" IDENT ( ( "=" | ":" ) configValue | "{" configItem* "}" )
             | "task" "{" configItem* "}"
configValue := STRING | NUMBER | "true" | "false" | "nil"
             | "[" [ configValue ( "," configValue )* ] "]"
             | "{" [ IDENT ( "=" | ":" ) configValue ( "," ... )* ] "}"
```

The grammar above is a summary. The parser's speculative disambiguation for
`[ ]`, `::<`, `**` and optional semicolons is normative as described in 5.4,
5.6, 7.2 and 7.4.

## Annex B (normative) Diagnostic code ranges
```text
E01xx  lexer and parser errors       E02xx  control-flow and error-kind errors
E03xx  type and call errors          E05xx  import and module errors
E06xx  project configuration errors  E07xx  header definition errors
E08xx  lazy initialisation errors    E10xx  syntax errors (E1015 keywords)
E20xx  v0.2.3 / v0.2.4 additions    E30xx  type-system and generics
E40xx  borrow checker and ownership  W0xxx  warnings
R00xx  runtime errors                VASM2xx  VirtualASM machine errors
```

The catalogue shall contain exactly 155 codes. New syntax shall reuse existing
ranges (`E1002` for a malformed `async`, `E3007` for awaiting a non-`Int`,
`E0603` for DSL syntax, `R0017` for concurrency failures); this edition adds
exactly three codes: `E3033`, `E3034` and `R0018` (clause 20).

## Annex C (informative) Edition mapping
```text
0.2         base language, try/except, classes, pointers, macros, stdlib
0.2.1       believe block, source-level debugger
0.2.2       input, std::py, LKO/Nestle/FlowerLarkin, .lks, ISYU, std::thread
0.2.3       word operators, do/until, guard, defer, is/as?, destructuring
0.2.4       LSP project awareness, lmm, teams, VirtualASM, lambdas, borrow checker
0.2.4-fix1  editor completion and highlighting maintenance
0.2.5-S1    cross-module LSP, std::yml, network extension, config DSL
0.2.5-S2    threads, async/await, std::sched, conformance examples, this spec
0.2.5-S3    LARKIN_ROOT/PROJECT, larkin doc, std::zip
0.2.5-S4    VSCode extension and TextMate highlighting
0.2.5-PR1   interpolation, defaults, bounds, const/static, switch, [Int]()
0.2.5-PR2   contracts, ++/--, [X] stmt, implicit for, _, larkin repl
0.2.5       formal release; PR1 and PR2 consolidated, route change declared
```

Version strings shall be `0.2.5` in `larkin/__init__.py`,
`larkin/project.py`, `stdlib/std/sys.lk` and the documentation, with PEP 440
form `0.2.5` in `pyproject.toml`.

## Annex D (informative) Relationship to the guides
This specification is a standards-style rewrite of the documentation set. The
guides remain the recommended reading order for learning the language:
`getting-started.md`, `language-reference.md`, `type-system.md`, `generics.md`,
`brackets.md`, `modules.md`, then `cli.md`, `project-config.md`,
`incremental-build.md` and `stdlib.md`. Version notes under `version/` record
the history; `docs/ARCHITECTURE.md` records the compiler internals.

Where a clause here cites a diagnostic code, `error-codes.md` gives the trigger
and fix text; `messages/*.yml` remains the normative wording. The conformance
examples `examples/syntax-all` and `examples/network-all` are executable
companions to clauses 5 to 15 and clause 18 respectively.

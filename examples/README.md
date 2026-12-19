# Larkin examples

Every directory in this folder is a **self-contained Larkin project**: it has
its own `project.yml`, its sources under `src/`, and an `expected.txt` holding
the exact stdout the program must produce. The examples are exercised by
`tests/run_examples.py` and are part of the CI conformance run.

All examples are deterministic (including the self-hosted servers in
`network-all/`) and print only `Int`, `Bool` and `Str` values
(no float formatting surprises, no timestamps, no environment lookups).

## Running one example

From the repository root:

```bash
./bin/larkin run   examples/basics --verbose
./bin/larkin build examples/basics            # writes examples/basics/build/basics
./bin/larkin check examples/basics
./bin/larkin fmt   examples/basics --check
```

`run` compiles the project and executes `fn main`; program output goes to stdout,
diagnostics to stderr. Exit code `0` means success.

## The examples

| Example | What it demonstrates |
|---|---|
| `syntax-all/` | 0.2.5-Snapshot2 full-language syntax conformance: every construct from literals and operators to `async`/`await`, borrows and the scheduler. |
| `network-all/` | 0.2.5-Snapshot2 network conformance: starts its own loopback HTTP/TCP/UDP servers and exercises every `std::network` API. |
| `hello/` | The canonical first program: `print` and `println`. |
| `basics/` | Arithmetic, precedence, wrapping `Int` maths, bitwise operators, comparisons, boolean logic, `as` casts and builtin conversions. |
| `control-flow/` | `if`/`else if`/`else` as expressions, `while`, `for` over arrays / `Str` / ranges, `loop` with `break`/`continue`, and `match` with an inclusive range pattern. |
| `functions/` | Function declarations, recursion, last-expression returns, function types (`fn(Int) -> Int`), passing functions as values, and tuple destructuring with `match`. |
| `brackets/` | The three meanings of `[ ]`: array literals and array types, postfix indexing and **half-open** slicing (`a[1..3]` = elements 1,2), and generic type arguments (`identity[Int](5)`). |
| `strings/` | Escapes, raw strings (`r"...":` no escape processing), multi-line strings, `Char` indexing (a Char prints as its code point), `len`, half-open `Str` slicing and `\u{...}` escapes. |
| `structs-enums/` | Structs, nested structs, inherent `impl` methods, field mutation through `mut`, enums with payloads, exhaustive `match`, range patterns and guards. |
| `generics/` | Generic functions, structs and enums, monomorphised instantiations, explicit (`identity[Int](7)`) and inferred (`identity(8)`) type arguments. |
| `modules/` | A multi-file project: `src/util/math.lk` and `src/util/text.lk` with `export`, imported as a module, an aliased module, a single aliased item, and a named `import { ... } from ...` list. |
| `believe/` | The v0.2.1 `believe` block: a compile-time expression rewrite. |
| `python-bridge/` | v0.2.2 `std::py`: call Python `math`/`json` from Larkin. |
| `stdlib-extras/` | v0.2.2 `std::ast`, `std::path` and `std::hash` extensions. |
| `isyu/` | ISYU: run another Larkin/.lks script from Larkin (`std::isyu`). |
| `optionals-traits/` | Optional types (`T?`, `nil`, postfix `!`), exhaustive matching over optionals, and traits with `impl Trait for Type` and static dispatch. |

## Conventions used by the examples

* `Int` division truncates toward zero (`-7 / 2 == -3`) and `Int` arithmetic
  wraps at 64 bits; `Int` division by zero is a runtime error (`R0003`).
* Slices are **half-open** (`a[1..3]` keeps indices 1 and 2), while `match`
  range patterns are **inclusive** (`1..9` matches `9`).
* `Char` values are `Int` code points at runtime, so printing a `Char` prints
  its numeric code point. The examples compare or cast them explicitly.
* There are no implicit numeric conversions: use `as` or the `int`/`float`
  builtins.

## Adding a new example

Create `examples/<name>/project.yml` (copy an existing one and change `name` and
`output`), add `src/main.lk`, then add `expected.txt` with the exact stdout.
Run `python3 tests/run_examples.py` from the repository root to verify it.

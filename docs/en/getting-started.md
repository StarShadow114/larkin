# Getting Started

This chapter takes you from a fresh checkout of the Larkin repository to a
running program, and introduces the project layout and the commands you will
use every day.

## 1. Requirements

* **Python 3.12 or newer.** The compiler and the virtual machine are written in
  pure Python using only the standard library, so there is nothing to install
  and no third-party dependency to audit.
* A POSIX-like shell. Linux, macOS and WSL work; on Windows, use WSL because the
  launcher is a shell script.
* No build system, no C toolchain, no external package manager. A checkout is a
  working compiler.

## 2. Install and check the checkout

Larkin is distributed as a source checkout. The launcher script at the
repository root runs the compiler:

```sh
git clone <repository-url> larkin
cd larkin
./larkin --help
```

Expected shape of `--help` output:

```text
Larkin compiler 0.1.0

usage: larkin <command> [options]

commands:
  build   compile a project
  run     compile and execute a project
  check   type-check without producing output
  fmt     format source files
  test    run @test functions
  new     create a new project
  dump-tokens, dump-ast   debugging helpers

  larkin --version | --help
```

You can also run the compiler as a module:

```sh
python3 -m larkin --help
```

## 3. Your first program

Create a project directory with one source file:

```sh
./larkin new hello
cd hello
```

`larkin new` writes this layout:

```text
hello/
  project.yml
  src/main.lk
```

`project.yml`:

```yaml
name: hello
version: 0.1.0
description: ""
lang: en
entry: src/main.lk
output: build/hello
compiler:
  optimization: 2
  debug_info: true
  warnings_as_errors: false
  target: vm
incremental:
  enabled: true
  cache_dir: .larkin-cache
  lock_timeout_ms: 5000
format:
  indent: 4
  max_width: 100
  trailing_comma: true
test:
  dir: tests
  pattern: "*_test.lk"
```

Empty collections (`authors`, `dependencies`) can be written either by omitting
the field or with a single-line flow collection: the YAML subset parser supports
`[]` and `{}` on one line. Multi-line flow collections are not supported, so the
block style shown above is used for nested mappings.

`src/main.lk`:

```larkin
fn main() -> Void {
    println("Hello, Larkin!")
}
```

Run it:

```sh
../larkin run
```

```text
Hello, Larkin!
```

Run it from inside the repository instead of from `hello/` by passing the
project path:

```sh
./larkin run hello
```

## 4. The shape of a Larkin program

A program is a set of modules, and one module is one `.lk` file. The `entry`
field in `project.yml` names the root module, and that module must define:

```larkin
fn main() -> Void {
    // program starts here
}
```

Everything else is ordinary declarations: functions, structs, enums, traits,
`impl` blocks and imports. Top-level declarations are order-independent, so a
function may call another function declared later in the same file.

## 5. A slightly larger example

```larkin
struct Point {
    x: Int,
    y: Int,
}

impl Point {
    fn manhattan(self) -> Int {
        abs(self.x) + abs(self.y)
    }
}

fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

fn main() -> Void {
    let p = Point { x: 3, y: -4 }
    println("distance = " + str(p.manhattan()))
}
```

## 6. Project layout

```text
my-project/
  project.yml        project configuration (required)
  src/main.lk        entry module (path set by `entry`)
  src/util/math.lk   module util::math
  src/util/str.lk    module util::str
  tests/…            test sources, see the `test` section of project.yml
  build/…            compiler output (created by `build`)
  .larkin-cache/     incremental compilation cache (created by builds)
```

Rules that matter:

* The **source root** is the directory containing the entry file. Module paths
  are relative to it.
* `src/main.lk` is the module `main`. `src/util/math.lk` is the module
  `util::math`.
* Output and cache directories are configurable; both default to paths below
  the project root.

## 7. The everyday commands

```sh
../larkin fmt --check     # would formatting change anything?
../larkin fmt --write     # format in place
../larkin check           # parse + type-check, no output files
../larkin test            # run every @test function
../larkin build           # compile to build/<name> (a VM bundle by default)
../larkin run             # compile and execute
```

`build` and `run` reuse the incremental cache in `.larkin-cache/`. The first
build is a full build; later builds only recompile units whose sources or whose
dependencies' public interfaces changed.

## 8. The `vm` and `native` targets

`compiler.target` (or `--target`) selects the output format:

* `vm` — the default. The output is a bundle of bytecode and interface data that
  the bundled virtual machine executes, which is what `larkin run` uses.
* `native` — a **self-contained executable Python zipapp** with a shebang. The
  archive embeds the Larkin virtual machine and the compiled bytecode, so it can
  be copied to another machine and executed directly without the compiler or the
  source files.

```sh
../larkin build --target native
./build/hello
```

The `native` target is honest about route A: it contains **bytecode plus an
embedded VM**, not machine code. It still requires a Python 3.12+ interpreter on
the machine that runs it. There is no native code generator and no linker.

## 9. Choosing the diagnostic language

Diagnostics are available in English and Chinese. The language is resolved in
this order:

1. `--lang` on the command line,
2. `lang:` in `project.yml`,
3. the `LARKIN_LANG` environment variable,
4. the system locale (`LC_ALL`, `LC_MESSAGES`, `LANG`),
5. English.

```sh
../larkin check --lang zh
LARKIN_LANG=zh ../larkin run
```

See [diagnostics.md](diagnostics.md) for the full rendering rules.

## 10. Where to go next

* [language-reference.md](language-reference.md) — the complete syntax.
* [type-system.md](type-system.md) — types, inference and conversions.
* [brackets.md](brackets.md) — the three meanings of `[ ]`.
* [error-codes.md](error-codes.md) — every diagnostic code with an example.

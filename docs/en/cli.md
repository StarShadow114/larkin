# Command-Line Interface

The `larkin` launcher is a thin wrapper around `python3 -m larkin`. Every
subcommand accepts a project path, and the process always ends with one of the
documented exit codes.

## 1. Synopsis

```text
larkin <command> [arguments] [options]

commands:
  build [PATH] [--verbose] [--release] [--target vm|native|elf]
  run   [PATH] [--target vm|native|elf]
  check [PATH] [--verbose]
  fmt   [PATH] [--check] [--write]
  test  [PATH]
  task  [NAME] [--list] [ARGS...]
  new   NAME
  dump-tokens FILE
  dump-ast    FILE
  debug [PATH]
  lko   [PATH] [--output PATH] [--stdout]
  nestle [PATH] [--output PATH] [--key KEY]
  decompile [FILE] [--output PATH] [--asm]
  lsp
  lmm   <command> [arguments] [options]

  larkin --version
  larkin --help
```

`PATH` defaults to `.` and means either:

* a **project root** — a directory containing `project.yml`, or
* a **`.lk` file** — treated as the entry file; its directory becomes the source
  root and module paths are resolved relative to it.

## 2. Common options

| Option | Values | Meaning |
|---|---|---|
| `--lang` | `en`, `zh` | Diagnostic language. Overrides `project.yml`, `LARKIN_LANG` and the locale. |
| `--color` | `auto`, `always`, `never` | ANSI colour policy for diagnostics and the `debug` UI. `auto` is the default and colourises only on a TTY; `NO_COLOR` and `TERM=dumb` disable it. |
| `--verbose` | flag | Extra progress information (cache hits/misses for `build` and `check`). |
| `--contract-level` | `ignore`, `observe`, `enforce` | Contract checking level (0.2.5-PreRelease2); defaults to `enforce`. Also readable as `LARKIN_CONTRACT_LEVEL`. |
| `--help` | flag | Usage summary. |
| `--version` | flag | Compiler version, printed as `larkin <version>` (currently `larkin 0.2.5`). |

`--lang` is resolved first, then `lang:` in `project.yml`, then `LARKIN_LANG`,
then the locale, then English. An unsupported `--lang` value is a usage error
(exit code 2); an unsupported `lang:` in `project.yml` is the configuration
error E0603.

If `project.yml` declares third-party packages under `packages:`, `build`,
`run`, `check`, `test`, `debug`, `lko` and `nestle` ensure them through `lmm`
before compiling: missing or wrong-version packages are downloaded and installed
automatically, while packages already installed with the required version and
checksum need no network access. Failures are reported as `E1201`–`E1206`; see
section 14 and [lmm.md](lmm.md).

## 3. `larkin build`

```sh
larkin build [PATH] [--verbose] [--release] [--target vm|native|elf] [--emit-lko PATH]
```

Compiles the project and writes the output named by `output` in `project.yml`.

* `--target vm` (default) — a bytecode bundle executed by the virtual machine.
* `--target native` — a self-contained executable Python zipapp: it embeds the
  VM and the compiled bytecode, has a shebang and can be run directly. It is
  **not machine code** and still needs Python 3.12+ on the target machine. The
  executable bakes the project's `lang:` into the artefact so runtime error
  messages use the same language; at run time, `LARKIN_LANG` overrides it and
  `NO_COLOR` disables ANSI colour.
* `--target elf` — a real ELF launcher that embeds the same zipapp payload and
  executes the system `python3`; building it needs `cc`/`gcc` on `PATH`, and
  running it needs `python3`. It still runs bytecode on the VM, **not** machine
  code.
* `--release` — request an optimised build for distribution. The exact
  optimisation level is compiler-defined; debug information is not needed by a
  release artefact.
* `--emit-lko PATH` — additionally write the linked program as a hexadecimal
  `.lko` bytecode file (see section 10).
* `--verbose` — print one line per compilation unit, for example:

```text
[miss] main      (source changed)
[hit ] util::math
[hit ] util::str
wrote build/hello
```

The `[hit ]` / `[miss]` lines are the incremental cache report; see
[incremental-build.md](incremental-build.md).

`build` does not execute the program. Use `run` for that.

## 4. `larkin run`

```sh
larkin run [PATH]
larkin run [PATH] [--lang en|zh]
larkin run [PATH] [--target vm|native|elf]
```

Compiles the project (using the incremental cache) and immediately executes it
in the VM. `--target` accepts `vm`, `native` or `elf` as for `build`. When
`PATH` is an `.lko` file, or starts with the `LKO1` magic, the already-linked
bytecode is executed directly without compiling (see section 10).

A `.lks` file is a standalone script: it runs top-down and needs neither
`fn main` nor `project.yml`. A `.lk` file still must define `main` (**E2016**).

`main` may take either no parameters or one `[Str]` parameter. Everything after
`--` is forwarded to that parameter (and is also available through
`std::sys::args()`):

```sh
larkin run app.lk -- one two
```

```larkin
fn main(argv: [Str]) -> Void {
    println(str(len(argv)))   // 2
    println(argv[0])          // one
}
```

`run` exits with the program's result: `0` on success, `1` on a compile error or
a runtime error. A runtime error prints the diagnostic (for example `R0001`)
plus a full stack trace with function names and source locations.

```text
error[R0001]: Unwrapped `nil` optional
  --> src/main.lk:7:19
   |
 7 |     let value = maybe!
   |                   ^~~~
   |
  = explanation:
    ...
stack trace:
  0  main::main at src/main.lk:7:19
```

## 5. `larkin check`

```sh
larkin check [PATH] [--verbose]
```

Runs the full front end — lexing, parsing, module discovery, name resolution,
type checking — but stops before bytecode generation. Nothing is written to disk
except cache entries. This is the fastest way to validate a change and it is what
an editor integration should call.

Exit code `1` means at least one error was reported. Warnings alone do not fail
`check` unless `compiler.warnings_as_errors` is enabled.

## 6. `larkin fmt`

```sh
larkin fmt [PATH] [--check] [--write]
```

Formats source files with the project's formatting rules (4-space indent by
default, configurable under `format:` in `project.yml`).

* Without flags, the formatted result for a single `.lk` file is written to
  standard output.
* `--write` rewrites the files in place.
* `--check` writes nothing; it exits with `1` if any file would change. Use it in
  CI.

The formatter is token/line preserving: comments and intentional blank lines
survive, and only whitespace and optional trailing commas are normalised.
`fmt --check` exiting `1` is not a compile error; it means "formatting differs".

## 7. `larkin test`

```sh
larkin test [PATH]
```

Discovers test modules under `test.dir` (default `tests/`) matching `test.pattern`
(default `*_test.lk`), collects functions annotated with `@test`, and runs them
in the VM.

```larkin
@test
fn addition_works() -> Void {
    assert(add(2, 2) == 4, "2 + 2 must be 4")
}
```

A test fails when it returns a runtime error or when an `assert` fails. The
process exits `1` if any test failed, `0` otherwise. Tests are ordinary functions
with no parameters and return type `Void`; the runner reports each test by name.

## 8. `larkin new`

```sh
larkin new NAME
```

Creates a project directory `NAME` containing `project.yml` and `src/main.lk`
with a minimal `main`. It refuses to overwrite an existing directory. Nothing is
compiled.

## 9. `larkin dump-tokens` and `larkin dump-ast`

```sh
larkin dump-tokens FILE
larkin dump-ast FILE
```

Debugging aids. `dump-tokens` prints the lexer output — token kind, exact source
text, decoded literal value when applicable, and source location — one token per
line. `dump-ast` prints the parsed syntax tree for one file. Both accept a single
`.lk` file, not a project.

These commands are for compiler development and are not part of the stable
user-facing API, but their output is useful when reporting a parser bug.

## 10. LKO, Nestle and FlowerLarkin

```sh
larkin lko [PATH] [-o OUT] [--stdout]
larkin nestle [PATH] [-o OUT] [--key KEY] [--no-strip-debug] [--no-mangle] [--no-junk]
larkin decompile FILE [-o OUT] [--asm] [--no-restore-names]
larkin flowerlarkin FILE     # alias of decompile
```

* `lko` compiles a project (or one `.lk` file) and writes a textual,
  hexadecimal `.lko` bytecode container. Without `-o`, the output is
  `<name>.lko` next to the source/project. `--stdout` writes the container to
  standard output.
* `nestle` writes an obfuscated container: debug info stripped, function names
  mangled and the payload encrypted. It is deterrence, not security.
`nestle` reads its rules from the target project's `nestle:` section; `--key`, `--[no-]strip-debug`, `--[no-]mangle`, `--[no-]junk` and `--[no-]encrypt` override individual fields.
* `decompile` (FlowerLarkin) reconstructs pseudo-source from an `.lko` file.
  `--asm` prints the exact bytecode listing instead; `--no-restore-names` keeps
  Nestle-mangled names.
* `larkin run FILE.lko` and `larkin debug FILE.lko` execute/debug bytecode
  directly. Checksums reject corrupted containers.

See [v0.2.2](version/v0.2.2.md) for the format, commands and limitations.

## 11. Exit codes

| Code | Meaning |
|---|---|
| `0` | Success. For `run`, the program finished without a runtime error. |
| `1` | Compile error, runtime error, `fmt --check` found differences, or a test failed. |
| `2` | Usage error: unknown subcommand or flag, missing required argument, unsupported `--lang` value, unreadable path. |
| `3` | Internal compiler error (a bug in Larkin itself). The message asks you to report it. |

A configuration error such as a missing `project.yml` (E0601), an invalid config
value (E0603) or a missing entry file (E0604) is reported as a diagnostic and
uses exit code `1`: the command line was well-formed, the project was not.

## 12. Environment variables

| Variable | Effect |
|---|---|
| `LARKIN_LANG` | Diagnostic language, used when `--lang` and `project.yml` do not decide it. |
| `LARKIN_MESSAGES_DIR` | Alternate directory containing `en.yml` and `zh.yml` (used by tests and packaging). |
| `LARKIN_ROOT` | Root of the Larkin toolchain checkout (0.2.5-Snapshot3). `bin/larkin` and `bin/lmm` use it instead of a fixed `~/codes/larkin` path; falls back to the launcher's own directory. `larkin doc` uses it to find the bundled `docs/` tree. |
| `LARKIN_PROJECT` | Root of the user project (or a config file). Replaces the implicit `.` default of `path` for project-oriented subcommands, so `larkin check`, `config`, `task`, `doc`, ... work from any working directory. An explicit `path` argument always wins. |
| `LARKIN_CONTRACT_LEVEL` | Contract level used when `--contract-level` is absent (0.2.5-PreRelease2); participates in the incremental cache key. |
| `NO_COLOR` | If set to any value (including the empty string), ANSI colour is disabled even on a TTY. |
| `TERM` | `TERM=dumb` disables colour in `auto` mode. |
| `LC_ALL`, `LC_MESSAGES`, `LANG` | Locale used as the last language signal before falling back to English. |

## 13. Typical session

```sh
larkin new demo
cd demo
../larkin fmt --write
../larkin check --verbose
../larkin test
../larkin run
../larkin build --target native
./build/demo
```

## 14. `larkin lmm` and the standalone `lmm` command

```sh
larkin lmm <command> [arguments] [options]
lmm <command> [arguments] [options]          # bin/lmm, if on PATH
python3 -m larkin.lmm <command> [arguments]  # run the module directly
```

`larkin lmm ...` forwards everything after `lmm` to the Larkin Module Manager,
which is also available as the standalone `lmm` command (`bin/lmm`). It also
accepts `larkin`'s `--lang` and `--color` before the command. Commands:

| Command | Purpose |
|---|---|
| `install` | synchronise `.larkin-venv` with the project's `packages:` (install, update, prune). |
| `add <name>[@version] [--registry URL]` | add or update a package in `project.yml` and install it. |
| `remove <name>` (aliases `rm`, `uninstall`) | remove a package from `project.yml` and the environment. |
| `list` | list installed packages (local only; no network). |
| `search [query]` | search the registry index. |
| `info <name>[@version]` | show registry information for a package. |
| `pack [path] [-o OUT]` | build a deterministic `.lm` archive from a package project. |
| `publish [path] [--file PKG.lm] [--dry-run] [--force] [--token TOKEN] [--registry URL] [-m MESSAGE]` | publish a package to the registry (GitHub PR or local directory). |

Global options: `--project/-C PATH`, `--registry URL`, `--venv PATH`,
`--lang en|zh`, `--color auto|always|never`, `--json`, `--token TOKEN`,
`--version`, `--help`. `--token` or the `GITHUB_TOKEN` / `GH_TOKEN` environment
variable supplies the GitHub API token for `publish`. `lmm` prints diagnostics
(`E1201`–`E1206`) to stderr and exits `0` on success, `1` on failure and `2` for
usage errors. See [lmm.md](lmm.md) for the package format, configuration,
registry layout and automatic installation.

## 15. `larkin lsp`

```sh
larkin lsp
```

Runs the language server on stdin/stdout using LSP JSON-RPC (content-length
framing) for editors such as the bundled LazyVim/Neovim extension. It scans the
project directories and bundled standard library, overlays open buffers, resolves
declared packages installed in `.larkin-venv`, and publishes `E…`/`W…`
diagnostics per file on open/save; it is a long-running server that exits when
stdin closes. See [v0.2.4.md](version/v0.2.4.md) and
[editors/lazyvim/README.md](../../editors/lazyvim/README.md).

## 16. `larkin task` and debugger colours

`larkin task <name>` runs a named command from the `task:` block of the nearest
`project.yml` (found by walking upwards from the current directory). The command
is a shell string executed with the project root as its working directory, so
relative paths inside the command resolve against the project:

```yaml
task:
  hello: ./bin/larkin run examples/hello/src/main.lk
  check:
    command: ./bin/larkin check .
    description: type-check the whole project
```

* `larkin task` or `larkin task --list` lists available tasks (with their
  optional `description`) and exits `0`.
* `larkin task hello` runs that task; extra arguments are appended to the
  command and shell-quoted, so `larkin task check -- --verbose` works.
* The task's exit status is returned as `larkin task`'s exit status. An unknown
  task name, a missing `project.yml` or a configuration error is reported on
  stderr with exit status `1`.
* Tasks are configuration, not language syntax: they are not compiled or cached,
  and they do not affect `build`/`run`/`check`. See
  [project-config.md](project-config.md) section 9 for the block's validation
  rules.

The `debug` subcommand now honours the same `--color` policy as diagnostics.
With `--color always` (or `auto` on a TTY), the debugger colours its banners,
stop headers, the current source line, the `(larkin)` prompt, breakpoint
messages, the `list` current-line marker and the `=>` instruction in
`disassemble`. `--color never`, `NO_COLOR`, `TERM=dumb` and piped (non-TTY)
`auto` sessions stay plain text, so scripted sessions such as
`printf 'quit\n' | larkin debug app.lk` keep their exact output.

## 17. `larkin config`

Inspect, validate or convert the effective project config. It accepts
`project.yml` and the config DSL (`*.config.lk`, `.lkc`, `.lkconfig`,
`.config.lks`); since Phase 7 `*.config.lk` is the authoritative project-root
spelling and `project.yml` is its generated compatibility view:

```sh
larkin config                  # print the effective config as YAML
larkin config --check          # validate only
larkin config --json           # print as JSON
larkin config --emit out.yml   # also write project.yml-style YAML
larkin config path/to/project  # a different project root
```

`--check` prints `config ok: <name> (<config file>)`, `--emit` reports the
written file on stderr. Config diagnostics use the normal renderer; a DSL
syntax error is E0603. See [project-config.md](project-config.md#14-larkin-config-dsl-lkc--configlks).

## 18. `larkin doc`

0.2.5-Snapshot3. Link the toolchain documentation and the documentation of
every installed lmm package into the project's `docs/` directory:

```sh
larkin doc                    # <project>/docs/larkin-docs
larkin doc --check            # report the plan without writing
larkin doc --json             # machine-readable plan
larkin doc --force            # replace stale links / empty directories
larkin doc path/to/project
```

| Link | Points at |
|---|---|
| `docs/larkin-docs` | The toolchain's bilingual `docs/` tree (`LARKIN_ROOT/docs`, else the checkout next to the `larkin` package). |
| `docs/larkin-mod-docs/<name>` | The installed package directory of `<name>`, for each valid installed package with `README.md` and/or `docs/*.md`. |

Links are absolute symlinks, so they survive opening the project from another
working directory. Re-running the command is idempotent (`unchanged`). Existing
regular files and non-empty directories are never overwritten: they are reported
as `conflict`, and `--force` only replaces stale symlinks and empty directories.
`--check` reports `planned` / `unchanged` / `conflict` without creating anything.
Errors (no project config, missing toolchain docs, symlinks unsupported) exit 1.

## 19. VSCode / VSCodium extension

0.2.5-PreRelease1. `editors/vscode/` is a VSCode extension with a
dependency-free LSP client (`src/lsp-client.js`, `src/extension.js`): it starts
`larkin lsp`, sends `initialize` / `initialized` and the `larkin` settings,
replays open documents, and maps diagnostics, snippet-aware completion, hover,
definition, document/workspace symbols, signature help and folding ranges to
VSCode providers. TextMate grammars cover Larkin, `.vas` and the config DSL.
Settings (`larkin.lsp.command`, `larkin.lsp.args`, `larkin.toolchainRoot`,
`larkin.projectRoot`, `larkin.lang`, `larkin.light`, ...) are described in
[the extension README](../../editors/vscode/README.md). No npm packages are
required; the compiler is not bundled.

## 20. `larkin repl` and contract levels (0.2.5-PreRelease2)

```sh
larkin repl [--contract-level ignore|observe|enforce]
```

Starts the instant-programming environment. Each submission is compiled with
the normal pipeline and executed immediately; declarations (`let`, `mut`,
`fn`, `const`, ...) become module-level bindings that stay visible for the
whole session, and a trailing expression is echoed with `println(str(...))`.
Incomplete input (unclosed braces, parentheses or brackets) continues on the
next line, and an error on one line never terminates the session.

Meta-commands: `:help`, `:quit` / `:q`, `:reset` (clear history), `:history`,
`:dump` (show the source used for the next submission), `:load FILE` and
`:contract LEVEL` (switch level at run time).

Contract checking follows C++26-style levels:

| Level | Behaviour |
|---|---|
| `ignore` | No `ASSERT` bytecode is emitted at all. |
| `observe` | Violations are recorded in `VM.contract_violations`; execution continues. |
| `enforce` | A false condition raises runtime diagnostic `R0018` (default). |

The level is part of the incremental-cache key, so switching levels rebuilds
affected units once, as expected. `pre` / `post` clauses on a function
signature and `contract_assert` statements all share the same level.

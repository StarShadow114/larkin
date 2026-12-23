# Project Configuration (`project.yml`)

Every project has a `project.yml` at its root. The file is parsed by Larkin's
built-in YAML subset parser. Block style is always accepted; **single-line flow
collections** such as `{}`, `[]`, `{a: 1, b: 2}` and `[1, 2]` are also supported
(including nesting), but multi-line flow collections, anchors, aliases, tags,
multiple documents and tabs are not. Tabs are rejected because they make
indentation ambiguous.

A missing `project.yml` is **E0601**. A YAML syntax error is **E0611** with the
line, column and YAML path. Unknown fields are **W0601** warnings, not errors, so
a newer configuration can still be read by an older compiler.

## 1. Complete reference

```yaml
name: my-project
version: 0.2.5-PreRelease1
authors: []
description: ""
lang: en
entry: src/main.lk
output: build/my-project
compiler:
  optimization: 2
  debug_info: true
  warnings_as_errors: false
  target: vm
dependencies: {}
packages: {}
lmm:
  registry: https://raw.githubusercontent.com/StarShadow114/larkin-packages/main
  venv: .larkin-venv
  timeout: 20
incremental:
  enabled: true
  cache_dir: .larkin-cache
  lock_timeout_ms: 5000
nestle:
  output: build/my-project.nestle.lko
  encrypt: true
  strip_debug: true
  mangle: true
  junk: true
  junk_count: 1
format:
  indent: 4
  max_width: 100
  trailing_comma: true
test:
  dir: tests
  pattern: "*_test.lk"
task: {}
```

The example above is exactly the set of defaults Larkin applies when a field is
omitted. The `output` default is `build/<name>`, so the value shown assumes
`name: my-project`. `authors: []` and `dependencies: {}` are explicit spellings of
the empty-collection defaults.

## 2. Top-level fields

| Field | Type | Default | Notes |
|---|---|---|---|
| `name` | string | directory name | Project name. Used by `new` and by the default `output`. |
| `version` | string | `"0.2.5-PreRelease1"` | Free-form version string, recorded in generated artefacts. |
| `authors` | sequence of strings | `[]` | Metadata only; omit the field for no authors. |
| `description` | string | `""` | Metadata only. |
| `lang` | `en` or `zh` | `en` | Diagnostic language. `--lang` overrides it. Other values are **E0603**. |
| `entry` | path (string) | `src/main.lk` | The root module. Must exist (**E0604**). It may be a `.lks` script, which runs top-down without `main`. |
| `output` | path (string) | `build/<name>` | Output file path. Must be usable as a file (**E0605**). |
| `dependencies` | mapping | `{}` | External source dependencies, see below; omit the field when there are none. |
| `packages` | mapping | `{}` | Third-party registry packages installed by `lmm`; see [lmm.md](lmm.md). |
| `lmm` | mapping | see table | Package manager settings (registry, environment directory, timeout). |
| `compiler` | mapping | see table | Code generation options. |
| `incremental` | mapping | see table | Cache behaviour. |
| `format` | mapping | see table | Formatter options. |
| `test` | mapping | see table | Test discovery. |
| `nestle` | mapping | see table | Obfuscation rules used by `larkin nestle`. |
| `task` | mapping | `{}` | Named commands run by `larkin task <name>`; see section 9. |

A field with the wrong YAML type (for example a quoted string where a boolean is
expected) is **E0602**, whose arguments are the dotted YAML path, the expected
type and the actual type. Type words in the message are `string`, `integer`,
`boolean`, `float`, `sequence`, `mapping` or `null`.

A field whose type is acceptable but whose value is not allowed is **E0603**,
which reports the path, the rejected value and the expected set/range.

## 3. `compiler`

| Field | Type | Default | Allowed values | Errors |
|---|---|---|---|---|
| `optimization` | integer | `2` | `0`–`3`; recorded in the cache key. The v0.1 VM backend applies no bytecode-level optimisation, so the level does not change output yet | **E0603** outside the range |
| `debug_info` | boolean | `true` | `true`, `false`; when `false` bytecode line tables are zeroed and runtime stack traces fall back to `1:1` | **E0602** for non-boolean |
| `warnings_as_errors` | boolean | `false` | `true`, `false` | **E0602** |
| `target` | string | `vm` | `vm`, `native`, `elf` | **E0603** for any other value |

`target: vm` produces a bytecode bundle run by the virtual machine. `target:
native` produces a self-contained executable Python zipapp that embeds the VM and
the bytecode; it is not machine code and needs Python 3.12+ at run time.
`target: elf` produces a real ELF launcher with the same zipapp payload
embedded; building it needs `cc`/`gcc`, and the resulting executable still execs
the system `python3` (it runs bytecode on the VM, not machine code). See
[cli.md](cli.md) and [faq.md](faq.md).

`--target` and `--release` on the command line are per-invocation overrides; they
do not rewrite `project.yml`.

## 4. `incremental`

| Field | Type | Default | Allowed values | Errors |
|---|---|---|---|---|
| `enabled` | boolean | `true` | `true`, `false` | **E0602** |
| `cache_dir` | path (string) | `.larkin-cache` | Any writable path | **E0602** for non-string |
| `lock_timeout_ms` | integer | `5000` | Positive integer (milliseconds) | **E0603** when `<= 0` |

When `enabled` is `false`, no cache is read or written and every build is a full
build. The cache directory is created on demand. `lock_timeout_ms` is how long a
build waits for the cache lock before failing with **E0610**; a stale lock whose
owner process no longer exists is removed with **W0610**. The full mechanics are
in [incremental-build.md](incremental-build.md).

## 5. `format`

| Field | Type | Default | Allowed values | Errors |
|---|---|---|---|---|
| `indent` | integer | `4` | Positive integer (spaces) | **E0603** when not positive |
| `max_width` | integer | `100` | Positive integer (columns) | **E0603** when not positive |
| `trailing_comma` | boolean | `true` | `true`, `false` | **E0602** |

`indent` controls block indentation. `max_width` is advisory: the formatter tries
to keep lines within it but never splits a token. `trailing_comma` adds a trailing
comma to multi-line list-like constructs when it is `true`.

## 6. `test`

| Field | Type | Default | Notes |
|---|---|---|---|
| `dir` | path (string) | `tests` | Directory scanned for test modules, relative to the project root. |
| `pattern` | string | `*_test.lk` | Glob-like suffix pattern used to select test files. |

`larkin test` runs every `@test` function found in matching files and exits `1`
if any test fails. Test discovery only applies to `larkin test`; `build` and `run`
ignore `test.dir` and never compile test-only files unless they are imported.

## 7. `nestle`

The `nestle:` section stores the obfuscation rules for the project. `larkin
nestle` reads it automatically; command-line flags override individual fields.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `output` | path (string) | `build/<name>.nestle.lko` | Default output path, relative to the project root. |
| `key` | string | `""` | XOR key; empty means generate a random key at obfuscation time. |
| `encrypt` | boolean | `true` | Encrypt the compressed payload (Nestle layer). |
| `strip_debug` | boolean | `true` | Remove source paths, line tables and local names. |
| `mangle` | boolean | `true` | Rename user functions consistently. |
| `junk` | boolean | `true` | Append dead junk functions. |
| `junk_count` | integer | `1` | Number of junk functions (0–64). |

Example:

```yaml
nestle:
  output: dist/app.nestle.lko
  key: "release-2026"
  encrypt: true
  strip_debug: true
  mangle: true
  junk: true
  junk_count: 3
```

The same rules can be overridden per invocation, for example
`larkin nestle . --no-strip-debug` for a debuggable build. Nestle is a
deterrence layer, not security; see [v0.2.2](version/v0.2.2.md).

## 8. Source dependencies and packages

### 8.1 Source dependencies

Dependencies are source dependencies: they are resolved to directories containing
their own source tree, and their modules can be imported.

```yaml
dependencies:
  util:
    path: ../shared/util
  colors:
    git: https://example.com/colors.git
    tag: v1.2.0
```

A dependency entry must have exactly one source:

| Key | Type | Meaning |
|---|---|---|
| `path` | path (string) | Local directory, resolved relative to the project root. |
| `git` | string (URL) | Git repository URL. |
| `tag` | string | Revision to check out; only meaningful with `git`. |

A malformed dependency entry (no source, both `git` and `path`, or a missing
`tag` for a git dependency) is reported as **E0603** with the dotted path to the
offending key. The fetched/extracted directory layout is the same as a normal
project: a `project.yml` plus a source tree.

Source dependencies (`dependencies:`) and registry packages (`packages:`) are
separate mechanisms and a name may not appear in both (**E0603**). A package
project that is going to be published with `lmm pack` cannot declare
`dependencies:` at all (**E1203**, use `packages:` instead).

### 8.2 Third-party packages (`packages`)

`packages:` declares packages installed from a registry by `lmm`; the full guide
is [lmm.md](lmm.md).

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
```

| Form | Meaning |
|---|---|
| `mathx: "1.0.0"` | Require the exact version `1.0.0`. |
| `mathx: "*"` or `mathx: latest` | Require the highest version listed in the registry at install time. |
| `mathx: {version: "1.0.0", registry: "URL"}` | Require `1.0.0` from a per-package registry; `version` may be omitted (`*`). |

Rules and diagnostics:

* A package name must match `[a-z][a-z0-9_]*`; a bad name is **E0603**.
* A requirement is an exact version, `*` or `latest`; a non-string requirement is
  **E0602**, any other requirement string is **E0603**.
* The per-package mapping accepts only `version` and `registry`; an empty or
  non-string `registry` is **E0603** / **E0602**, and unknown keys are **W0601**
  warnings.
* A name declared in both `packages` and `dependencies` is **E0603**.
* Declared packages are installed automatically before `build`, `run`, `check`,
  `test`, `debug`, `lko` and `nestle` (and by the LSP project index) into the
  environment directory; missing or invalid packages produce **E1201–E1206**
  (see [lmm.md](lmm.md#12-error-codes)).

### 8.3 Package manager settings (`lmm`)

| Field | Type | Default | Meaning | Errors |
|---|---|---|---|---|
| `registry` | string (URL or directory) | `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main` | Registry used to look up and download packages. | **E0602** non-string; **E0603** empty |
| `venv` | path (string) | `.larkin-venv` | Project environment directory, relative to the project root unless absolute. | **E0602** non-string; **E0603** empty |
| `timeout` | number (seconds) | `20` | Network and environment-lock timeout; must be positive. | **E0602** non-number; **E0603** `<= 0` |

Unknown keys under `lmm` are **W0601** warnings. The registry and environment can
also be overridden per invocation with `--registry` / `--venv` and environment
variables `LMM_REGISTRY`, `LMM_VENV` and `LMM_TIMEOUT` (CLI first, then
environment, then `project.yml`, then defaults); see
[lmm.md](lmm.md#33-precedence-of-registry-and-environment-settings).

## 9. Named tasks (`task`)

The `task:` mapping declares named shell commands for `larkin task <name>`. It
is optional and defaults to `{}`. Each key is a task name matching
`[A-Za-z_][A-Za-z0-9_-]*`; an invalid name is **E0603**. Each value is either:

* a **command string** — the shortest form, `hello: ./bin/larkin run src/main.lk`;
* a **mapping** with `command` (required, non-empty string) and `description`
  (optional string shown by `larkin task --list`). Unknown keys are **W0601**,
  a missing `command` is **E0603**, and a non-string/mapping value is **E0602**.

Commands run through the shell with the project root as the working directory;
extra CLI arguments are shell-quoted and appended. The command's exit status is
returned by `larkin task`. Tasks are configuration only: they never touch the
compiler, the incremental cache or `build`/`run`/`check`. See
[cli.md](cli.md) section 16 for the command-line behaviour.

## 10. YAML subset rules

The configuration parser supports:

* block mappings and block sequences, nested by spaces;
* **single-line flow mappings and sequences**, e.g. `{}`, `[]`,
  `{optimization: 3, debug_info: true}`, `[1, 2]`, including nesting;
* plain, single-quoted and double-quoted scalars;
* block scalars `|`, `|-`, `|+`, `>`, `>-`, `>+`;
* `#` comments that start at the beginning of a line or after whitespace;
* blank lines and a `---` document marker.

It intentionally rejects:

| Feature | Diagnostic |
|---|---|
| tab indentation | **E0611** (`tabs are not allowed for indentation`) |
| flow collections spanning multiple lines | **E0611** |
| anchors/aliases, e.g. `&x` / `*x` | **E0611** (`anchors and aliases are not supported`) |
| tags, e.g. `!Thing` | **E0611** (`tags are not supported`) |
| multiple documents (`---` separators with content after the first) | **E0611** |
| duplicate keys | **E0611** (`duplicate key`) |
| incorrect indentation | **E0611** (`unexpected indentation`) |

Scalars are type-inferred: `true`/`false` (also `yes`/`no`, `on`/`off`) are
booleans, digit runs are integers, decimal/exponent forms are floats, `null`/`~`
are null, and anything else is a string. Quote a value to force it to stay a
string: `version: 1.0` would be read as a float and `entry: 123` as an integer,
so write `version: "1.0"` and `entry: "123"` when text is required.

## 11. Minimal valid file

```yaml
name: hello
entry: src/main.lk
```

Everything else falls back to a default. This is the smallest configuration
`larkin build` accepts.

## 12. Diagnostics summary

| Code | Severity | Trigger |
|---|---|---|
| E0601 | error | No `project.yml` in the given project path. |
| E0602 | error | A field has the wrong type. |
| E0603 | error | A field value is outside the allowed set/range, or a dependency entry is malformed. |
| E0604 | error | `entry` points at a missing file. |
| E0605 | error | `output` cannot be used as a file path. |
| E0611 | error | YAML cannot be parsed (line/column/path reported). |
| W0601 | warning | Unknown field; ignored. |
| E1201–E1206 | error | Package manager errors from `lmm` and automatic installation; see [lmm.md](lmm.md) and [error-codes.md](error-codes.md). |

All of them are rendered like any other diagnostic; see
[diagnostics.md](diagnostics.md).


## 13. Header definitions (`#let`)

Header definitions are compiler input, not runtime data. They may appear at the
top of any `.lk` file (before the first declaration; comments, attributes and
other `#let` lines may precede them) or in a companion `.lki` file next to the
module:

```text
main.lk
main.lki
```

```larkin
#let ~:head_define::test = <True>
#let head_define::entry = <"start">
#let config::mode = <"debug">
```

Values are angle-bracketed compile-time literals: `<True>`, `<False>`,
`<integer>`, `<float>` and `<"string">`. The `~` binder means "do not bind a
symbol"; the key after `:` still enters the compile context. A named form
(`#let config::mode = <"debug">`) uses the path itself as the key. Reserved keys
are:

| Key | Type | Meaning |
|---|---|---|
| `head_define::test` | Bool | the file is a test file and may omit `main` |
| `head_define::entry` | Str | entry function name (default `main`) |
| `head_define::no_std` | Bool | do not link the standard library |
| `head_define::lang` | Str | diagnostic language override (`en` / `zh`) |

Custom keys can be queried with the compile-time builtin:

```larkin
fn main() -> Void {
    if cfg("config::mode") == "debug" {
        println("debug")
    }
}
```

`cfg` requires a string literal, is folded to a constant, and returns `False`
for a key that was never defined. Duplicate keys produce **W0701** (later wins),
unknown `head_define::*` keys produce **W0702**, malformed syntax is **E0701**
and a wrong value type is **E0702**. After evaluation the `#let` lines are
removed before parsing, so they can never be referenced from program code.

## 14. Larkin config DSL (`.lkc` / `.config.lks`)

Since 0.2.5-Snapshot2 a project may use Larkin's own config DSL instead of
`project.yml`. The same declarative language is used by `*.lkc` / `*.lkconfig`
files and the project-root `.config.lks` script; `find_project` looks for
`project.yml` first, then `.config.lks`, then `*.lkc`/`*.lkconfig` in name
order. All fields, defaults and diagnostics are shared — the DSL is a front-end
that produces the same dictionary as the YAML parser.

```larkin
// demo.lkc
config {
    name = "demo"
    version = "0.2.5-PreRelease1"
    entry = "src/main.lk"
    lang = "en"

    compiler {
        optimization = 3
        debug_info = true
    }

    task check = "./bin/larkin check ."
    task greet {
        command = "echo hello"
        description = "Say hello"
    }
}
```

Syntax: `key = value` or `key: value`, `section { ... }`, `task <name> = "command"`,
`task <name> { ... }`, `task { ... }` or an optional `config { ... }` wrapper.
Values are quoted strings (with `\n`/`\t` escapes), decimal/hex/binary integers,
floats, `true`/`false`/`nil` and arrays. `#`, `//` and `/* */` comments and `;` /
`,` separators are accepted. Only literals are allowed: config files never
execute Larkin code or shell commands (commands run only via `larkin task`).

`larkin config [path]` prints the effective config as YAML; `--check` validates,
`--json` prints JSON and `--emit FILE` writes `project.yml`-style YAML. A DSL
syntax error is reported as **E0603** with the file, line and column; unknown
keys, wrong types and invalid values keep their usual E060x/W0601 codes. See
[What's new in v0.2.5](version/v0.2.5.md) for the version notes and
[CLI](cli.md) for `larkin config`.

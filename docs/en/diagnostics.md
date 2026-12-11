# Diagnostics

Larkin diagnostics are built for terminals: a location, a source excerpt, a
caret, a one-line summary, an explanation, a concrete fix and jump hints to
related code. This chapter describes the anatomy, the colour rules, the language
selection and what happens when a translation is missing.

## 1. Anatomy of a diagnostic

A rendered diagnostic consists of these parts, in order:

1. **Severity and code** — `error`, `warning` or `note`, followed by the code in
   brackets, for example `error[E3001]`.
2. **One-line title** — localised, with the compiler's arguments substituted
   (`expected`, `found`, `name`, …).
3. **Primary location** — `--> file:line:column`.
4. **Source excerpt** — the relevant lines with line numbers, a gutter, and the
   primary span highlighted.
5. **Caret line** — `^` and `~` under the highlighted span, optionally with an
   inline label such as `expected `Int`, found `Str``.
6. **Explanation** — a paragraph under `= explanation:`.
7. **Help** — a concrete fix under `= help:`.
8. **Notes** — free-standing notes under `= note:`.
9. **Jump hints** — for every secondary label, `= note: <label> (file:line:col)`,
   for example `= note: defined here (src/main.lk:2:9)`.
10. **Footer** — the error/warning summary line printed after the last
    diagnostic.

Example:

```text
error[E3001]: Type mismatch: expected `Int`, found `Str`
  --> src/main.lk:3:18
   |
 2 | fn main() -> Void {
 3 |     let count: Int = "three"
   |                      ^~~~~~~ expected `Int`, found `Str`
   |
   = explanation:
     The expression produces a different type than the context requires. Larkin
     has no implicit conversions between unrelated types, so values must match
     the destination type exactly.
   = help:
     Produce the expected type, or use an explicit cast when one is legal:
       let n: Int = 1
       let f: Float = n as Float
   = note: defined here (src/main.lk:3:9)

aborting due to 1 error(s)
```

The footer comes from the message table (`footer.errors`,
`footer.warnings`) and always receives `{n}`, the number of diagnostics of that
severity. Both parts appear only when the count is non-zero:

```text
aborting due to 2 error(s)  3 warning(s)
```

## 2. Severity

| Severity | Code prefixes | Effect |
|---|---|---|
| `error` | `E…` | Compilation fails, exit code `1`. |
| `warning` | `W…` | Reported, does not fail the build unless `compiler.warnings_as_errors` is `true`. |
| runtime error | `R…` | Printed by the VM with a stack trace, exit code `1`. |

Warnings are sorted together with errors by file, line and column, so a single
run reports everything in source order.

## 3. Colour rules

Colour is controlled by `--color`:

* `auto` (default) — colour only when the output stream is a TTY, `NO_COLOR` is
  unset and `TERM` is not `dumb`;
* `always` — always emit ANSI sequences, useful for piping into an ANSI-aware
  pager;
* `never` — never emit ANSI sequences.

The palette:

| Element | Style |
|---|---|
| `error` and its code | bold red |
| `warning` and its code | bold yellow |
| `note` | bold cyan |
| `-->` location | bold blue |
| line numbers and the `|` gutter | grey / bright black |
| highlighted source span | coloured background: red for errors, yellow for warnings, cyan for notes |
| carets and the inline label | the severity colour, bold |
| explanation/help headers | cyan |

Colour degrades gracefully: the renderer uses the standard 16/256-colour ANSI
codes, so any terminal that supports basic colour shows the same information.
When colour is disabled, the text is unchanged and still fully readable — no
information is encoded in colour alone.

`NO_COLOR` (any value, including empty) and `TERM=dumb` both force colour off in
`auto` mode. `--color always` wins over `NO_COLOR`; if a build script really needs
plain text, use `--color never` rather than relying on the environment.

## 4. Language selection

The diagnostic language is resolved with this priority, highest first:

1. `--lang en|zh` on the command line,
2. `lang:` in `project.yml`,
3. the `LARKIN_LANG` environment variable,
4. the system locale: `LC_ALL`, then `LC_MESSAGES`, then `LANG`,
5. English.

Locale values are normalised, so `zh_CN.UTF-8`, `zh-Hans` and `zh` all select
Chinese, and `en_US.UTF-8` selects English. An unsupported `--lang` value is a
usage error (exit code `2`); an unsupported `lang:` in `project.yml` is the
config error **E0603** and falls back to the next signal.

Only diagnostic text is localised. Source code, identifiers, type names, file
paths and the `file:line:column` locations are always shown verbatim, so a
diagnostic can be pasted into an issue regardless of language.

## 5. Missing translations

Message tables are loaded from `messages/en.yml` and `messages/zh.yml`. English is
always loaded as the fallback, so a Chinese run can never fail because a message
is missing.

If a key exists in English but not in Chinese:

1. the English text is rendered;
2. a notice is printed **once per missing key** to standard error:

```text
[larkin] missing translation `E3001.help` for language `zh`; falling back to English
```

The notice goes to stderr, never into the diagnostic body, so machine-readable
output and copy-pasted diagnostics stay clean. `LARKIN_MESSAGES_DIR` can point at
a different message directory (used by the test suite and by packaging).

`ci/check-messages.py` prevents this situation for shipped releases: it verifies
that both tables contain exactly the same diagnostic codes, that every code has
non-empty `title`, `explain` and `help`, that the two languages use the same
placeholder names, and that all required `labels.*` keys and the two `footer.*`
keys exist. It fails with a report and a non-zero exit code otherwise.

## 6. Secondary labels

Related locations are attached as labels. Each label has a message key:

| Key | Typical use |
|---|---|
| `defined_here` | where a variable, function or type is defined |
| `declared_here` | where a declaration is introduced |
| `previous_definition` | the earlier of two conflicting definitions |
| `first_used_here` | where a name was first used |
| `expected_because` | the location that makes a type expected |
| `imported_here` | the import that introduced a name |
| `method_declared_here` | the trait/impl method declaration |
| `trait_declared_here` | the trait declaration |
| `parameter_declared_here` | a function parameter |
| `type_declared_here` | a type declaration |
| `variant_declared_here` | an enum variant |
| `unreachable_here` | where unreachable code starts |
| `condition_here` | the condition of an `if`/`while` |

Labels on other lines or files get their own source excerpt; labels on the same
line as the primary span are shown inline. Every label also produces a jump hint
with its exact location, so editors and terminals can follow it.

## 7. Runtime errors

Runtime errors are rendered with the same message tables. The `native` target
bakes the project's `lang:` into the executable, so a standalone artefact reports
runtime errors in the language it was built with; at run time `LARKIN_LANG` takes
priority over that baked value, and `NO_COLOR` disables colour for runtime
diagnostics exactly as it does for compiler diagnostics.

Runtime diagnostics use the same renderer plus a call stack:

```text
error[R0002]: Index 3 out of bounds for length 3
  --> src/main.lk:5:20
   |
 5 |     println(str(items[3]))
   |                    ^~~
   |
   = explanation:
     ...
stack trace:
  0  main::main at src/main.lk:5:20
```

Frames are numbered from `0` (innermost) and carry the qualified function name
and the source location recorded in the bytecode's line table. Setting
`compiler.debug_info: false` zeroes that table, so traces fall back to `1:1`. Runtime error codes are `R0001` … `R0008`; see
[error-codes.md](error-codes.md).

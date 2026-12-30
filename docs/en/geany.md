# Geany Support

Geany is supported as a third editor line alongside
[LazyVim](../../editors/lazyvim/README.md) and
[VSCode](../../editors/vscode/README.md). Everything lives in `editors/geany/`
and is installed by a single idempotent script; no Geany source patch and no
third-party dependency is required.

## 1. Install

```sh
sh editors/geany/install.sh
# or, for a non-default config location:
GEANY_CONFIG_DIR=/path/to/geany-config sh editors/geany/install.sh
```

The script writes into `~/.config/geany/`:

| File | Purpose |
|---|---|
| `filetype_extensions.conf` | binds `*.lk`, `*.lks`, `*.config.lk` to `Larkin`, `*.lki` to `LarkinHeader` |
| `filedefs/filetypes.Larkin.conf` | syntax highlighting and build commands |
| `filedefs/filetypes.LarkinHeader.conf` | highlighting for companion headers |
| `plugins/lsp/lsp.conf` | LSP Client server definitions |
| `snippets.conf` | editor-side template completions |

Existing user files are backed up once as `*.larkin-backup` before being
replaced; running the installer twice changes nothing. Restart Geany and
enable **Tools → Plugin Manager → LSP Client**.

## 2. Syntax highlighting

Geany highlights custom filetypes through an existing Scintilla lexer, so
`filetypes.Larkin.conf` declares `[styling=C]` and `lexer_filetype=C`. This
gives real lexer styles for keywords, numbers, strings, characters, operators,
`//`, `///` and `/* */` comments, and `#let` / `#cfg` directives.

The `primary` and `secondary` keyword lists are generated from the same
authoritative table as the VSCode TextMate grammar, so all 52 keywords of the
0.2.5 syntax surface (declarations, control flow, word operators, async,
bounds and contracts) are highlighted; `typedefs` adds the built-in type
names. `ci/geany-config.py` verifies this against
`editors/vscode/syntaxes/larkin.tmLanguage.json` and fails if they drift.

`[build_settings]` wires `./bin/larkin check "%f"` as the compile command and
`./bin/larkin run "%f"` as the run command.

## 3. LSP

Geany's **LSP Client** plugin (geany-plugins 2.1+) uses the `[Larkin]` and
`[LarkinHeader]` sections of `plugins/lsp/lsp.conf`; the section name must
match the internal Geany filetype name. `cmd` points at
`tools/larkin-lsp`, the dependency-free stdio launcher for `larkin lsp`.
`install.sh` resolves the `@LARKIN_REPO@` placeholder to this checkout's
absolute path.

`enable_by_default=true` in `[all]` avoids the per-project opt-in;
`use_without_project` and `use_outside_project_dir` keep the server alive for
standalone files. `project_root_marker_patterns` recognises `*.config.lk`,
`project.yml`, `pyproject.toml` and `.git` as roots. Diagnostics arrive
through the same project-aware server used by the VSCode extension.

## 4. Completion

Completion has two layers:

* **LSP autocompletion** — `autocomplete_enable=true` in `[all]` and
  `[Larkin]`; the server supplies keywords, builtins, `module::` exports and
  signature help.
* **Editor snippets** — `[Larkin]` in `snippets.conf` adds templates for
  `fn`, `main`, `let`, `mut`, `if`, `match`, `while`, `for`, `class`, `struct`,
  `enum`, `impl`, `trait`, `guard`, `pre`, `post`, `extern` and `config`, with
  `%cursor%` placeholders and `\n` / `\t` expansion.

## 5. Verification

`python3 ci/geany-config.py` checks keyword parity with the grammar, the
filetype and LSP sections, snippet syntax, the resolved server command, and
a real idempotent install into a temporary config directory. It runs in
`ci/run-tests.sh` and in the `editors` job of GitHub Actions.

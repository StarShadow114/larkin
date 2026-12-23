# Larkin for LazyVim

> VSCode / VSCodium users: see [editors/vscode/README.md](../vscode/README.md) (0.2.5-PreRelease1). / Neovim

This directory is the official editor extension for the Larkin language.  It
contains a [LazyVim](https://www.lazyvim.org/) plugin spec that starts the
`larkin lsp` language server, plus Vim-native syntax highlighting, filetype
settings and keyword completion.  It is updated for **Larkin
v0.2.5-Snapshot2**: the language server scans the project directories and the
bundled standard library to derive its module table (there is no temporary
project copy any more), resolves declared packages installed in
`.larkin-venv`, publishes cross-file diagnostics per file and offers
module-qualified completion from the scanned project, package and standard
library modules — see [§4](#4-configuration), [§5](#5-what-you-get) and
[§8](#8-known-limitations).  The v0.2.4 pre-release keywords `team`, `together`
and `share` are highlighted, offered by completion and hover help, and the
language server follows the installed compiler for static class calls
(`Class::fn(...)`), teams and `together`/`share` — see
[§5.2](#52-larkin-024-pre-release-syntax-support).  The v0.2.4 formal-release
syntax — `fn(...) { ... }` lambdas, `::<T>` turbofish generic values, `&mut`
borrows and the `move` ownership keyword — is covered by syntax groups,
completion and hover help in [§5.3](#53-larkin-024-formal-release-syntax-support),
and the 0.2.5-Snapshot2 config DSL (`.lkc` / `.lkconfig` / `.config.lks`) has
its own filetype, syntax, completion, diagnostics and hover in
[§5.4](#54-larkin-config-dsl-and-024-editor-wrap-up). VirtualASM `.vas` assembly
sources have their own filetype (`vas`), syntax highlighting (`syntax/vas.vim`)
and detection (`ftdetect/vas.vim`); the related `vas` Larkin module comes from
the official `vas` extension package.  The v0.2.3 language features
— the keywords `and`, `or`, `not`, `do`, `until`, `guard`, `defer` and `is`
(`repeat` is *not* a keyword — it stays an ordinary function name), the
`do { ... } while/until`, `guard cond else { ... }`, `defer` and `is` /
`is not` / `not is` / `as?` syntax, destructuring `let`/`for` bindings and
tuple `.0`/`.1` access — remain covered as described in
[§5.1](#51-larkin-023-syntax-support).  Earlier features from v0.2.2
(`believe`, `input`, the `std::py` Python bridge, `.lks` scripts, ISYU
(`std::isyu`), `std::thread` and the new
`std::ast`/`std::time`/`std::random`/`std::path`/`std::hash`/`std::network` APIs)
remain recognised by syntax, completion and the language server.  `.lko`
bytecode artifacts are not source files and are intentionally kept out of the
LSP.  No third-party Lua plugins beyond LazyVim's defaults (nvim-lspconfig,
optionally nvim-cmp) are required.

```
editors/lazyvim/
├── lua/plugins/larkin.lua          # LazyVim / lazy.nvim plugin spec
├── syntax/larkin.vim               # syntax highlighting (works without LSP)
├── ftplugin/larkin.vim             # commentstring, suffixesadd, omnifunc
├── autoload/larkin/omni.vim        # keyword fallback completion
├── autoload/larkin/config_omni.vim # config DSL fallback completion
├── syntax/larkinconfig.vim         # config DSL highlighting
├── syntax/vas.vim                  # VirtualASM highlighting
├── ftdetect/vas.vim                # VirtualASM filetype detection
├── ftdetect/larkinconfig.vim       # config DSL filetype detection
├── ftplugin/larkinconfig.vim       # config DSL settings
└── queries/larkin/highlights.scm   # optional nvim-treesitter queries
```

## 1. Prerequisites

* Neovim 0.10+ with LazyVim (nvim-lspconfig is already part of LazyVim).
* The Larkin CLI **v0.2.5-Snapshot2** on `PATH` (the spec runs `larkin lsp`):

  ```sh
  # from the Larkin repository root
  tools/install.sh              # symlinks bin/larkin into /usr/local/bin/larkin
  larkin --version              # should print larkin 0.2.5-Snapshot2

  # alternative if `pip`/packaging is used:
  python3 -m larkin --version
  ```

  If `larkin` is not on `PATH`, replace `cmd = { "larkin", "lsp" }` in the
  plugin spec with the absolute path, e.g.
  `cmd = { "/path/to/larkin/bin/larkin", "lsp" }`, or use the
  `tools/larkin-lsp` launcher: `cmd = { "python3", "/path/to/larkin/tools/larkin-lsp" }`.

## 2. Install

### Option A — copy into your Neovim config (recommended)

```sh
NVIM_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/nvim"

mkdir -p "$NVIM_CONFIG/lua/plugins" "$NVIM_CONFIG/syntax" \
         "$NVIM_CONFIG/ftplugin" "$NVIM_CONFIG/ftdetect" \
         "$NVIM_CONFIG/autoload/larkin"

cp editors/lazyvim/lua/plugins/larkin.lua        "$NVIM_CONFIG/lua/plugins/"
cp editors/lazyvim/syntax/{larkin,larkinconfig,vas}.vim  "$NVIM_CONFIG/syntax/"
cp editors/lazyvim/ftplugin/{larkin,larkinconfig}.vim    "$NVIM_CONFIG/ftplugin/"
cp editors/lazyvim/ftdetect/{vas,larkinconfig}.vim       "$NVIM_CONFIG/ftdetect/"
cp editors/lazyvim/autoload/larkin/{omni,config_omni}.vim "$NVIM_CONFIG/autoload/larkin/"
```

Queries are only needed if you also install a Tree-sitter `larkin` parser:

```sh
mkdir -p "$NVIM_CONFIG/queries/larkin"
cp editors/lazyvim/queries/larkin/highlights.scm "$NVIM_CONFIG/queries/larkin/"
```

Restart Neovim (or run `:Lazy reload larkin`) and open a `.lk` file.

### Option B — keep the checkout as a local runtime directory

Add the extension directory to `runtimepath` (so `syntax/`, `ftplugin/`,
`autoload/` and `queries/` are found) and keep a **copy** of the plugin spec in
your own config.  In `~/.config/nvim/lua/plugins/larkin.lua`:

```lua
return {
  { dir = "/path/to/larkin/editors/lazyvim", name = "larkin-editor", lazy = false },
  dofile("/path/to/larkin/editors/lazyvim/lua/plugins/larkin.lua")[1],
}
```

The spec file inside the extension directory is not executed automatically when
the directory is loaded as a lazy.nvim plugin (lazy.nvim only scans
`lua/plugins/` in your **config**), which is why the `dofile(...)` re-export is
needed.  Option A is simpler and recommended.

## 3. Filetype detection

The plugin spec registers the extensions in `init` (runs at startup):

```lua
vim.filetype.add({
  extension = { lk = "larkin", lks = "larkin", vas = "vas",
                lkc = "larkinconfig", lkconfig = "larkinconfig" },
  filename = { [".config.lks"] = "larkinconfig" },
})
```

`.lkc`, `.lkconfig` and `.config.lks` are the Larkin config DSL (see §5.4), and
`.vas` is VirtualASM assembly; the language server is attached to all four
filetypes (`filetypes = { "larkin", "vas", "larkinconfig" }`).

`.lks` files are standalone scripts: they execute top-down and do not need
`fn main` or a `project.yml`. The language server treats them as standalone
scripts too: the standard library still resolves for diagnostics, completion
and hover, but no whole-project scan is performed for a `.lks` file.

Check it worked:

```vim
:set filetype?      " should print filetype=larkin
```

If you start Neovim by opening a `.lk` file and the filetype is wrong, either
restart once after installing, or add a `ftdetect` file permanently:

```sh
mkdir -p ~/.config/nvim/ftdetect
printf 'au BufRead,BufNewFile *.lk setfiletype larkin\n' \
  > ~/.config/nvim/ftdetect/larkin.vim
```

## 4. Configuration

The server accepts settings under `settings.larkin`:

```lua
settings = {
  larkin = {
    lang = "en",                    -- "en" or "zh" (default: project.yml `lang`, else en)
    diagnostics = true,             -- set false to disable publishDiagnostics
    diagnostics_on_change = true,   -- false: diagnose on open/save only (light default)
    project_analysis = true,        -- false: check open files + their imports only
    max_project_files = 2000,       -- scan budget; light default: 300
    max_project_bytes = 33554432,   -- scan budget (32 MiB); light default: 4 MiB
  },
},
```

The diagnostic language resolves as: LSP setting → header
`#let head_define::lang` → `project.yml` `lang` → English (the same order as
`larkin` on the command line, where an entry header overrides `project.yml`).

Project-awareness settings:

* `project_analysis = true` (default) checks every project module found by the
  directory scan plus the standard-library modules they import; `false` keeps
  import and stdlib resolution but checks only the open buffers and the current
  file together with their transitive imports (open files still see each
  other's cross-file errors).
* `diagnostics_on_change = false` diagnoses on open and save only; light mode
  sets this automatically while keeping `project_analysis = true`.
* `max_project_files` / `max_project_bytes` bound the scan (full defaults 2000
  files / 32 MiB; light defaults 300 files / 4 MiB). When the budget is
  exceeded, whole-project cross-file diagnostics fall back to the open buffers
  (plus the current file) and their transitive imports.

The plugin sets `light` and the per-mode values automatically from
`vim.g.larkin_lsp`. In light/Termux mode (`vim.g.larkin_lsp = "light"`, or the
automatic Termux default) diagnostics are computed on open and save only, while
project and standard-library scanning stays enabled; nothing is copied or built
for analysis.

## 5. What you get

| Feature | Detail |
|---|---|
| Diagnostics | `textDocument/publishDiagnostics` from the normal compiler pipeline (lexer, parser, checker) with `source = "larkin"`, the real code (`E1001`, `W0001`, …), severity and localised message. On open/save the server scans the project directories and bundled stdlib, analyses the project modules together with open buffers overlaid (`.lki` headers merged) and publishes per file: every open file gets a publish (possibly empty), non-open files with diagnostics (e.g. an imported dependency) are published too, and diagnostics that disappeared are cleared. Files without a `project.yml` are checked against the workspace or their own directory. |
| Completion | Keywords (including the 0.2.3 words `and`, `or`, `not`, `do`, `until`, `guard`, `defer`, `is`; the 0.2.4 words `team`, `together`, `share` and `move`; `repeat` is not a keyword), each with Markdown documentation, type keywords, builtins (including `input`), symbols declared in the buffer — including bindings introduced by destructuring, see §5.1 — and module-qualified names after `::`. Inside `name::<...>` a turbofish context offers the type keywords and the types declared in the buffer. Module completion comes from the scanned modules: `std::` lists the scanned standard modules, `std::io::` lists the module's exported symbols, and `alias::`/`module::` lists the exports of scanned project/stdlib modules (e.g. `math::` completes `abs` and `twice` after `import util::math`). Import-name completion after `import`/`from` offers project, package, dependency and stdlib modules. Common member/method names are still offered after `.`. Triggered on `.`, `:` and `<`. |
| Hover | Markdown help for keywords (0.2.3/0.2.4 keywords included; `fn` covers declarations, lambdas and function types, `mut` covers `&mut` borrows, `move` covers ownership transfer and E4006), types, builtins (`input` included), stdlib modules, error kinds (`E`/`W`/`R`) and declared symbols. Hovering `as?` shows the safe-cast help; hovering a destructured binding shows its binding name. Qualified names, `import { ... }` names and import aliases resolve to exported declarations in other modules, with the defining module shown in the hover text. |
| Definition | Best-effort jump to the local declaration in the current file (functions, globals, locals, parameters, fields, variants and destructuring bindings), or to an exported declaration in an imported module for qualified names / imported names / aliases. Unsaved buffers overlay on-disk text. |
| Document symbols | Outline for `fn`, `let`/`mut`, `struct`, `enum`, `trait`, `impl`, `class`, `newtype`, `type` declarations and their members. Destructured local bindings are not outline entries; they are available through completion/hover/definition. `workspace/symbol` searches all indexed modules, including `dependencies:` roots. |
| Signature help | Function/builtin signatures and the active parameter while typing a call. |
| Folding | Collapsible function/block/type ranges. |
| Fallback | Vim `syntax/larkin.vim` highlights without any LSP (including the 0.2.4 formal-release syntax); `omnifunc=larkin#omni#complete` provides buffer keyword completion (0.2.3/0.2.4 keywords included) when the server is unavailable. |

On open and save the server scans the project directories and the bundled
`stdlib/` to derive the module table — no throw-away copy of the project is made
any more, and your working tree and build cache are never modified. The project
root is the nearest `project.yml`; the source root is the `entry` file's
directory (usually `src/`). Open buffers are overlaid on the scanned files with
their `.lki` headers merged, so unsaved edits are what gets analysed. Open
documents are grouped by project/workspace and each group is analysed together
(see [§8](#8-known-limitations) for the limits).

Declared third-party packages are also part of the picture: when
`project.yml` lists `packages:`, the server ensures them through `lmm` (the
same automatic installation as `larkin build`/`check`) and scans the installed
package modules from `.larkin-venv/packages/` as module namespaces
(`mathx`, `mathx::shapes`, …). Package imports therefore resolve in
diagnostics and completion (`mathx::`), and exported package classes are
importable and subclassable like project classes. `.larkin-venv/` itself is not
scanned as project source. See [lmm.md](../../docs/en/lmm.md).

The compiler pipeline behind the server is the installed Larkin compiler, so
diagnostics are whatever that compiler reports (matching `larkin check`).  With
the current compiler this includes the diagnostics for `guard`/`defer`/`is`/
`as?`/destructuring/tuple indices (the 0.2.3 diagnostic codes such as `E2019`,
`E2020`, `E3028`, `E3029` are defined by the compiler and message tables, not
by this extension), the pre-release codes `E2021`–`E2024` (static class calls,
teams, `together`/`share`) as well as all older codes.

### 5.1 Larkin 0.2.3 syntax support

The editor extension has no parser of its own: completion, hover, definition,
outline and diagnostics all use the same compiler pipeline as `larkin`, so they
follow whatever the installed compiler accepts.  Syntax highlighting is
pattern-based (not a full parser).  Concretely, for v0.2.3:

| 0.2.3 construct | Editor support |
|---|---|
| `and` / `or` / `not` (equivalent to `&&` / `||` / `!`, short-circuit) | Highlighted as operator keywords (`larkinLogical`, linked to `Operator`), offered by completion, hover help. `not` is shared by unary `not` and the `is not` / `not is` type tests. |
| `do { ... } while cond` / `do { ... } until cond` | `do` and `until` highlighted as loop keywords (`larkinRepeat`, linked to `Repeat`), offered by completion, hover help (`do` describes the body-runs-first loop; `until` describes repeat-while-false). |
| `guard cond else { ... }` | `guard` highlighted (`larkinGuard`, linked to `Conditional`), offered by completion, hover help; the `else` help mentions `guard`. |
| `defer { ... }` / `defer stmt` | `defer` highlighted (`larkinDefer`, linked to `Statement`), offered by completion, hover help. |
| `value is Type`, `value is not Type`, `value not is Type` | `is` highlighted as a type-test operator (`larkinTypeTest`, linked to `Operator`), `not` as above; both offered by completion and hover help (`is` covers all three spellings, `not` mentions `is not` / `not is`). |
| `expr as? Type` (safe cast) | Highlighted as `larkinCast` (linked to `Operator`); hovering over `as?` (also when written `as ?`, and when hovering on the `?`) shows the safe-cast help, and the `as` keyword help mentions `as?`. Completion offers `as` (not a separate `as?` item). |
| `let (a, b) = pair`, nested tuples, `_` wildcard, `let Point { x, y } = p` (`mod::Point`, renames, `let mut`) | Each binding name is collected as a local symbol: it appears in completion, hovers as `binding <name>` (plain `let` shows `let <name>[: Type]`), and `<gd>` jumps to the binding. `_` is treated as a wildcard and never offered as a symbol. |
| `for (a, b) in pairs` (tuple destructuring) | Binding names are collected exactly like `let` destructuring (`BindingPat` nodes under the `for` pattern). |
| `pair.0`, `pair.1` tuple access | Digits are highlighted as numbers by the generic number rules; there is no dedicated tuple-index highlight group and no completion item for numeric indices (typing `.` still opens the usual member completion list). |
| `repeat` | **Not** a keyword. It is not in the completion keyword list and is not highlighted as a keyword; any `repeat` identifier in the buffer is still offered as a buffer word by the omnifunc fallback. |

The new keywords also appear in `autoload/larkin/omni.vim`'s fallback list, so
`<C-x><C-o>` completes them even when no LSP client is attached.

### 5.2 Larkin 0.2.4 pre-release syntax support

The pre-release adds static class calls, teams and `together`/`share` (see
[docs/en/version/v0.2.4.md](../../docs/en/version/v0.2.4.md),
[docs/en/language-reference.md](../../docs/en/language-reference.md) and the
VirtualASM docs in [docs/en/vas/index.md](../../docs/en/vas/index.md)); the
editor support is:

| 0.2.4 pre-release construct | Editor support |
|---|---|
| `Class::fn(args)` static class calls | No separate syntax construct: `::` is already highlighted as an operator, `Class` as a type/user name and `fn` as a function call. Diagnostics (including `E2021` when an instance method or `init` is called through the class) come from the installed compiler pipeline. Inherited static calls (`Sub::base_fn()`) and imported classes behave the same way. |
| `team Name { fn ... }` | `team` highlighted as a declaration keyword (`larkinTeam`, linked to `Structure`), offered by completion and hover help. Team names are collected like other declarations; `Team::fn(...)` completes `fn` after `::` through the normal symbol/module completion. A `team` used as a value/type reports `E2024` from the compiler. |
| `together { share a; share b; ... }` | `together` highlighted (`larkinTogether`, linked to `Keyword`) and `share` highlighted (`larkinShare`, linked to `Statement`); both offered by completion and hover help; `E2022`/`E2023` diagnostics come from the compiler. |
| VirtualASM (`vas`) | `.vas` assembly sources are detected as filetype `vas` (`ftdetect/vas.vim` and `vim.filetype.add`), attached to `larkin lsp` (`filetypes = { "larkin", "vas" }`) and highlighted by `syntax/vas.vim` (instructions, registers, labels, immediates, comments). The server assembles `.vas` buffers for diagnostics (`source = "larkin-vas"`, code `VASM1xx`, whole-line range) and offers instruction/register/label/`CALL_LK`-symbol completion plus hover, go-to-label and document symbols; project `.vas` files are scanned when project analysis is enabled. The `vas` Larkin module is an official extension package: install with `larkin lmm add vas@1.0.1` (or declare it under `packages:`); the server resolves `import vas` from `.larkin-venv` like any other package module, and completion after `vas::` lists its exports. See [docs/en/vas/index.md](../../docs/en/vas/index.md). |

`share` is now reserved: a pre-existing buffer that used `share` as a variable
name is highlighted as a keyword and the compiler reports `E1015` (keyword used
as an identifier) until it is renamed.

### 5.3 Larkin 0.2.4 formal-release syntax support

The 0.2.4 formal release adds anonymous functions, generic function values and
a borrow/ownership checker (see
[docs/en/language-reference.md](../../docs/en/language-reference.md) §§24–25
and [What's new in v0.2.4](../../docs/en/version/v0.2.4.md) §8.6–§8.8).  The
editor stays on the same version string (`0.2.4`); this is the `fix1` editor
maintenance update.  Editor support is:

| 0.2.4 construct | Editor support |
|---|---|
| `fn(x: Int) -> Int { ... }` anonymous function / closure | `fn` followed by `(` is highlighted as `larkinLambda` (linked to `Keyword`); captured names are ordinary buffer words. The `fn` completion item and hover help mention lambda expressions and by-value captures, and `fn(Int) -> Int` function types. |
| `id::<Int>` turbofish generic function values | `::<...>` is highlighted as `larkinTurbofish` (linked to `Operator`) with `Int`/`Str`/user types kept in their usual type groups. Typing `::<` triggers completion: the built-in type keywords plus every `struct`/`enum`/`class`/`trait`/type-alias name declared in the buffer are offered. `::<` is not a lexer token, so the context is recognised from the line prefix. |
| `&mut x` mutable borrow | `&mut` is highlighted as `larkinBorrow` (linked to `Operator`); shared `&x` keeps the ordinary operator group. The `mut` keyword help describes mutable borrows, and the compiler's `E4001`–`E4006` diagnostics come through the normal pipeline. |
| `move x` ownership transfer | `move` is highlighted as `larkinMove` (linked to `Statement`), offered by completion with Markdown documentation, described by hover help, and present in `autoload/larkin/omni.vim`'s fallback list. It is a reserved keyword; a buffer using `move` as an identifier gets `E1015` from the compiler. |
| Tree-sitter (optional) | `queries/larkin/highlights.scm` adds the new keywords plus expected `lambda_expression`, `move_expression`, `borrow_expression`, `turbofish` and `type_arguments` nodes; without a community grammar these captures are inert. |

### 5.5 Snapshot 2 syntax support

`async`/`await` are highlighted as `larkinAsync` (linked to `Statement`),
offered by keyword completion and omnifunc fallback, described in hover help,
and covered by `(async_expression ...)` / `(await_expression ...)` Tree-sitter
queries. `std::future` and `std::sched` join the module completion and help
lists. The ISO/IEC-style specification lives in
[docs/en/specification.md](../../docs/en/specification.md); the syntax and
network conformance examples live in `examples/syntax-all` and
`examples/network-all`.

### 5.6 PreRelease 1 syntax support

The 0.2.5-PreRelease1 language extensions are covered by the same three
assets: `const`, `static`, `switch`, `case`, `default` and `where` are in
`syntax/larkin.vim` (groups `larkinStorage` → `StorageClass`, `larkinSwitch`
→ `Conditional`, `larkinWhere` → `Keyword`), the Tree-sitter query and the
LSP keyword completion/hover tables. `$"...{expr}..."` gets the
`larkinInterpolation` region with `larkinInterpolationExpr` for the braces.
Snippet templates cover `switch`, `const`, `static mut`, `where`,
interpolation, `[Int]()` and default parameters (only when `snippetSupport`
is advertised). Hover help for `fn` mentions bounds and default arguments;
the three new diagnostics `E3030`–`E3032` come through the normal pipeline.
See [language reference §27](../../docs/en/language-reference.md) and
[specification clause 19](../../docs/en/specification.md).

### 5.4 Larkin config DSL and 0.2.4 editor wrap-up

0.2.5-Snapshot2 finishes the editor work behind the three 0.2.4 formal-release
batches and adds Larkin's own config language (see
[What's new in v0.2.5](../../docs/en/version/v0.2.5.md) §6–§7):

| Item | Editor support |
|---|---|
| `.lkc` / `.lkconfig` / `.config.lks` files | Detected as filetype `larkinconfig` (`ftdetect/larkinconfig.vim` and `vim.filetype.add`), highlighted by `syntax/larkinconfig.vim` (sections, keys, tasks, strings, numbers, booleans, comments), with `ftplugin/larkinconfig.vim` settings and `autoload/larkin/config_omni.vim` fallback completion. `larkin config` validates/converts them on the CLI. |
| Config diagnostics | The LSP publishes syntax diagnostics with `source = "larkin-config"` and code `LKC1`; the DSL is never handed to the Larkin parser. Schema errors use the compiler's E060x/W0601 diagnostics through `larkin config`. |
| Config completion / hover / outline | Config keys, section keys and task names with Markdown help, a `task <name> = "command"` snippet (when `snippetSupport` is advertised), hover for config keys and document symbols for sections/tasks. |
| 0.2.4 §8.5–§8.7 wrap-up | Snippet templates for `fn(...) { ... }` lambdas, `fn(Int) -> Int` function types, `&mut x` borrows, `move x` ownership and `together { share ... }`; hover help for `&mut` (E4001–E4005) and `::<` (E3027); `function_type`/`capture_list` Tree-sitter nodes; `larkin task --list` no longer assumes `project.yml`. Without `snippetSupport` no snippet items are sent. |

## 6. Verify

```vim
:LspInfo                       " larkin should be listed with an "attached" buffer
:checkhealth lsp               " health check for installed servers
:LspLog                        " server stderr and protocol log
:lua =vim.lsp.get_clients({name = "larkin"})
```

Manual smoke test of the server (prints nothing; Ctrl-C to stop):

```sh
larkin lsp
```

## 7. Troubleshooting

* **Server not starting** — run `larkin lsp` in a terminal; if the command is
  not found, fix `PATH` or use an absolute `cmd`.  Check `:LspLog`.
* **No diagnostics on a valid file** — the LazyVim default
  `vim.diagnostic.config` only shows some severities; check
  `:lua =vim.diagnostic.get(0)`.
* **No syntax colours** — ensure `syntax/` (or `after/syntax/`) is on
  `runtimepath` and run `:set syntax=larkin` once; `:syntax on` must be enabled
  (LazyVim enables it).  If the 0.2.3 keywords (`and`, `or`, `not`, `do`,
  `until`, `guard`, `defer`, `is`) or `as?` are not highlighted but older
  keywords are, the extension directory is stale: re-copy `syntax/larkin.vim`
  and `autoload/larkin/omni.vim` from v0.2.3.  If `move`, `&mut` or `::<Int>`
  are not coloured, re-copy `syntax/larkin.vim` from the 0.2.4-fix1 update.  If
  the new syntax parses fine in
  `larkin check` but shows errors in the editor, the `larkin` on `PATH` is an
  older build — check `larkin --version`.
* **`.lko` files show no diagnostics** — intentional: LKO is a compiled
  hexadecimal bytecode artifact. Run `larkin run file.lko` or inspect it with
  `larkin decompile file.lko` in a terminal instead.
* **Completion only shows keywords** — the LSP client may still be attaching.
  Wait for `:LspInfo`, or use `<C-x><C-o>` (omnifunc fallback).
* **Duplicate diagnostics** — some Larkin builds already ship a
  `larkin.vim`; remove the duplicate `syntax/larkin.vim` copy from one of the
  runtime directories.

## 8. Known limitations

* Cross-module navigation resolves declarations, not inferred types: it needs
  a qualified name, an `import { ... }` name or an import alias, and returns
  only exported declarations. `.` completion is still not type-directed.
* Project modules found by the directory scan, package modules installed in
  `.larkin-venv`, `dependencies:` roots (`path` and already-cached git clones)
  and the bundled `stdlib/` are indexed. The LSP never clones a repository:
  a git dependency is only visible once its cached clone exists.
* Completion after `module::` is symbol-level and module-scoped (exports of
  scanned project/package/stdlib modules); it is not type-directed, and member
  completion after `.` still offers common member/method names plus buffer
  declarations.
* When a project exceeds `max_project_files` / `max_project_bytes`, or when
  `project_analysis = false`, cross-file diagnostics fall back to the current
  file and its transitive imports. `.lks` scripts are analysed as standalone
  scripts: the standard library still resolves, but no whole-project scan is
  performed for them. Cross-file analysis runs per group of open documents
  (grouped by project root or workspace root).
* The config DSL is literal-only: no expressions, interpolation, includes or
  conditionals, and its completion is key/section-based rather than semantic.
  Config files are not Larkin source and are not part of the module index.
* Tree-sitter highlighting requires a community `larkin` grammar; the shipped
  `queries/` file is optional and harmless without one.
* Syntax highlighting is pattern-based, not semantic: `::<...>` is a single
  line-local pattern (no nested `>` inside type arguments), `&mut` is matched
  wherever those two tokens appear adjacent, and `not` uses one highlight
  group for unary negation and for `is not`/`not is`; `as?` is matched as one
  token only when written contiguously; tuple indices such as `pair.0` are
  highlighted as plain numbers and are not completion items.
* Local symbols for completion are collected document-wide (not filtered by
  scope or cursor position); the LSP client filters by the typed prefix.
  Hover and `<gd>` pick the nearest preceding declaration in the file.
* The editor extension does not add language features of its own: 0.2.3
  completion/hover/definition/diagnostics for `guard`, `defer`, `is`/`as?`,
  destructuring and tuple access are whatever the installed compiler pipeline
  reports.  In particular, the document outline does not show destructured
  local bindings (they are locals, not top-level declarations), and there are
  no snippets, text objects or refactorings for the new syntax.

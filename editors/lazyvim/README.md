# Larkin for LazyVim / Neovim

This directory is the official editor extension for the Larkin language.  It
contains a [LazyVim](https://www.lazyvim.org/) plugin spec that starts the
`larkin lsp` language server, plus Vim-native syntax highlighting, filetype
settings and keyword completion.  It is updated for **Larkin v0.2.2**:
`believe` blocks, the `input` builtin, the `std::py` Python bridge, `.lks`
scripts, ISYU (`std::isyu`), `std::thread` and the new
`std::ast`/`std::time`/`std::random`/`std::path`/`std::hash`/`std::network` APIs
are recognised by syntax, completion and the language server.  `.lko` bytecode
artifacts are not source files and are intentionally kept out of the LSP.
No third-party Lua plugins beyond LazyVim's defaults (nvim-lspconfig, optionally
nvim-cmp) are required.

```
editors/lazyvim/
├── lua/plugins/larkin.lua          # LazyVim / lazy.nvim plugin spec
├── syntax/larkin.vim               # syntax highlighting (works without LSP)
├── ftplugin/larkin.vim             # commentstring, suffixesadd, omnifunc
├── autoload/larkin/omni.vim        # keyword fallback completion
└── queries/larkin/highlights.scm   # optional nvim-treesitter queries
```

## 1. Prerequisites

* Neovim 0.10+ with LazyVim (nvim-lspconfig is already part of LazyVim).
* The Larkin CLI **v0.2.2** on `PATH` (the spec runs `larkin lsp`):

  ```sh
  # from the Larkin repository root
  tools/install.sh              # symlinks bin/larkin into /usr/local/bin/larkin
  larkin --version              # should print larkin 0.2.2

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
         "$NVIM_CONFIG/ftplugin" "$NVIM_CONFIG/autoload/larkin"

cp editors/lazyvim/lua/plugins/larkin.lua        "$NVIM_CONFIG/lua/plugins/"
cp editors/lazyvim/syntax/larkin.vim             "$NVIM_CONFIG/syntax/"
cp editors/lazyvim/ftplugin/larkin.vim           "$NVIM_CONFIG/ftplugin/"
cp editors/lazyvim/autoload/larkin/omni.vim      "$NVIM_CONFIG/autoload/larkin/"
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
vim.filetype.add({ extension = { lk = "larkin", lks = "larkin" } })
```

`.lks` files are standalone scripts: they execute top-down and do not need
`fn main` or a `project.yml`. The language server treats them like normal Larkin
source for diagnostics, completion and hover.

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
    lang = "en",          -- "en" or "zh" (default: project.yml `lang`, else en)
    diagnostics = true,   -- set false to disable publishDiagnostics
  },
},
```

The diagnostic language resolves as: LSP setting → `project.yml` `lang` →
header `#let head_define::lang` → English.

## 5. What you get

| Feature | Detail |
|---|---|
| Diagnostics | `textDocument/publishDiagnostics` from the normal compiler pipeline (lexer, parser, checker) with `source = "larkin"`, the real code (`E1001`, `W0001`, …), severity and localised message. Files without a `project.yml` are checked standalone. |
| Completion | Keywords (including `believe`), type keywords, builtins (including `input`), stdlib modules (`std::io`, `std::py`, …), symbols declared in the buffer and common member/method names after `.`/`::`. Triggered on `.` and `:`. |
| Hover | Markdown help for keywords (`believe` included), types, builtins (`input` included), stdlib modules (`std::py` included), error kinds (`E`/`W`/`R`) and declared symbols. |
| Definition | Best-effort jump to the local declaration in the current file (functions, globals, locals, parameters, fields, variants). |
| Document symbols | Outline for `fn`, `let`/`mut`, `struct`, `enum`, `trait`, `impl`, `class`, `newtype`, `type` declarations and their members. |
| Signature help | Function/builtin signatures and the active parameter while typing a call. |
| Folding | Collapsible function/block/type ranges. |
| Fallback | Vim `syntax/larkin.vim` highlights without any LSP; `omnifunc=larkin#omni#complete` provides buffer keyword completion when the server is unavailable. |

The buffer is type-checked in a throw-away copy of the project (only `*.lk`,
`*.lki` and `project.yml` are copied); your working tree and build cache are
never modified.

The compiler pipeline behind the server is the v0.2.2 one, so diagnostics for
`input`, the Python bridge (`R0016` at run time) and all older language features
are reported exactly as by `larkin check`.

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
  (LazyVim enables it).  If `believe` is not highlighted but older keywords are,
  the extension directory is stale: re-copy `syntax/larkin.vim` and
  `autoload/larkin/omni.vim` from v0.2.2.
* **`.lko` files show no diagnostics** — intentional: LKO is a compiled
  hexadecimal bytecode artifact. Run `larkin run file.lko` or inspect it with
  `larkin decompile file.lko` in a terminal instead.
* **Completion only shows keywords** — the LSP client may still be attaching.
  Wait for `:LspInfo`, or use `<C-x><C-o>` (omnifunc fallback).
* **Duplicate diagnostics** — some Larkin builds already ship a
  `larkin.vim`; remove the duplicate `syntax/larkin.vim` copy from one of the
  runtime directories.

## 8. Known limitations

* Definition and hover are file-local; cross-module navigation (jump into an
  imported `.lk` file) is not implemented yet.
* Only stdlib module prefixes and document members are completed after `.`/
  `::`; full type-directed method completion needs checker annotations.
* Diagnostics for files that are unreachable from their own imports are
  computed with the open file as the entry module (matching `larkin check
  FILE`), so import paths are resolved relative to that file's directory.
* Tree-sitter highlighting requires a community `larkin` grammar; the shipped
  `queries/` file is optional and harmless without one.

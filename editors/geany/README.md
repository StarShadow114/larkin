# Geany support for Larkin

Geany 2.0+ (for custom filetypes) with the **LSP Client** plugin from
geany-plugins 2.1+ (for diagnostics, hover, signature help and completion).
No Geany patch, no third-party dependency.

```sh
sh editors/geany/install.sh
# restart Geany, then Tools -> Plugin Manager -> LSP Client
```

| File | Installed to `~/.config/geany/` |
|---|---|
| `filetype_extensions.conf` | `filetype_extensions.conf` |
| `filedefs/filetypes.Larkin.conf` | `filedefs/filetypes.Larkin.conf` |
| `filedefs/filetypes.LarkinHeader.conf` | `filedefs/filetypes.LarkinHeader.conf` |
| `plugins/lsp/lsp.conf` | `plugins/lsp/lsp.conf` (with `@LARKIN_REPO@` resolved) |
| `snippets.conf` | `snippets.conf` |

Set `GEANY_CONFIG_DIR` to install elsewhere. Re-running the script is safe;
changed user files are backed up once with a `.larkin-backup` suffix.

* **Highlighting**: `[styling=C]` + `lexer_filetype=C` (Scintilla C lexer),
  with `primary`/`secondary`/`typedefs` keyword lists mirrored from
  `editors/vscode/syntaxes/larkin.tmLanguage.json`.
* **LSP**: `[Larkin]` / `[LarkinHeader]` sections of `lsp.conf` start
  `tools/larkin-lsp`; `enable_by_default`, `use_without_project` and
  `use_outside_project_dir` keep it on for standalone files.
* **Completion**: `autocomplete_enable` in the LSP config plus the
  `[Larkin]` template snippets in `snippets.conf`.
* **Build commands**: `./bin/larkin check "%f"` and `./bin/larkin run "%f"`.

Verification: `python3 ci/geany-config.py` (also in `ci/run-tests.sh` and the
GitHub Actions `editors` job). Full details: `docs/en/geany.md` and
`docs/zh/geany.md`.

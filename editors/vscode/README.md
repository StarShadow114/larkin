# Larkin for VSCode

Larkin language support for VSCode / VSCodium (0.2.5-PreRelease1): a bundled,
dependency-free LSP client plus TextMate syntax highlighting for Larkin
sources, VirtualASM assembly and the Larkin config DSL.

> **中文**：VSCode / VSCodium 的 Larkin 扩展（0.2.5-PreRelease1）。自带零 npm
> 依赖的 LSP 客户端，负责启动 `larkin lsp` 并接管补全、诊断、跳转；另带
> Larkin、VirtualASM 与配置 DSL 的 TextMate 高亮。

## 1. Layout / 目录

```text
editors/vscode/
  package.json                     extension manifest (languages, grammars, settings, commands)
  src/extension.js                 VSCode activation, providers and document sync
  src/lsp-client.js                JSON-RPC / Content-Length framing (Node built-ins only)
  scripts/smoke.js                 end-to-end LSP smoke test
  syntaxes/*.tmLanguage.json       TextMate grammars
  language-configuration*.json     comments, brackets, auto-closing pairs
```

There are **no npm dependencies**: `dependencies` and `devDependencies` are
empty. The client is written from scratch with `node:child_process`, like the
rest of the Larkin toolchain. Only the VSCode API (`require("vscode")`) is used
by `src/extension.js`.

## 2. Install / 安装

The extension does not bundle the compiler. Install the launcher first:

```sh
./tools/install.sh                  # symlinks bin/larkin to /usr/local/bin/larkin
# or: pip install -e .              # provides the `larkin` console script
```

Then load the extension directory:

```sh
code --extensionDevelopmentPath="$(pwd)/editors/vscode" /path/to/project
# or copy editors/vscode to ~/.vscode/extensions/larkin-0.2.5
```

The extension activates on `larkin`, `vas` and `larkinconfig` files, or when a
workspace contains `project.yml` / `.config.lks`.

## 3. Starting the LSP / 启动 LSP

On activation the extension spawns `larkin lsp` and performs `initialize` →
`initialized` → `workspace/didChangeConfiguration`, then replays already-open
documents. It bridges every capability the server advertises:

| Server capability | VSCode provider |
|---|---|
| `textDocument/publishDiagnostics` | diagnostic collection (`source = larkin`, `larkin-vas`, `larkin-config`) |
| `textDocument/completion` (+ snippets) | completion items, triggers `.` `:` `<` `(` |
| `textDocument/hover` | Markdown hover |
| `textDocument/definition` | go-to-definition (cross-module by Snapshot1) |
| `textDocument/documentSymbol` / `workspace/symbol` | outline and workspace symbols |
| `textDocument/signatureHelp` | signature help, triggers `(` `,` |
| `textDocument/foldingRange` | folding ranges |

Document sync is incremental (`textDocumentSync.change = 2`), with
`didOpen`/`didChange`/`didSave`/`didClose` mapped to VSCode document events.
`initialize` advertises `snippetSupport`, so the 0.2.4 wrap-up snippets
(`fn(...)`, `&mut x`, `move x`, `together { ... }`, `task <name>`) are inserted
as real snippets.

### Settings / 配置

| Setting | Default | Meaning |
|---|---|---|
| `larkin.lsp.enabled` | `true` | Start the server; `false` leaves highlighting only. |
| `larkin.lsp.command` | `larkin` | Executable (`larkin`, an absolute launcher path, or `python3`). |
| `larkin.lsp.args` | `["lsp"]` | Use `["-m", "larkin.lsp"]` with `python3`. |
| `larkin.toolchainRoot` | `""` | Sets `LARKIN_ROOT` (0.2.5-Snapshot3) for the server process. |
| `larkin.projectRoot` | `""` | Sets `LARKIN_PROJECT`; empty uses the first workspace folder. |
| `larkin.lang` | `""` | `en` / `zh`; empty defers to `project.yml` / `LARKIN_LANG`. |
| `larkin.light` | `false` | Low-memory mode: diagnostics on save, project scanning stays on. |
| `larkin.diagnosticsOnChange` | `true` | Publish diagnostics on every change. |
| `larkin.projectAnalysis` | `true` | Cross-file project / stdlib / dependency analysis. |

**中文**：默认命令即 `larkin lsp`；若未安装到 PATH，可把
`larkin.lsp.command` 设为工具链仓库里的 `bin/larkin` 绝对路径（启动脚本会按
`LARKIN_ROOT` 解析仓库，见快照3），或设为 `python3` 且
`larkin.lsp.args` 为 `["-m", "larkin.lsp"]`（需保证 `PYTHONPATH` 指向工具链）。
`larkin.projectRoot` 会在服务端注入 `LARKIN_PROJECT`，因此从任意工作目录
打开单个文件也能解析项目配置。

Changing any `larkin.*` setting restarts the server automatically. Commands:
`Larkin: Restart Language Server` and `Larkin: Show Language Server Status`.
Server stderr and client errors go to the **Larkin Language Server** output
channel.

## 4. Highlighting / 高亮

Three TextMate grammars are contributed:

* **`source.larkin`** (`.lk`, `.lks`): `#` / `//` / `/* */` comments, `///`
  documentation comments, `#cfg` / `#let` directives, raw/triple/single/double
  quoted strings, hex/binary/decimal/float literals, control and declaration
  keywords (including `async` / `await`, `move`, `team` / `together` / `share`,
  `guard`, `defer`, `finally`, `const` / `static` / `switch` / `case` /
  `default` / `where`), word operators, interpolated `$"...{expr}..."` strings,
  primitive types and
  `Type::Subcategory`, builtins, `&mut` borrows, `::<T>` turbofish, function
  names, attributes and operators.
* **`source.vas`** (`.vas`): opcodes (including `CALL_LK`), `r0`–`r15` / `sp` /
  `pc` / `fp` registers, labels, immediates, comments.
* **`source.larkinconfig`** (`.lkc`, `.lkconfig`, `.config.lks`): keys,
  `task <name>`, strings, booleans/numbers, comments and punctuation.

Language configurations provide comment toggling, bracket matching and
auto-closing pairs. As with the Vim syntax file, arbitrary-depth **nested**
block comments are beyond what a regex grammar can express; the first `*/`
closes the region.

**中文**：高亮覆盖 0.2.4/0.2.5 新增语法（`async`/`await`、`move`、`&mut`、
`::<T>`、文档注释），并补齐 `.vas` 与 `.lkc` 文件类型。预发布 1 追加
`const`/`static`/`switch`/`case`/`default`/`where` 关键字与 `$"..."` 插值
区域，`{}` 内表达式按普通语法着色。跳转、补全与诊断由
同一个 `larkin lsp` 进程提供，不需要另外安装扩展。

## 5. Verification / 验证

```sh
node --check src/extension.js
node --check src/lsp-client.js
node scripts/smoke.js          # real `larkin lsp`: initialize, didOpen, completion, hover, symbols, folding
```

`scripts/smoke.js` is also invoked by the repository's integration tests. It
requires `python3` and the Larkin checkout on `PYTHONPATH`; set
`LARKIN_LSP_COMMAND` / `LARKIN_LSP_ARGS` to point at a different server.

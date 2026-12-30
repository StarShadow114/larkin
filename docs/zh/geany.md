# Geany 支持

Geany 是继 [LazyVim](../../editors/lazyvim/README.md) 与
[VSCode](../../editors/vscode/README.md) 之后的第三条编辑器线。全部内容都在
`editors/geany/`，由一个幂等脚本一次装好；不需要改 Geany 源码，也不引入
第三方依赖。

## 1. 安装

```sh
sh editors/geany/install.sh
# 或使用非默认配置目录：
GEANY_CONFIG_DIR=/path/to/geany-config sh editors/geany/install.sh
```

脚本会写入 `~/.config/geany/`：

| 文件 | 作用 |
|---|---|
| `filetype_extensions.conf` | 把 `*.lk`、`*.lks`、`*.config.lk` 绑到 `Larkin`，`*.lki` 绑到 `LarkinHeader` |
| `filedefs/filetypes.Larkin.conf` | 语法高亮与构建命令 |
| `filedefs/filetypes.LarkinHeader.conf` | 配套头文件的高亮 |
| `plugins/lsp/lsp.conf` | LSP Client 的服务器定义 |
| `snippets.conf` | 编辑器侧模板补全 |

覆盖已有用户文件前会备份一份 `*.larkin-backup`；重复运行不会有任何变化。
重启 Geany 并启用 **Tools → Plugin Manager → LSP Client**。

## 2. 语法高亮

Geany 的自定义文件类型必须借用现有 Scintilla lexer 才能高亮，因此
`filetypes.Larkin.conf` 声明 `[styling=C]` 与 `lexer_filetype=C`，由 C lexer
给出关键字、数字、字符串、字符、运算符、`//`、`///`、`/* */` 注释以及
`#let` / `#cfg` 指令的真实样式。

`primary` 与 `secondary` 关键字表与 VSCode TextMate 语法取自同一份权威表，
0.2.5 语法面的 52 个关键字（声明、控制流、字运算符、async、类型约束、
契约）全部覆盖；`typedefs` 补上内置类型名。`ci/geany-config.py` 会与
`editors/vscode/syntaxes/larkin.tmLanguage.json` 逐项核对，出现漂移即失败。

`[build_settings]` 把 `./bin/larkin check "%f"` 设为编译命令，
`./bin/larkin run "%f"` 设为运行命令。

## 3. LSP

Geany 的 **LSP Client** 插件（geany-plugins 2.1+）读取
`plugins/lsp/lsp.conf` 的 `[Larkin]` 与 `[LarkinHeader]` 段——段名必须与
Geany 内部文件类型名一致。`cmd` 指向 `tools/larkin-lsp`，即 `larkin lsp`
的无依赖 stdio 启动器；`install.sh` 会把 `@LARKIN_REPO@` 占位符替换成
当前 checkout 的绝对路径。

`[all]` 里的 `enable_by_default=true` 免去逐项目启用；
`use_without_project` 与 `use_outside_project_dir` 让独立文件也能起服务。
`project_root_marker_patterns` 把 `*.config.lk`、`project.yml`、
`pyproject.toml`、`.git` 识别为项目根。诊断走的是 VSCode 扩展同一套
项目感知服务器。

## 4. 补全

补全分两层：

* **LSP 自动补全** —— `[all]` 与 `[Larkin]` 的 `autocomplete_enable=true`，
  由服务器提供关键字、内置函数、`module::` 导出与签名帮助。
* **编辑器片段** —— `snippets.conf` 的 `[Larkin]` 段为 `fn`、`main`、
  `let`、`mut`、`if`、`match`、`while`、`for`、`class`、`struct`、`enum`、
  `impl`、`trait`、`guard`、`pre`、`post`、`extern`、`config` 提供模板，
  带 `%cursor%` 占位与 `\n` / `\t` 展开。

## 5. 验证

`python3 ci/geany-config.py` 校验与语法表的关键字一致性、文件类型与 LSP
段结构、片段语法、替换后的服务器命令，并在临时配置目录里做一次真实的
幂等安装。它接入 `ci/run-tests.sh` 与 GitHub Actions 的 `editors` job。

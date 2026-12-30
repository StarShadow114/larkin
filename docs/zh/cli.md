# 命令行接口

`larkin` 启动脚本是 `python3 -m larkin` 的薄封装。每个子命令都接受项目路径，进程总是以
文档规定的退出码结束。

## 1. 用法概要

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

`PATH` 默认为 `.`，含义是：

* **项目根目录**——包含 `project.yml` 的目录；或
* **`.lk` 文件**——视为入口文件；其所在目录成为源码根目录，模块路径相对它解析。

## 2. 通用选项

| 选项 | 取值 | 含义 |
|---|---|---|
| `--lang` | `en`、`zh` | 诊断语言。覆盖 `project.yml`、`LARKIN_LANG` 与区域设置。 |
| `--color` | `auto`、`always`、`never` | 诊断信息与 `debug` 界面的 ANSI 上色策略，默认 `auto`，仅在 TTY 下上色；`NO_COLOR` 与 `TERM=dumb` 会禁用。 |
| `--verbose` | 标志 | 更多进度信息（`build`/`check` 的缓存命中/未命中）。 |
| `--contract-level` | `ignore`、`observe`、`enforce` | 契约检查级别（0.2.5-PreRelease2），默认 `enforce`；也可通过 `LARKIN_CONTRACT_LEVEL` 设置。 |
| `--help` | 标志 | 用法摘要。 |
| `--version` | 标志 | 编译器版本，输出为 `larkin <version>`（当前为 `larkin 0.2.5`）。 |

语言解析顺序是 `--lang`、`project.yml` 的 `lang:`、`LARKIN_LANG`、区域设置、英文。不支持
的 `--lang` 值是用法错误（退出码 2）；`project.yml` 中不支持的 `lang:` 是配置错误
E0603。

当 `project.yml` 在 `packages:` 下声明第三方包时，`build`、`run`、`check`、`test`、
`debug`、`lko` 与 `nestle` 会在编译前通过 `lmm` 确保这些包就绪：缺失或版本不符的包会
自动下载安装，而已按所需版本与校验和安装好的包不需要网络。失败以 `E1201`–`E1206` 报告；
见第 14 节与 [lmm.md](lmm.md)。

## 3. `larkin build`

```sh
larkin build [PATH] [--verbose] [--release] [--target vm|native|elf] [--emit-lko PATH]
```

编译项目，并写出 `project.yml` 中 `output` 指定的输出文件。

* `--target vm`（默认）——由虚拟机执行的字节码包。
* `--target native`——自包含的可执行 Python zipapp：嵌入虚拟机与编译后的字节码，带
  shebang，可以直接运行。它**不是机器码**，目标机器仍需要 Python 3.12+。可执行文件会把
  项目的 `lang:` 烘焙进产物，使运行时错误消息使用相同语言；运行时 `LARKIN_LANG` 可覆盖
  它，`NO_COLOR` 可关闭 ANSI 颜色。
* `--target elf`——真实的 ELF 启动器，内嵌同样的 zipapp 负载并执行系统 `python3`；构建
  需要 `PATH` 上有 `cc`/`gcc`，运行需要 `python3`。它仍在虚拟机上运行字节码，**不是**
  机器码。
* `--release`——请求用于分发的优化构建。具体优化级别由编译器决定；发布产物不需要调试
  信息。
* `--verbose`——每个编译单元打印一行，例如：

```text
[miss] main      (source changed)
[hit ] util::math
[hit ] util::str
wrote build/hello
```

`[hit ]` / `[miss]` 行是增量缓存报告，见
[incremental-build.md](incremental-build.md)。

`build` 不执行程序；执行请用 `run`。

## 4. `larkin run`

```sh
larkin run [PATH]
larkin run [PATH] [--lang en|zh]
larkin run [PATH] [--target vm|native|elf]
```

编译项目（复用增量缓存）并立即在虚拟机中执行。`--target` 与 `build` 一样接受 `vm`、
`native` 或 `elf`。当 `PATH` 是 `.lko` 文件，或以 `LKO1` 魔数开头时，直接执行已经链接好的
字节码而不重新编译（见第 10 节）。

`main` 可以不接收参数，也可以接收一个 `[Str]` 参数。`--` 之后的内容会转发给该参数
（也可通过 `std::sys::args()` 获取）：

```sh
larkin run app.lk -- one two
```

```larkin
fn main(argv: [Str]) -> Void {
    println(str(len(argv)))   // 2
    println(argv[0])          // one
}
```

`run` 以程序的结果作为退出状态：成功为 `0`，编译错误或运行时错误为 `1`。运行时错误会打印
诊断（例如 `R0001`），并附完整调用栈，包含函数名与源码位置。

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

运行完整前端——词法分析、解析、模块发现、名字解析、类型检查——但在字节码生成前停止。除
缓存条目外不向磁盘写任何内容。这是验证改动最快的方式，也是编辑器集成应调用的命令。

退出码 `1` 表示至少报告了一个错误。除非启用 `compiler.warnings_as_errors`，否则仅有警告
不会让 `check` 失败。

## 6. `larkin fmt`

```sh
larkin fmt [PATH] [--check] [--write]
```

按项目的格式化规则（默认 4 空格缩进，可在 `project.yml` 的 `format:` 下配置）格式化源码。

* 不带标志时，单个 `.lk` 文件的格式化结果写到标准输出。
* `--write` 就地重写文件。
* `--check` 不写文件；如果有文件会改变则以 `1` 退出。适用于 CI。

格式化器是标记/行保留的：注释与有意保留的空行都会保留，只规范空白与可选的末尾逗号。
`fmt --check` 以 `1` 退出不是编译错误，只表示“格式不一致”。

## 7. `larkin test`

```sh
larkin test [PATH]
```

在 `test.dir`（默认 `tests/`）下发现匹配 `test.pattern`（默认 `*_test.lk`）的测试模块，
收集带 `@test` 注解的函数，并在虚拟机中运行。

```larkin
@test
fn addition_works() -> Void {
    assert(add(2, 2) == 4, "2 + 2 must be 4")
}
```

测试在返回运行时错误或 `assert` 失败时判定失败。任一测试失败则进程退出码为 `1`，否则为
`0`。测试是普通函数：没有参数，返回类型为 `Void`；运行器按名字报告每个测试。

## 8. `larkin new`

```sh
larkin new NAME
```

创建项目目录 `NAME`，其中包含 `project.yml` 与带最小 `main` 的 `src/main.lk`。它拒绝覆盖
已存在的目录，也不编译任何内容。

## 9. `larkin dump-tokens` 与 `larkin dump-ast`

```sh
larkin dump-tokens FILE
larkin dump-ast FILE
```

调试辅助工具。`dump-tokens` 打印词法分析结果——标记种类、确切源码文本、适用时解码后的
字面量值，以及源码位置——每行一个标记。`dump-ast` 打印单个文件的解析语法树。两者都接受
单个 `.lk` 文件，而不是项目。

这些命令面向编译器开发，不属于稳定的用户接口，但在报告解析器缺陷时其输出很有用。

## 10. LKO、Nestle 与 FlowerLarkin

```sh
larkin lko [PATH] [-o OUT] [--stdout]
larkin nestle [PATH] [-o OUT] [--key KEY] [--no-strip-debug] [--no-mangle] [--no-junk]
larkin decompile FILE [-o OUT] [--asm] [--no-restore-names]
larkin flowerlarkin FILE     # decompile 的别名
```

* `lko` 编译项目（或单个 `.lk` 文件）并写出文本十六进制 `.lko` 字节码容器。
  不给 `-o` 时输出为源码/项目旁的 `<name>.lko`；`--stdout` 写到标准输出。
* `nestle` 写出混淆容器：默认去除调试信息、混淆函数名并加密 payload。它是
  威慑层，不是安全保护。
`nestle` 从目标项目的 `nestle:` 节读取规则；`--key`、`--[no-]strip-debug`、`--[no-]mangle`、`--[no-]junk` 与 `--[no-]encrypt` 可覆盖单个字段。
* `decompile`（FlowerLarkin）从 `.lko` 重建伪源码；`--asm` 精确打印反汇编，
  `--no-restore-names` 保留 Nestle 混淆名。
* `larkin run FILE.lko` 与 `larkin debug FILE.lko` 直接运行/调试字节码；
  校验和会拒绝损坏容器。

格式、命令与限制见 [v0.2.2](version/v0.2.2.md)。

## 11. 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 成功。对 `run` 而言表示程序结束且没有运行时错误。 |
| `1` | 编译错误、运行时错误、`fmt --check` 发现差异，或测试失败。 |
| `2` | 用法错误：未知子命令或选项、缺少必需参数、不支持的 `--lang` 值、路径不可读。 |
| `3` | 编译器内部错误（Larkin 自身的缺陷），消息会提示你上报。 |

配置错误（例如缺少 `project.yml`（E0601）、配置值无效（E0603）、入口文件缺失（E0604））
会作为诊断报告并使用退出码 `1`：命令行本身是合法的，是项目不合法。

## 12. 环境变量

| 变量 | 作用 |
|---|---|
| `LARKIN_LANG` | 当 `--lang` 与 `project.yml` 未决定语言时使用的诊断语言。 |
| `LARKIN_MESSAGES_DIR` | 包含 `en.yml` 与 `zh.yml` 的替代目录（测试与打包使用）。 |
| `LARKIN_ROOT` | Larkin 工具链仓库根（0.2.5-Snapshot3）。`bin/larkin` 与 `bin/lmm` 用它代替写死的 `~/codes/larkin` 路径，未设置时回退到启动脚本所在目录；`larkin doc` 用它定位随工具链提供的 `docs/` 目录。 |
| `LARKIN_PROJECT` | 用户项目根（或配置文件）。替代项目类子命令 `path` 的隐式 `.` 默认值，使 `larkin check`、`config`、`task`、`doc` 等可从任意工作目录运行。显式传入的 `path` 始终优先。 |
| `LARKIN_CONTRACT_LEVEL` | 未传 `--contract-level` 时使用的契约级别（0.2.5-PreRelease2）；参与增量缓存键。 |
| `NO_COLOR` | 只要设置了（包括空字符串），即使 TTY 上也禁用 ANSI 颜色。 |
| `TERM` | `TERM=dumb` 在 `auto` 模式下禁用颜色。 |
| `LC_ALL`、`LC_MESSAGES`、`LANG` | 回退到英文之前最后使用的区域设置信号。 |

## 13. 典型会话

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

## 14. `larkin lmm` 与独立的 `lmm` 命令

```sh
larkin lmm <command> [arguments] [options]
lmm <command> [arguments] [options]          # 若 PATH 上有 bin/lmm
python3 -m larkin.lmm <command> [arguments]  # 直接运行模块
```

`larkin lmm ...` 把 `lmm` 之后的全部参数转交给 Larkin 模块管理器，它同时也是独立命令
`lmm`（`bin/lmm`）。它也会响应放在命令之前的 `larkin` 的 `--lang` 与 `--color`。命令：

| 命令 | 用途 |
|---|---|
| `install` | 让 `.larkin-venv` 与项目的 `packages:` 同步（安装、更新、清理）。 |
| `add <name>[@version] [--registry URL]` | 在 `project.yml` 中添加或更新包并安装。 |
| `remove <name>`（别名 `rm`、`uninstall`） | 从 `project.yml` 与环境移除包。 |
| `list` | 列出已安装的包（仅本地，不访问网络）。 |
| `search [query]` | 搜索注册表索引。 |
| `info <name>[@version]` | 显示包的注册表信息。 |
| `pack [path] [-o OUT]` | 从包项目构建确定性的 `.lm` 归档。 |
| `publish [path] [--file PKG.lm] [--dry-run] [--force] [--token TOKEN] [--registry URL] [-m MESSAGE]` | 把包发布到注册表（GitHub PR 或本地目录）。 |

全局选项：`--project/-C PATH`、`--registry URL`、`--venv PATH`、`--lang en|zh`、
`--color auto|always|never`、`--json`、`--token TOKEN`、`--version`、`--help`。
`--token` 或 `GITHUB_TOKEN` / `GH_TOKEN` 环境变量为 `publish` 提供 GitHub API 令牌。
`lmm` 把诊断（`E1201`–`E1206`）输出到标准错误，成功退出 `0`、失败退出 `1`、用法错误
退出 `2`。包格式、配置、注册表布局与自动安装见 [lmm.md](lmm.md)。

## 15. `larkin lsp`

```sh
larkin lsp
```

在 stdin/stdout 上使用 LSP JSON-RPC（Content-Length 帧）运行语言服务器，供内置的
LazyVim/Neovim 扩展等编辑器使用。它扫描项目目录与内置标准库，叠加打开的缓冲区，解析
`.larkin-venv` 中已安装的声明包，并在打开/保存时按文件发布 `E…`/`W…` 诊断；它是常驻
服务，在 stdin 关闭时退出。见 [v0.2.4.md](version/v0.2.4.md) 与
[editors/lazyvim/README.md](../../editors/lazyvim/README.md)。

## 16. `larkin task` 与调试器上色

`larkin task <name>` 执行最近的 `project.yml`（从当前目录向上查找）中 `task:` 块定义的命名
命令。命令是 shell 字符串，以项目根目录为工作目录执行，因此命令内的相对路径都相对项目解析：

```yaml
task:
  hello: ./bin/larkin run examples/hello/src/main.lk
  check:
    command: ./bin/larkin check .
    description: 类型检查整个项目
```

* `larkin task` 或 `larkin task --list` 列出可用任务（带可选的 `description`）并以 `0` 退出。
* `larkin task hello` 运行该任务；额外参数会被 shell 转义后追加到命令末尾，因此
  `larkin task check -- --verbose` 可用。
* 任务的退出状态就是 `larkin task` 的退出状态。未知任务名、找不到 `project.yml` 或配置错误
  会在标准错误上报告，并以 `1` 退出。
* 任务是配置而不是语言语法：不参与编译与缓存，也不影响 `build`/`run`/`check`。校验规则见
  [project-config.md](project-config.md) 第 9 节。

`debug` 子命令现在遵循与诊断相同的 `--color` 策略。使用 `--color always`（或 TTY 下的
`auto`）时，调试器会为启动横幅、停顿标题、当前源码行、`(larkin)` 提示符、断点消息、
`list` 的当前行标记以及 `disassemble` 中的 `=>` 指令上色。`--color never`、`NO_COLOR`、
`TERM=dumb` 与管道（非 TTY）下的 `auto` 保持纯文本，因此
`printf 'quit\n' | larkin debug app.lk` 这类脚本化会话的输出完全不变。

## 17. `larkin config`

查看、校验或转换生效的项目配置。支持 `project.yml` 与配置 DSL
（`*.config.lk`、`.lkc`、`.lkconfig`、`.config.lks`）；阶段七起 `*.config.lk`
是项目根的权威写法，`project.yml` 是其生成的兼容视图：

```sh
larkin config                  # 以 YAML 打印生效配置
larkin config --check          # 只校验
larkin config --json           # 输出 JSON
larkin config --emit out.yml   # 同时写出 project.yml 风格的 YAML
larkin config path/to/project  # 指定其他项目根
```

`--check` 输出 `config ok: <name> (<config file>)`，`--emit` 在 stderr 报告写出文件。
配置诊断使用常规渲染器；DSL 语法错误为 E0603。见
[project-config.md](project-config.md#14-larkin-配置-dsllkc--configlks)。

## 18. `larkin doc`

0.2.5-Snapshot3 新增。把工具链文档与所有已安装 lmm 包的文档链接到项目的 `docs/` 目录：

```sh
larkin doc                    # <项目根>/docs/larkin-docs
larkin doc --check            # 只报告计划，不写入
larkin doc --json             # 以 JSON 输出计划
larkin doc --force            # 替换失效链接 / 空目录
larkin doc path/to/project
```

| 链接 | 指向 |
|---|---|
| `docs/larkin-docs` | 工具链的双语 `docs/` 目录（`LARKIN_ROOT/docs`，否则为 `larkin` 包旁的仓库 `docs/`）。 |
| `docs/larkin-mod-docs/<name>` | `<name>` 的已安装包目录；仅处理含 `README.md` 和/或 `docs/*.md` 的有效已安装包。 |

链接为绝对符号链接，因此从其他工作目录打开项目仍然有效。重复执行是幂等的
（`unchanged`）。已有的普通文件与非空目录绝不会被覆盖：会报告为 `conflict`，
`--force` 只替换失效符号链接与空目录。`--check` 只报告
`planned` / `unchanged` / `conflict`，不创建任何内容。缺少项目配置、找不到工具链
文档或不支持符号链接时报错并退出 1。

## 19. VSCode / VSCodium 扩展

0.2.5-PreRelease1 新增。`editors/vscode/` 是带零 npm 依赖 LSP 客户端
（`src/lsp-client.js`、`src/extension.js`）的 VSCode 扩展：启动 `larkin lsp`，
发送 `initialize` / `initialized` 与 `larkin` 设置，回放已打开文档，并把诊断、
片段补全、hover、跳转、文档/工作区符号、签名帮助与折叠映射到 VSCode 提供者。
TextMate 语法覆盖 Larkin、`.vas` 与配置 DSL。设置项（`larkin.lsp.command`、
`larkin.lsp.args`、`larkin.toolchainRoot`、`larkin.projectRoot`、`larkin.lang`、
`larkin.light` 等）见[扩展 README](../../editors/vscode/README.md)。
不需要 npm 包；编译器不随扩展打包。

## 20. `larkin repl` 与契约级别（0.2.5-PreRelease2）

```sh
larkin repl [--contract-level ignore|observe|enforce]
```

启动即时编程环境。每次提交都走正常编译流程并立即执行；声明（`let`、`mut`、`fn`、
`const` 等）成为模块级绑定，整个会话内一直可见，末尾表达式会用
`println(str(...))` 回显。输入不完整（大括号、圆括号或方括号未闭合）时会在下一行
继续，某一行报错也不会终止会话。

元命令：`:help`、`:quit` / `:q`、`:reset`（清空历史）、`:history`、`:dump`（显示下次
提交所用的源码）、`:load 文件`、`:contract 级别`（运行时切换级别）。

契约检查采用 C++26 风格的三档：

| 级别 | 行为 |
|---|---|
| `ignore` | 完全不生成 `ASSERT` 字节码。 |
| `observe` | 违规记录到 `VM.contract_violations`，执行继续。 |
| `enforce` | 条件为假时抛出运行时诊断 `R0018`（默认）。 |

该级别参与增量缓存键，因此切换级别会使相关单元重编一次，属预期行为。函数签名上的
`pre` / `post` 子句与 `contract_assert` 语句共用同一级别。

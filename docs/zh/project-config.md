# 项目配置（`project.yml`）

每个项目根目录都有一个 `project.yml`。该文件由 Larkin 内置的 YAML 子集解析器解析。块式
写法总是可用；**单行流式集合**（如 `{}`、`[]`、`{a: 1, b: 2}`、`[1, 2]`，包括嵌套）
也受支持，但跨多行的流式集合、锚点、别名、标签、多文档以及制表符不受支持。制表符被拒绝，
因为它会让缩进产生歧义。

缺少 `project.yml` 是 **E0601**。YAML 语法错误是 **E0611**，会给出所在行、列与 YAML
路径。未知字段是 **W0601** 警告而非错误，因此较新的配置仍可被较旧的编译器读取。

## 1. 完整参考

```yaml
name: my-project
version: 0.2.5-PreRelease2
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

上面的示例就是省略字段时 Larkin 采用的全部默认值。`output` 的默认值是 `build/<name>`，
因此示例中的值假设 `name: my-project`。`authors: []` 与 `dependencies: {}` 是空集合
默认值的显式写法。

## 2. 顶层字段

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `name` | 字符串 | 目录名 | 项目名，供 `new` 与默认 `output` 使用。 |
| `version` | 字符串 | `"0.2.5-PreRelease2"` | 自由格式的版本号，记录在生成的产物中。 |
| `authors` | 字符串序列 | `[]` | 仅元数据；没有作者时可省略。 |
| `description` | 字符串 | `""` | 仅元数据。 |
| `lang` | `en` 或 `zh` | `en` | 诊断语言，`--lang` 可覆盖；其他值是 **E0603**。 |
| `entry` | 路径（字符串） | `src/main.lk` | 根模块，必须存在（**E0604**）。可以是 `.lks` 脚本，此时无需 `main`，从上到下执行。 |
| `output` | 路径（字符串） | `build/<name>` | 输出文件路径，必须能作为文件使用（**E0605**）。 |
| `dependencies` | 映射 | `{}` | 外部源码依赖，见下文；没有依赖时可省略。 |
| `packages` | 映射 | `{}` | 由 `lmm` 安装的第三方注册表包；见 [lmm.md](lmm.md)。 |
| `lmm` | 映射 | 见表格 | 包管理器设置（注册表、环境目录、超时）。 |
| `compiler` | 映射 | 见表格 | 代码生成选项。 |
| `incremental` | 映射 | 见表格 | 缓存行为。 |
| `format` | 映射 | 见表格 | 格式化器选项。 |
| `test` | 映射 | 见表格 | 测试发现。 |
| `nestle` | 映射 | 见表格 | `larkin nestle` 使用的混淆规则。 |
| `task` | 映射 | `{}` | 由 `larkin task <name>` 执行的命名命令；见第 9 节。 |

字段的 YAML 类型错误（例如布尔位置写了带引号的字符串）是 **E0602**，其参数为点分 YAML
路径、期望类型与实际类型。消息中的类型词是 `string`、`integer`、`boolean`、`float`、
`sequence`、`mapping` 或 `null`。

字段类型可接受但取值不允许时是 **E0603**，会报告路径、被拒绝的值与期望的集合/范围。

## 3. `compiler`

| 字段 | 类型 | 默认值 | 允许值 | 错误 |
|---|---|---|---|---|
| `optimization` | 整数 | `2` | `0`–`3`；计入缓存键。v0.1 的 VM 后端不做字节码级优化，因此该级别暂不影响生成结果 | 越界 **E0603** |
| `debug_info` | 布尔 | `true` | `true`、`false`；为 `false` 时字节码行号表清零，运行期堆栈位置回退为 `1:1` | 非布尔 **E0602** |
| `warnings_as_errors` | 布尔 | `false` | `true`、`false` | **E0602** |
| `target` | 字符串 | `vm` | `vm`、`native`、`elf` | 其他值 **E0603** |

`target: vm` 产由虚拟机运行的字节码包。`target: native` 产自包含的可执行 Python
zipapp，其中嵌入虚拟机与字节码；它不是机器码，运行时需要 Python 3.12+。
`target: elf` 产携带同样 zipapp 负载的真实 ELF 启动器；构建时需要 `cc`/`gcc`，生成的
可执行文件仍会执行系统 `python3`（运行的是虚拟机上的字节码，而不是机器码）。见
[cli.md](cli.md) 与 [faq.md](faq.md)。

命令行上的 `--target` 与 `--release` 是本次调用的覆盖项，不会改写 `project.yml`。

## 4. `incremental`

| 字段 | 类型 | 默认值 | 允许值 | 错误 |
|---|---|---|---|---|
| `enabled` | 布尔 | `true` | `true`、`false` | **E0602** |
| `cache_dir` | 路径（字符串） | `.larkin-cache` | 任意可写路径 | 非字符串 **E0602** |
| `lock_timeout_ms` | 整数 | `5000` | 正整数（毫秒） | `<= 0` 时 **E0603** |

`enabled` 为 `false` 时不读写缓存，每次构建都是完整构建。缓存目录按需创建。
`lock_timeout_ms` 是构建等待缓存锁的时间，超时以 **E0610** 失败；持有进程已不存在的
过期锁会被清理并报告 **W0610**。完整机制见
[incremental-build.md](incremental-build.md)。

## 5. `format`

| 字段 | 类型 | 默认值 | 允许值 | 错误 |
|---|---|---|---|---|
| `indent` | 整数 | `4` | 正整数（空格数） | 非正 **E0603** |
| `max_width` | 整数 | `100` | 正整数（列数） | 非正 **E0603** |
| `trailing_comma` | 布尔 | `true` | `true`、`false` | **E0602** |

`indent` 控制块缩进。`max_width` 是建议值：格式化器尽量让行保持在该宽度内，但绝不会拆开
标记。`trailing_comma` 为 `true` 时会为多行的列表类结构补上末尾逗号。

## 6. `test`

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `dir` | 路径（字符串） | `tests` | 扫描测试模块的目录，相对项目根目录。 |
| `pattern` | 字符串 | `*_test.lk` | 选取测试文件的类 glob 后缀模式。 |

`larkin test` 会运行匹配文件中所有 `@test` 函数，任一失败则退出码为 `1`。测试发现只用于
`larkin test`；`build` 与 `run` 忽略 `test.dir`，也不会编译仅用于测试的文件，除非它们被
导入。

## 7. `nestle`

`nestle:` 节保存项目的混淆规则。`larkin nestle` 会自动读取；命令行参数可覆盖
单个字段。

| 字段 | 类型 | 默认值 | 含义 |
|---|---|---|---|
| `output` | 路径（字符串） | `build/<name>.nestle.lko` | 默认输出路径（相对项目根）。 |
| `key` | 字符串 | `""` | XOR 密钥；为空时在混淆时随机生成。 |
| `encrypt` | 布尔 | `true` | 加密压缩 payload（Nestle 层）。 |
| `strip_debug` | 布尔 | `true` | 移除源码路径、行表与局部变量名。 |
| `mangle` | 布尔 | `true` | 一致地重命名用户函数。 |
| `junk` | 布尔 | `true` | 追加死垃圾函数。 |
| `junk_count` | 整数 | `1` | 垃圾函数数量（0–64）。 |

示例：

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

每次调用也可以覆盖规则，例如 `larkin nestle . --no-strip-debug` 得到可调试
构建。Nestle 是威慑层，不是安全保护；见 [v0.2.2](version/v0.2.2.md)。

## 8. 源码依赖与包

### 8.1 源码依赖

依赖是**源码依赖**：解析为包含自身源码树的目录，其模块可以被导入。

```yaml
dependencies:
  util:
    path: ../shared/util
  colors:
    git: https://example.com/colors.git
    tag: v1.2.0
```

每个依赖条目必须有且只有一种来源：

| 键 | 类型 | 含义 |
|---|---|---|
| `path` | 路径（字符串） | 本地目录，相对项目根目录解析。 |
| `git` | 字符串（URL） | Git 仓库地址。 |
| `tag` | 字符串 | 检出的版本，只在配合 `git` 时有意义。 |

依赖条目格式错误（没有来源、同时有 `git` 与 `path`、或 git 依赖缺少 `tag`）会以
**E0603** 报告，并给出出错键的点分路径。拉取/解压后的目录布局与普通项目相同：包含
`project.yml` 与源码树。

源码依赖（`dependencies:`）与注册表包（`packages:`）是两套独立机制，同一个名字不能同时
出现在两处（**E0603**）。准备用 `lmm pack` 发布的包项目完全不能声明 `dependencies:`
（**E1203**，请改用 `packages:`）。

### 8.2 第三方包（`packages`）

`packages:` 声明由 `lmm` 从注册表安装的包；完整指南见 [lmm.md](lmm.md)。

```yaml
packages:
  mathx: "1.0.0"
  textkit: {version: "2.0.0", registry: "file:///path/to/registry"}
```

| 写法 | 含义 |
|---|---|
| `mathx: "1.0.0"` | 要求精确版本 `1.0.0`。 |
| `mathx: "*"` 或 `mathx: latest` | 要求在安装时注册表中列出的最高版本。 |
| `mathx: {version: "1.0.0", registry: "URL"}` | 要求从包级注册表获取 `1.0.0`；`version` 可省略（`*`）。 |

规则与诊断：

* 包名必须匹配 `[a-z][a-z0-9_]*`；非法包名是 **E0603**。
* 版本要求是精确版本、`*` 或 `latest`；非字符串要求是 **E0602**，其他字符串是
  **E0603**。
* 包级映射只接受 `version` 与 `registry`；`registry` 为空或非字符串分别是 **E0603** /
  **E0602**，未知键是 **W0601** 警告。
* 同一个名字同时出现在 `packages` 与 `dependencies` 中是 **E0603**。
* 已声明的包会在 `build`、`run`、`check`、`test`、`debug`、`lko` 与 `nestle` 之前
  （以及 LSP 项目索引中）自动安装到环境目录；缺失或无效的包会产生 **E1201–E1206**
  （见 [lmm.md](lmm.md) 第 12 节）。

### 8.3 包管理器设置（`lmm`）

| 字段 | 类型 | 默认值 | 含义 | 错误 |
|---|---|---|---|---|
| `registry` | 字符串（URL 或目录） | `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main` | 用于查找与下载包的注册表。 | **E0602** 非字符串；**E0603** 为空 |
| `venv` | 路径（字符串） | `.larkin-venv` | 项目环境目录；相对项目根，也可为绝对路径。 | **E0602** 非字符串；**E0603** 为空 |
| `timeout` | 数值（秒） | `20` | 网络与环境锁超时；必须为正数。 | **E0602** 非数值；**E0603** `<= 0` |

`lmm` 下的未知键是 **W0601** 警告。注册表与环境也可以在每次调用时用 `--registry` /
`--venv`，以及环境变量 `LMM_REGISTRY`、`LMM_VENV` 与 `LMM_TIMEOUT` 覆盖（命令行优先，
其次环境变量，其次 `project.yml`，最后默认值）；见 [lmm.md](lmm.md) 第 3.3 节。

## 9. 命名任务（`task`）

`task:` 映射为 `larkin task <name>` 声明命名 shell 命令，可省略，默认 `{}`。每个键是任务名，
须匹配 `[A-Za-z_][A-Za-z0-9_-]*`，非法名称报 **E0603**。每个值可以是：

* **命令字符串** —— 最简写法，如 `hello: ./bin/larkin run src/main.lk`；
* **映射** —— 含必填的 `command`（非空字符串）与可选的 `description`（字符串，由
  `larkin task --list` 显示）。未知键报 **W0601**，缺少 `command` 报 **E0603**，值既不是
  字符串也不是映射时报 **E0602**。

命令通过 shell 执行，工作目录为项目根目录；额外的 CLI 参数会被 shell 转义后追加，命令的退出
状态即 `larkin task` 的退出状态。任务仅是配置：不触碰编译器、增量缓存，也不影响
`build`/`run`/`check`。命令行行为见 [cli.md](cli.md) 第 16 节。

## 10. YAML 子集规则

配置解析器支持：

* 块式映射与块式序列，用空格缩进嵌套；
* **单行流式映射与序列**，例如 `{}`、`[]`、`{optimization: 3, debug_info: true}`、
  `[1, 2]`，包括嵌套；
* 普通、单引号与双引号标量；
* 块标量 `|`、`|-`、`|+`、`>`、`>-`、`>+`；
* 位于行首或空白之后的 `#` 注释；
* 空行与 `---` 文档标记。

它有意拒绝：

| 特性 | 诊断 |
|---|---|
| 制表符缩进 | **E0611**（`tabs are not allowed for indentation`） |
| 跨多行的流式集合 | **E0611** |
| 锚点/别名，如 `&x` / `*x` | **E0611**（`anchors and aliases are not supported`） |
| 标签，如 `!Thing` | **E0611**（`tags are not supported`） |
| 多个文档（第一个之后还有 `---` 内容） | **E0611** |
| 重复键 | **E0611**（`duplicate key`） |
| 错误缩进 | **E0611**（`unexpected indentation`） |

标量会做类型推断：`true`/`false`（以及 `yes`/`no`、`on`/`off`）是布尔，连续数字是整数，
带小数点或指数的形式是浮点，`null`/`~` 是空值，其他都是字符串。要强制为字符串请加引号：
`version: 1.0` 会被读成浮点，`entry: 123` 会被读成整数，因此需要文本时应写
`version: "1.0"`、`entry: "123"`。

## 11. 最小可用文件

```yaml
name: hello
entry: src/main.lk
```

其他字段都使用默认值。这是 `larkin build` 能接受的最小配置。

## 12. 诊断小结

| 错误码 | 严重级别 | 触发条件 |
|---|---|---|
| E0601 | error | 给定项目路径中没有 `project.yml`。 |
| E0602 | error | 字段类型错误。 |
| E0603 | error | 字段取值超出允许集合/范围，或依赖条目格式错误。 |
| E0604 | error | `entry` 指向不存在的文件。 |
| E0605 | error | `output` 不能作为文件路径使用。 |
| E0611 | error | YAML 无法解析（报告行/列/路径）。 |
| W0601 | warning | 未知字段，被忽略。 |
| E1201–E1206 | error | 来自 `lmm` 与自动安装的包管理器错误；见 [lmm.md](lmm.md) 与 [error-codes.md](error-codes.md)。 |

它们与其他诊断的渲染方式相同，见 [diagnostics.md](diagnostics.md)。


## 13. 头定义（`#let`）

头定义是给编译器看的输入，不是运行时数据。它可以出现在任意 `.lk` 文件开头（第一个
声明之前；注释、属性以及其他 `#let` 行可以出现在它前面），也可以放在模块同名的
`.lki` 文件中：

```text
main.lk
main.lki
```

```larkin
#let ~:head_define::test = <True>
#let head_define::entry = <"start">
#let config::mode = <"debug">
```

值必须是尖括号包裹的编译期字面量：`<True>`、`<False>`、`<整数>`、`<浮点数>`、
`<"字符串">`。`~` 绑定表示“不绑定符号”，冒号后的键仍会进入编译上下文。命名形式
（`#let config::mode = <"debug">`）直接用路径作为键。保留键如下：

| 键 | 类型 | 含义 |
|---|---|---|
| `head_define::test` | Bool | 该文件是测试文件，可以没有 `main` |
| `head_define::entry` | Str | 入口函数名（默认 `main`） |
| `head_define::no_std` | Bool | 不链接标准库 |
| `head_define::lang` | Str | 覆盖诊断语言（`en` / `zh`） |

自定义键可通过编译期内建查询：

```larkin
fn main() -> Void {
    if cfg("config::mode") == "debug" {
        println("debug")
    }
}
```

`cfg` 的参数必须是字符串字面量，结果会被折叠为常量；未定义的键返回 `False`。
重复的键产生 **W0701**（后者覆盖前者），未知的 `head_define::*` 键产生 **W0702**，
语法错误是 **E0701**，值类型错误是 **E0702**。求值后 `#let` 行会在语法分析前被移除，
因此程序代码无法引用它们。

## 14. Larkin 配置 DSL（`.lkc` / `.config.lks`）

从 0.2.5-Snapshot2 起，项目可以用 Larkin 自己的配置 DSL 代替 `project.yml`。
`*.lkc` / `*.lkconfig` 文件与项目根的 `.config.lks` 脚本共用同一套声明式语言；
`find_project` 先找 `project.yml`，再找 `.config.lks`，最后按名称顺序找
`*.lkc`/`*.lkconfig`。字段、默认值与诊断完全共用 —— DSL 只是产出与 YAML 解析器相同
字典的前端。

```larkin
// demo.lkc
config {
    name = "demo"
    version = "0.2.5-PreRelease2"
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

语法：`key = value` 或 `key: value`、`section { ... }`、`task <name> = "command"`、
`task <name> { ... }`、`task { ... }`，以及可选的 `config { ... }` 包裹。值支持带引号
字符串（`\n`/`\t` 转义）、十进制/十六进制/二进制整数、浮点、`true`/`false`/`nil` 与数组。
支持 `#`、`//`、`/* */` 注释以及 `;` / `,` 分隔符。只允许字面量：配置文件永远不会执行
Larkin 代码或 shell 命令（命令只在 `larkin task` 时运行）。

`larkin config [path]` 以 YAML 打印生效配置；`--check` 只校验，`--json` 输出 JSON，
`--emit FILE` 写出 `project.yml` 风格的 YAML。DSL 语法错误以 **E0603** 报告，附文件、
行号与列号；未知键、类型错误与非法取值仍用既有的 E060x/W0601 码。见
[v0.2.5 新特性](version/v0.2.5.md) 与 [CLI](cli.md)。

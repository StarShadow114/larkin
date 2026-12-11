# 诊断

Larkin 的诊断是为终端设计的：位置、源码摘录、插入符、一行摘要、解释、具体修复建议，以及
指向相关代码的跳转提示。本章说明诊断的结构、颜色规则、语言选择，以及缺少翻译时的行为。

## 1. 诊断的结构

渲染出的诊断由以下部分组成，按顺序排列：

1. **严重级别与错误码**——`error`、`warning` 或 `note`，后跟方括号中的错误码，例如
   `error[E3001]`。
2. **一行标题**——已本地化，并代入编译器参数（`expected`、`found`、`name` 等）。
3. **主位置**——`--> file:line:column`。
4. **源码摘录**——相关行、行号、边栏，以及高亮的主跨度。
5. **插入符行**——高亮跨度下的 `^` 与 `~`，可带行内标注，例如
   `expected `Int`, found `Str``。
6. **解释**——`= explanation:` 下的一段说明。
7. **帮助**——`= help:` 下的具体修复建议。
8. **注释**——`= note:` 下的独立注释。
9. **跳转提示**——每个次级标注对应一行 `= note: <标注> (file:line:col)`，例如
   `= note: defined here (src/main.lk:2:9)`。
10. **页脚**——最后一条诊断之后的错误/警告摘要行。

示例：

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

页脚来自消息表（`footer.errors`、`footer.warnings`），并且总会收到 `{n}`——该严重级别的
诊断数量。两部分只在数量非零时出现：

```text
aborting due to 2 error(s)  3 warning(s)
```

## 2. 严重级别

| 严重级别 | 错误码前缀 | 影响 |
|---|---|---|
| `error` | `E…` | 编译失败，退出码 `1`。 |
| `warning` | `W…` | 会报告；除非 `compiler.warnings_as_errors` 为 `true`，否则不会使构建失败。 |
| 运行时错误 | `R…` | 由虚拟机打印并附调用栈，退出码 `1`。 |

警告与错误一起按文件、行、列排序，因此一次运行会按源码顺序报告所有内容。

## 3. 颜色规则

颜色由 `--color` 控制：

* `auto`（默认）——仅当输出流是 TTY、`NO_COLOR` 未设置且 `TERM` 不是 `dumb` 时着色；
* `always`——始终输出 ANSI 序列，便于管道传给支持 ANSI 的分页器；
* `never`——从不输出 ANSI 序列。

配色：

| 元素 | 样式 |
|---|---|
| `error` 及其错误码 | 加粗红色 |
| `warning` 及其错误码 | 加粗黄色 |
| `note` | 加粗青色 |
| `-->` 位置 | 加粗蓝色 |
| 行号与 `|` 边栏 | 灰色 / 亮黑 |
| 高亮的源码跨度 | 彩色背景：错误红、警告黄、注释青 |
| 插入符与行内标注 | 严重级别颜色，加粗 |
| 解释/帮助标题 | 青色 |

颜色会优雅降级：渲染器使用标准的 16/256 色 ANSI 码，任何支持基本颜色的终端都能显示相同
信息。关闭颜色后文本不变，仍然完全可读——没有任何信息只靠颜色编码。

`NO_COLOR`（任意值，包括空字符串）与 `TERM=dumb` 都会在 `auto` 模式下强制关闭颜色。
`--color always` 优先于 `NO_COLOR`；如果构建脚本确实需要纯文本，请使用 `--color never`，
而不是依赖环境变量。

## 4. 语言选择

诊断语言按以下优先级解析，最高在前：

1. 命令行上的 `--lang en|zh`；
2. `project.yml` 中的 `lang:`；
3. 环境变量 `LARKIN_LANG`；
4. 系统区域设置：先 `LC_ALL`，再 `LC_MESSAGES`，再 `LANG`；
5. 英文。

区域设置值会被规范化，因此 `zh_CN.UTF-8`、`zh-Hans` 与 `zh` 都选择中文，`en_US.UTF-8`
选择英文。不支持的 `--lang` 值是用法错误（退出码 `2`）；`project.yml` 中不支持的 `lang:`
是配置错误 **E0603**，并回退到下一个信号。

只有诊断文本会被本地化。源码、标识符、类型名、文件路径以及 `file:line:column` 位置始终
原样显示，因此无论语言如何，诊断都可以直接粘贴进 issue。

## 5. 缺少翻译

消息表从 `messages/en.yml` 与 `messages/zh.yml` 加载。英文始终作为回退加载，因此中文
运行绝不会因为缺少消息而失败。

如果某个键在英文中存在而中文缺失：

1. 渲染英文文本；
2. 向标准错误**每个缺失键打印一次**提示：

```text
[larkin] missing translation `E3001.help` for language `zh`; falling back to English
```

提示输出到 stderr，绝不会混入诊断正文，因此机器可读输出与复制粘贴的诊断保持干净。
`LARKIN_MESSAGES_DIR` 可以指向其他消息目录（测试套件与打包使用）。

`ci/check-messages.py` 在发布版本中防止这种情况：它校验两个表包含完全相同的诊断码、每个码
都有非空的 `title`、`explain`、`help`、两种语言使用相同的占位符名，以及所有必需的
`labels.*` 键和两个 `footer.*` 键都存在。否则它以非零退出码和报告失败。

## 6. 次级标注

相关位置作为标注附加。每个标注有一个消息键：

| 键 | 典型用途 |
|---|---|
| `defined_here` | 变量、函数或类型的定义处 |
| `declared_here` | 声明的引入处 |
| `previous_definition` | 两个冲突定义中较早的那个 |
| `first_used_here` | 名字首次使用处 |
| `expected_because` | 使某类型成为期望类型的位置 |
| `imported_here` | 引入名字的导入 |
| `method_declared_here` | 特质/impl 方法声明处 |
| `trait_declared_here` | 特质声明处 |
| `parameter_declared_here` | 函数参数 |
| `type_declared_here` | 类型声明处 |
| `variant_declared_here` | 枚举变体 |
| `unreachable_here` | 不可达代码的开始处 |
| `condition_here` | `if`/`while` 的条件 |

位于其他行或其他文件的标注会有自己的源码摘录；与主跨度同行的标注会行内显示。每个标注还会
产生带确切位置的跳转提示，编辑器与终端可以据此跳转。

## 7. 运行时错误

运行时错误使用同一个渲染器，并额外打印调用栈。`native` 目标会把项目的 `lang:` 烘焙进
可执行文件，因此独立产物用构建时的语言报告运行时错误；运行时 `LARKIN_LANG` 的优先级高于
烘焙值，`NO_COLOR` 与编译器诊断一样会关闭颜色。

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

帧从 `0`（最内层）开始编号，携带限定函数名与字节码行表记录的源码位置——这正是
`compiler.debug_info` 存在的原因。运行时错误码为 `R0001` … `R0008`，见
[error-codes.md](error-codes.md)。

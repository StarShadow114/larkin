# 入门指南

本章从 Larkin 仓库的全新检出开始，带你写出并运行第一个程序，并介绍项目结构与日常命令。

## 1. 环境要求

* **Python 3.12 或更高版本。** 编译器与虚拟机都用纯 Python 编写，只依赖标准库，因此无需安装任何东西，也没有第三方依赖需要审计。
* 类 POSIX 的 shell。Linux、macOS 与 WSL 可用；Windows 请使用 WSL，因为启动脚本是 shell 脚本。
* 不需要构建系统、C 工具链或外部包管理器。一份源码检出就是一个可用的编译器。

## 2. 安装并检查检出

Larkin 以源码形式分发。仓库根目录的启动脚本会运行编译器：

```sh
git clone <repository-url> larkin
cd larkin
./larkin --help
```

`--help` 输出大致如下：

```text
Larkin compiler 0.1.0

usage: larkin <command> [options]

commands:
  build   compile a project
  run     compile and execute a project
  check   type-check without producing output
  fmt     format source files
  test    run @test functions
  new     create a new project
  dump-tokens, dump-ast   debugging helpers

  larkin --version | --help
```

也可以用模块方式运行：

```sh
python3 -m larkin --help
```

## 3. 第一个程序

创建一个只有一个源文件的项目：

```sh
./larkin new hello
cd hello
```

`larkin new` 会生成如下结构：

```text
hello/
  project.yml
  src/main.lk
```

`project.yml`：

```yaml
name: hello
version: 0.1.0
description: ""
lang: en
entry: src/main.lk
output: build/hello
compiler:
  optimization: 2
  debug_info: true
  warnings_as_errors: false
  target: vm
incremental:
  enabled: true
  cache_dir: .larkin-cache
  lock_timeout_ms: 5000
format:
  indent: 4
  max_width: 100
  trailing_comma: true
test:
  dir: tests
  pattern: "*_test.lk"
```

空集合（`authors`、`dependencies`）既可以省略字段，也可以写成单行流式集合：内置的 YAML
子集解析器支持在同一行写 `[]` 和 `{}`，但不支持跨多行的流式集合，因此嵌套映射仍使用
上面这种块式写法。

`src/main.lk`：

```larkin
fn main() -> Void {
    println("Hello, Larkin!")
}
```

运行：

```sh
../larkin run
```

```text
Hello, Larkin!
```

如果你在仓库目录中，也可以把项目路径作为参数：

```sh
./larkin run hello
```

## 4. Larkin 程序的形态

一个程序由若干模块组成，一个模块就是一个 `.lk` 文件。`project.yml` 中的 `entry`
字段指定根模块，该模块必须定义：

```larkin
fn main() -> Void {
    // 程序从这里开始
}
```

其余内容都是普通声明：函数、结构体、枚举、特质、`impl` 块和导入。顶层声明与书写顺序
无关，因此函数可以调用同一文件中稍后声明的函数。

## 5. 稍大一点的例子

```larkin
struct Point {
    x: Int,
    y: Int,
}

impl Point {
    fn manhattan(self) -> Int {
        abs(self.x) + abs(self.y)
    }
}

fn abs(n: Int) -> Int {
    if n < 0 { -n } else { n }
}

fn main() -> Void {
    let p = Point { x: 3, y: -4 }
    println("distance = " + str(p.manhattan()))
}
```

## 6. 项目结构

```text
my-project/
  project.yml        项目配置（必需）
  src/main.lk        入口模块（由 `entry` 指定路径）
  src/util/math.lk   模块 util::math
  src/util/str.lk    模块 util::str
  tests/…            测试源码，见 project.yml 的 `test` 一节
  build/…            编译器输出（由 `build` 创建）
  .larkin-cache/     增量编译缓存（构建时创建）
```

需要记住的规则：

* **源码根目录**是入口文件所在的目录，模块路径相对它解析。
* `src/main.lk` 是模块 `main`；`src/util/math.lk` 是模块 `util::math`。
* 输出目录与缓存目录都可配置，默认都位于项目根目录之下。

## 7. 日常命令

```sh
../larkin fmt --check     # 格式化会改变文件吗？
../larkin fmt --write     # 就地格式化
../larkin check           # 解析 + 类型检查，不产生输出文件
../larkin test            # 运行所有 @test 函数
../larkin build           # 编译到 build/<name>（默认是 VM 包）
../larkin run             # 编译并执行
```

`build` 与 `run` 会复用 `.larkin-cache/` 中的增量缓存。第一次构建是完整构建；之后的构建
只重新编译源码或其依赖的公开接口发生变化的单元。

## 8. `vm` 与 `native` 目标

`compiler.target`（或 `--target`）决定输出形式：

* `vm` —— 默认值。输出是字节码与接口数据的包，由随附的虚拟机执行，`larkin run`
  使用的就是它。
* `native` —— 一个**自包含的可执行 Python zipapp**，带有 shebang。归档中嵌入了
  Larkin 虚拟机与编译后的字节码，因此可以复制到另一台机器上直接执行，不需要编译器，
  也不需要源码。

```sh
../larkin build --target native
./build/hello
```

`native` 目标如实体现路线 A：它包含的是**字节码加内嵌虚拟机**，不是机器码。运行它的
机器仍然需要 Python 3.12+ 解释器。Larkin 没有本地代码生成器，也没有链接器。

## 9. 选择诊断语言

诊断支持英文与中文。语言按以下顺序解析：

1. 命令行上的 `--lang`；
2. `project.yml` 中的 `lang:`；
3. 环境变量 `LARKIN_LANG`；
4. 系统区域设置（`LC_ALL`、`LC_MESSAGES`、`LANG`）；
5. 英文。

```sh
../larkin check --lang zh
LARKIN_LANG=zh ../larkin run
```

完整的渲染规则见 [diagnostics.md](diagnostics.md)。

## 10. 接下来读什么

* [language-reference.md](language-reference.md) —— 完整语法。
* [type-system.md](type-system.md) —— 类型、推断与转换。
* [brackets.md](brackets.md) —— `[ ]` 的三种含义。
* [error-codes.md](error-codes.md) —— 每个诊断码及其示例。

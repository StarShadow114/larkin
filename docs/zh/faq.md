# 常见问题

本页描述 Larkin **0.2.5**（`develop` 上的正式版；`main` 仍停留在上一个
正式版本 0.2.4）。各版本的变更见 [v0.2.5 新特性](version/v0.2.5.md)、
[v0.2.4 新特性](version/v0.2.4.md)、
[v0.2.3 新特性](version/v0.2.3.md)、
[v0.2.2 新特性](version/v0.2.2.md)、[v0.2.1 新特性](version/v0.2.1.md) 与 [v0.2 新特性](version/v0.2.md)。

## 1. 为什么用 Python 实现 Larkin？

因为项目的硬性约束是**Python 3.12 加标准库**、零第三方依赖。编译器、格式化器、测试运行器
与字节码虚拟机全部是纯 Python。这让整条工具链可审计、可从源码检出直接安装，也让“路线 A
——自托管字节码虚拟机”的决定今天就可用：不需要 C/C++ 构建、LLVM、链接器或平台工具链。

`larkin/yamlparse.py` 中的 YAML 子集解析器出于同样的原因存在：项目需要 `project.yml` 与
消息表，但不能依赖 PyYAML。

## 2. 为什么选路线 A（字节码虚拟机）而不是生成机器码？

路线 A 是已记录在案的架构决定。它带来：

* 一条完整可用的流水线——词法分析 → 解析 → 类型检查 → 代码生成 → 虚拟机——在任何装有
  Python 3.12 的机器上都能运行；
* 整数、字符串与集合行为的确定性；
* 诚实的编译缓存：缓存保存字节码与接口，而不是机器相关的目标文件；
* 可调试性：诊断、调用栈与 `dump-ast` 都来自同一个 Python 进程。

代价是性能：Python 实现的栈虚拟机远慢于编译出的机器码。`native` 目标**不能**弥补这个
差距——见下一问。

**该决定在 0.2.5 的状态**：0.3 线撤销的是路线 A 的**排他性**——"永不切换"不再禁止
新增其他路线。**路线 A 本身并未退役。** Python 编译器、虚拟机、字节码缓存、
`std::py` / `larkin/python_api.py`、lmm、LSP、编辑器、示例以及 Python 生态的其余
全部保留并继续支持；C/C++ 线是叠加而非替换，0.2.5 是其冻结的黄金基准。
本 FAQ 仍按 0.2.5 的实际交付描述；路线转向见
[v0.2.5 新特性第 15 节](version/v0.2.5.md)，叠加线见 [v0.3.1 新特性](version/v0.3.1.md)。

## 3. `--target native` 会生成机器码吗？

不会。`native` 目标生成**自包含的可执行 Python zipapp**：一个带 shebang 的归档，包含编译
后的字节码*以及一份内嵌的虚拟机副本*。运行它需要 Python 3.12+ 解释器。这里的“自包含”指
不再需要编译器与源文件，而不是指原生二进制。

产物会把项目的 `lang:` 烘焙进自身，使运行时错误消息使用相同语言；运行时 `LARKIN_LANG`
可覆盖它，`NO_COLOR` 可关闭颜色。

## 4. 有借用检查器吗？

没有。Larkin **没有借用检查器、没有生命周期、没有所有权标注**。`E4xxx` 错误码区间为
未来的借用检查器保留，并且**已记录为未实现**；当前没有任何代码会产生 `E4xxx` 诊断。

v0.2 起存在的是**受管理指针**：`&x` 取局部变量、全局变量或字段的地址，`*p` 读取，
`*p = value` 写入，`&T` 是指针类型。编译器会把被取地址的存储装箱并保持存活，因此在安全的
Larkin 代码中无法构造悬垂指针（失效指针是 `R0010`，为未来的原始内存 API 保留；无效内存块
访问是 `R0011`）。这是构造上的内存安全，**不是**借用检查：没有借用规则、没有别名分析，也
没有生命周期错误。

在虚拟机上，值就是普通 Python 对象：赋值复制对值的引用，绑定可变时数组与结构体可变。这一
领域仍未支持的是生命周期语法、借用标注以及原始指针/手动内存管理。

## 5. 哪些功能是有意不实现的？

这份清单是权威的，并且刻意保守——不要假设其中任何一项可用：

| 特性 | 状态 |
|---|---|
| 原始指针 / 手动内存管理 | 未实现；只有受管理的 `&x` / `*p` 指针 |
| 动态特质 / 特质对象（`dyn Trait`） | 未实现；只有静态派发；`E3020` |
| 特质约束（`[T: Show]`）与 `where` 子句 | 0.2.5-PreRelease1 已实现；缺少 `impl` 报 `E3030` |
| 字符串插值 | 0.2.5-PreRelease1 已实现：`$"...{expr}..."` |
| 按类型重载方法/函数 | 未实现 |
| 默认参数 | 0.2.5-PreRelease1 已实现（`= expr`）；具名参数仍未实现 |
| 隐式数值转换 | 有意拒绝；`E3002` |
| 跨多行的流式 YAML 集合 | 配置解析器不支持；**E0611** |
| C++26 原生侧特性（静态反射、`std::simd`、sender/receiver、profiles） | 有意不追；Route A 字节码 VM 不变 |
| 语言内置的可变全局 `i` | 未实现；`for i in ...` 绑定块级不可变局部量 |
| 机器码本地编译 | 0.2.5 未实现；`native` 是 zipapp —— **已列入 0.3 线**（[路线转向](version/v0.2.5.md)） |
| 裸机 / 编写操作系统（`no_std`、裸指针、`volatile`、内联 `asm`、链接脚本） | 0.3 目标，0.2.5 未实现；对标"像用 C 写 Linux"，目标环境 QEMU |
| 函数内声明模块、单函数独立编译 | 未实现 |

以下功能**已经实现**，不应再列为限制：

* **v0.2** —— `try`/`except`/`finally`/`raise`、`with`、class 与继承、`Long`、
  `Error`/`CustomError`、`type` 别名与 `newtype`、受管理指针（`&x`、`*p`、`&T`）、宏
  （`#![macro ...]` / `name!()`）、通过 `fn main(argv: [Str])` 与 `std::sys::args()`
  获取的程序参数，以及标准库。
* **v0.2.1** —— `believe` 块与源码级调试器。
* **v0.2.2** —— `input`、Larkin–Python 桥接、LKO/Nestle/FlowerLarkin、
  `std::time`/`random`/`path`/`hash`、Python 网络后端、`.lks` 脚本、`std::isyu` 与
  `std::thread`。
* **v0.2.3** —— 单词运算符 `and`/`or`/`not`、`do ... while`/`do ... until`、`guard`、
  `defer`、运行时类型判断 `is`/`is not`/`not is`、安全转换 `as?`、元组/结构体解构、
  元组字段访问 `.N`，以及提前退出时也会执行的 `finally`。
* **v0.2.4** —— 由作用域推断的借用/所有权检查器（`&x` / `&mut x`、`move`，
  E4001–E4006），以及匿名函数 `fn(x: Int) -> Int { ... }`（按值捕获的闭包）与显式实例化
  的泛型函数值 `id::<Int>`（turbofish）；`::` 与 `<`/`>` 都是已有 token，未新增关键字。
* **v0.2.4-Snapshot1**（预发布快照）—— LSP 项目感知：扫描项目与内置标准库模块目录（不再
  复制临时项目）、按文件发布跨文件诊断、基于扫描到的模块表提供模块限定补全；light 模式保持
  项目扫描开启，只在打开/保存时诊断。hover 与 definition 仍是文件内，跨模块跳转尚未实现。
* **v0.2.4-Snapshot2**（预发布快照）—— `lmm` 包管理器：确定性 `.lm` 包、GitHub 注册表
  （`StarShadow114/larkin-packages`，本地目录/`file://` 注册表可离线使用）、项目本地的
  `.larkin-venv` 环境（构建前与 LSP 中自动安装）、包命名空间导入，以及跨模块的类（导出、
  导入、构造、类型、继承、继承字段、`super`、虚派发）。新增六个诊断码 `E1201`–`E1206`，
  错误码目录达到 139 个。hover/definition 仍是文件内；版本要求只支持精确版本或 `*`/`latest`。
* **v0.2.4-PreRelease1**（预发布候选版本）—— 静态类调用（不使用 `self`/`super` 且不是
  `init` 的方法可用 `Class::fn(...)` 调用；支持跨模块与通过子类继承；通过类调用实例方法或
  `init` 报 `E2021`）、`team Name { fn ... }` 静态函数命名空间（`Team::fn(...)`，像类一样
  导入；把 team 用作值/类型报 `E2024`，team 函数中使用 `self` 报 `E2021`）、
  `together { share a; share b; ... }` 从左到右求值的元组表达式（少于两个 `share` 报
  `E2022`，位置不对的 `share` 报 `E2023`），以及 VirtualASM（`vas`）：用于 FakeOS、教学与
  底层控制的嵌入式虚拟汇编引擎，提供 `vas::` API 与 `demo/` FakeOS 引导示例（公开的 `vas`
  模块、README 与 ASM 入门手册来自官方扩展包，`larkin lmm add vas@1.0.0`；`larkin.vas` 引擎
  随编译器提供）。`team`、`together` 与 `share` 是保留关键字；新增四个诊断码使目录达到 143 个。
* **v0.2.4-PreRelease2**（预发布候选版本）—— 维护性更新：CLI、`sys::version()`、
  `project.yml` 默认值与打包配置所报告的版本号统一提升；
  `editors/lazyvim/syntax/larkin.vim` 现在也能高亮 `//` 行注释与 `///` 文档注释（`#` 与
  `/* */` 原本就已覆盖）。没有语言或诊断变更，错误码目录仍为 143 个。见
  [v0.2.4 新特性](version/v0.2.4.md)。
* **v0.2.4**（上一个正式版本）—— 三个语言/工具链批次：调试器上色与 `project.yml`
  task（§8.5）、按值捕获的匿名函数与 `::<T>` 泛型函数值（§8.6），以及带 `&x` /
  `&mut x`、作用域推断生命周期与 `move` 的借用/所有权检查器（§8.7）。新增 6 个
  诊断码（`E4001`–`E4006`）使目录达到 149 个；版本字符串为 `0.2.4`（§8.8）。见
  [v0.2.4 新特性](version/v0.2.4.md)。
* **v0.2.5-Snapshot1 / Snapshot2** —— 跨模块 LSP hover/definition、`workspace/symbol`、
  导入名补全、`dependencies:` 根扫描、`std::yml` 模块，以及 `std::network`
  大幅扩展（HTTP 动词、URL 工具、DNS、TCP 地址/轮询辅助与 UDP）。0.2.4 三批正式版
  功能完成编辑器收尾，`.lkc` / `.lkconfig` / `.config.lks` 带来 Larkin 配置 DSL
  与 `larkin config`。0.2.4 遗留项
  （`sys::version()` 与 R0014 文案）已修复。到快照 4 错误码目录仍为 149 个；
  预发布 1 新增 `E3030`–`E3032`，达到 152 个。快照 2
  增加多线程增强、`async`/`await` 与 `std::future`、给 FakeOS 内核用的确定性
  `std::sched`、`examples/syntax-all` 与 `examples/network-all` 一致性项目，
  以及 ISO/IEC 风格的[语言规范](specification.md)。见
  [v0.2.5 新特性](version/v0.2.5.md)。

* **v0.2.5-Snapshot3** —— 启动位置解耦：`LARKIN_ROOT` 指定工具链仓库，
  `LARKIN_PROJECT` 指定用户项目，取代写死的启动脚本路径与隐式 `.` 默认值。
  `larkin doc` 把双语工具链文档链接到 `docs/larkin-docs`，把各已安装包文档链接到
  `docs/larkin-mod-docs/<模块名>`；`std::zip` 提供 ZIP 归档读写，二进制用
  Base64，解压带 zip-slip 防护。未新增诊断码。见
  [v0.2.5 新特性](version/v0.2.5.md) 第 11 节。

* **v0.2.5-PreRelease1** —— VSCode / VSCodium 扩展
  （`editors/vscode/`）：零 npm 依赖的 LSP 客户端，启动 `larkin lsp` 并接管
  诊断、片段补全、hover、跳转、文档/工作区符号、签名帮助与折叠；另有
  `.lk`/`.lks`、`.vas`、`.lkc`/`.config.lks` 的 TextMate 高亮。设置项包括
  服务器命令、`LARKIN_ROOT`/`LARKIN_PROJECT`、诊断语言与低内存模式。未新增
  诊断码；见 [v0.2.5 新特性](version/v0.2.5.md) 第 12 节与
  [扩展 README](../../editors/vscode/README.md)。

* **v0.2.5-PreRelease2**—— 声明式契约（`pre` / `post` /
  `contract_assert`）与 `ignore` / `observe` / `enforce` 三档级别、前缀
  `++i` / `--i`、`[X] 语句` 条件展开、`for i in 可迭代对象` 的隐式块级绑定、
  `_` 忽略占位符，以及 `larkin repl`（绑定持久、多行输入、
  `:help` / `:load` / `:history`）。新增 `E3033`、`E3034`、`R0018` 三个双语码，
  目录达 155 个；见 [v0.2.5 新特性](version/v0.2.5.md) 第 14 节与
  [cli.md](cli.md) 第 20 节。

VirtualASM（`vas` 1.0.0 与 1.0.1）按 `VC784-ADAPT-001` r1p0 **适配 `vc784 >= 1.0.2`**。
VirtualCPU-VC784 是由 StarShadow114 维护的独立第三方包；其 TRM 与附录 A 拥有
桥接状态映射的裁定权，VAS 负责保持 `StepResult` 与 `vas::` 原语签名稳定。两者通过
桥接层互操作，VC784 不是 VAS 的一部分。见[适配约定](vas/adaptation.md)与
[VASM_SPEC.md](../../VASM_SPEC.md)。

另外：`main` 不接收参数或接收一个 `[Str]` 参数并返回 `Void`；标准库提供文件 I/O、网络、
JSON、时间、随机数与线程，因此程序并不局限于计算与打印。

## 6. 为什么 `print('a')` 打印 `97` 而不是 `a`？

运行时 `Char` 以其整数 Unicode 码点表示，打印内建函数渲染这个整数。因此：

```larkin
fn main() -> Void {
    print('a')          // 写出：97
    println("a")        // 写出：a
}
```

需要字形请使用单字符 `Str`。`Char` 用于索引（`text[0]`）、比较以及码点转换
（`'a' as Int` = 97，`97 as Char` = `'a'`）。

## 7. 为什么 match 范围是闭区间而切片范围是半开区间？

语言规范中的示例

```larkin
match digit {
    0 => "zero",
    1..9 => "single digit",   // 9 匹配
    _ => "many",
}
```

要求 `1..9` 包含 9。切片遵循通用的编程约定：

```larkin
let xs = [10, 20, 30, 40]
let part = xs[1..3]           // [20, 30] —— 不含 3
```

这一区别在 [language-reference.md](language-reference.md) 与
[brackets.md](brackets.md) 中有明确说明。它是刻意的设计决定，不是缺陷。

## 8. 为什么没有隐式数值转换？

因为显式性能避免一整类静默错误：整数上 `1 / 2` 是 `0`，而 `1.0 / 2.0` 是 `0.5`。
Larkin 用 `as` 让每次转换可见，并把未加转换的混用报为 **E3002**。允许的转换列在
[type-system.md](type-system.md#4-类型转换) 中。

## 9. 为什么分号是可选的？

换行结束一条语句，因此普通代码不需要 `;`。同一行写两条语句需要分号（**E1009**），末尾
分号允许书写但有含义：它把最后的表达式变成语句，因此最后一行是 `42;` 的块类型为
`Void`。这就是 `fn f() -> Int { 42; }` 会报 **E3026** 的原因。

## 10. 可以写可复用库吗？

当前没有实现包注册表或带版本的库格式。可复用的模块就是带 `export` 声明的模块，通过相对
模块路径导入。`project.yml` 支持源码 `dependencies`（`path:` 或 `git:` 加 `tag:`），
它把另一棵源码树带入构建，但这是源码依赖，不是二进制包格式。

## 11. 如何获得中文诊断？

```sh
larkin check --lang zh
LARKIN_LANG=zh larkin run
```

或在 `project.yml` 中设置 `lang: zh`。优先级顺序是 `--lang` > `project.yml` >
`LARKIN_LANG` > 区域设置 > 英文。如果缺少某条中文消息，会显示英文文本并在 stderr 给出
一行提示；见 [diagnostics.md](diagnostics.md#5-缺少翻译)。

## 12. 如何报告编译器缺陷？

请附上：

1. 能复现问题的最小 `.lk` 源码；
2. `larkin --version` 的输出；
3. 运行的命令与完整诊断输出；
4. 问题看起来与解析相关时，附上 `larkin dump-ast` 输出；
5. 是否涉及缓存（`--verbose` 输出，或用全新的 `.larkin-cache` 复现）。

表示“内部错误”并以退出码 `3` 结束的诊断永远是 Larkin 的缺陷，而不是你的程序的问题。

## 13. 术语表

英文与中文文档中使用的术语。中文列是 `docs/zh` 与 `messages/zh.yml` 的固定译法，请保持
一致。

| English | 中文 | 含义 |
|---|---|---|
| diagnostic | 诊断 | 带错误码、位置与帮助的编译器/运行时消息 |
| error code | 错误码 | 诊断的 `E…`、`W…`、`R…` 标识 |
| lexer / token | 词法分析器 / 标记 | 把源码文本变成标记 |
| parser / AST | 解析器 / 抽象语法树 | 把标记变成语法树 |
| type checker | 类型检查器 | 解析名字并校验类型 |
| code generation | 代码生成 | 带标注的语法树 → 字节码 |
| bytecode | 字节码 | 虚拟机执行的指令 |
| virtual machine (VM) | 虚拟机 | 执行字节码的栈式机器 |
| compilation unit / unit | 编译单元 | 一个 `.lk` 文件 / 一个模块 |
| module | 模块 | 一个源文件，用 `::` 路径寻址 |
| import / export | 导入 / 导出 | 让条目跨模块可见 |
| private item | 私有条目 | 未写 `export` 的声明 |
| scope | 作用域 | 名字可见的范围 |
| shadowing | 遮蔽 | 新绑定隐藏外层绑定 |
| type inference | 类型推断 | 从上下文推导类型 |
| generic | 泛型 | 对类型参数化的声明 |
| monomorphisation | 单态化 | 每个实例编译一份具体函数体 |
| trait | 特质 | 一组方法签名，静态派发 |
| impl | 实现 | 添加方法或实现特质的块 |
| struct | 结构体 | 具名乘积类型 |
| enum / variant | 枚举 / 变体 | 具名和类型及其分支 |
| pattern matching | 模式匹配 | 对值进行解构与分派 |
| optional type | 可选类型 | `T?`，一个 `T` 或 `nil` |
| unwrap | 解包 | 把 `T?` 变成 `T`，`nil` 时失败 |
| slice | 切片 | 序列的子范围视图/副本 |
| array | 数组 | 可增长的可变序列 `[T]` |
| tuple | 元组 | 固定大小的乘积 `(A, B)` |
| cast | 类型转换 | 显式的 `as` 转换 |
| safe cast (`as?`) | 安全转换 | 运行时判断并返回 `T?`，不匹配时为 `nil` |
| type test (`is`) | 类型判断 | 在运行时检查值的类型 |
| erasure | 擦除 | 泛型实参在运行时不存在；类型判断只比较基础名 |
| destructuring | 解构 | 在 `let`/`mut`/`for` 中用模式绑定元组元素或结构体字段 |
| word operator | 单词运算符 | `and`、`or`、`not` 作为 `&&`、`\|\|`、`!` 的别名 |
| post-tested loop | 后测试循环 | `do ... while` / `do ... until`：先执行循环体再判断条件 |
| `guard` | 守卫语句 | 提前退出检查，其 `else` 块必须离开作用域 |
| `defer` | 延迟清理 | 块作用域清理，退出时按后进先出顺序执行 |
| mutability | 可变性 | 绑定是否可以被赋值 |
| incremental compilation | 增量编译 | 复用已缓存的编译单元 |
| cache key | 缓存键 | 决定单元是否被缓存的哈希 |
| interface hash | 接口哈希 | 模块公开签名的哈希 |
| manifest | 清单 | 缓存的索引文件 |
| cache lock | 缓存锁 | 串行化并发构建的文件 |
| target | 目标平台 | `vm` 或 `native` 输出类型 |
| self-contained executable | 自包含可执行包 | 内嵌虚拟机与字节码的 native zipapp |
| zipapp | zipapp 可执行包 | Python 可执行 zip 归档 |
| formatter | 格式化器 | `larkin fmt` |
| warning | 警告 | `W…` 诊断，非致命 |
| runtime error | 运行时错误 | `R…` 诊断，终止程序 |
| stack trace | 调用栈 | 带位置的运行时调用帧 |
| placeholder | 占位符 | 消息中的 `{name}` 替换 |
| fallback | 回退 | 缺少翻译时使用英文 |


## 14. 第二阶段特性说明

* **头定义**在词法分析前预处理。`.lki` 是模块的同名伴随文件；`#let` 行会从源码中
  移除，因此程序代码无法引用它们。`cfg("key")` 在编译期折叠，未定义的键返回 `False`。
* **惰性函数与惰性导入**语法均被接受，并复用 VM 的一次性初始化机制；但 v0.1 后端仍然
  提前编译字节码。可观察保证是：未被访问的惰性全局永远不会求值，首次读取恰好求值一次。
* **类型子类别**没有运行时表示，只影响赋值、转换、诊断与单态化。自定义子类别在类型所在
  模块用 `impl Foo::Bar { }` 声明。
* **模块解析**先查导入文件所在目录，再查项目根目录，最后查依赖根目录；缺少
  `path/module.lk` 时回退到 `path/module/mod.lk`。
* 旧错误码 **E5001–E5004**（以及导入场景的 E2013）仍保留在目录中，但在导入流程中已由
  **E0501–E0504** 取代。
* **v0.2.3** 新增单词运算符、`do`/`until` 循环、`guard`、`defer`、
  `is`/`is not`/`not is`、`as?`、解构绑定、元组字段访问以及提前退出时的 `finally`；
  它们属于当前语言，不是实验性扩展。完整说明与限制见 [v0.2.3](version/v0.2.3.md)。
* **v0.2.4-Snapshot1** 是预发布的 LSP 快照：语言服务器扫描项目与内置标准库、按文件发布
  跨文件诊断，并在 `module::` 后补全导出符号。hover 与 definition 仍是文件内；跨模块跳转
  （跳到被导入的模块）尚未实现。详情与其余限制（不扫描依赖；`.lks` 脚本按独立脚本分析）
  见 [v0.2.4](version/v0.2.4.md)。跨模块导航与依赖扫描后来在
  [v0.2.5 新特性](version/v0.2.5.md) 中加入。
* **v0.2.4-Snapshot2** 加入包管理器与跨模块的类：`lmm` 打包/安装/发布 `.lm` 包，声明的包
  位于 `.larkin-venv` 并会自动确保就绪，包模块通过包命名空间导入，`export class` 的类可以
  跨模块导入、构造、用作类型与继承。错误码 `E1201`–`E1206`（目录 139 个）覆盖找不到包、
  获取失败、归档无效/发布冲突、版本要求冲突、依赖环与环境失败。限制：只支持精确版本或
  `*`/`latest`；`.lm` 内不支持 path/git 依赖；`index.json` 按发布内容被信任（SHA-256 不是
  签名）；hover/definition 仍是文件内。见 [lmm.md](lmm.md) 与 [v0.2.4](version/v0.2.4.md)。
* **v0.2.4-PreRelease1** 加入静态类调用、team 与 `together`/`share`：完全不使用
  `self`/`super`（且不是 `init`）的方法可以在同模块或跨模块以 `Class::fn(...)` 调用，并被
  子类继承；`team` 是静态函数命名空间，以 `Team::fn(...)` 调用并像类一样导入；
  `together { share ... }` 从左到右求值其 `share` 项得到元组。错误码 `E2021`–`E2024`
  （目录 143 个）覆盖通过类调用实例方法、`together` 少于两个 `share`、位置不对的 `share`，
  以及把 team 用作值/类型。`team`、`together` 与 `share` 现在是保留关键字（`share` 不能再作
  标识符）。VirtualASM（`vas`）加入嵌入式虚拟汇编架构：`.vas` 引导加载器通过 `CALL_LK` 与
  `vas::export` 调用 Larkin 内核，并在 `kernel_main` 中调用 `vas::halt()`；`vas` 模块、README
  与 ASM 入门手册来自官方扩展包（`larkin lmm add vas@1.0.0`），`larkin.vas` 引擎随编译器提供。
  见 [v0.2.4](version/v0.2.4.md) 第 7 节、[language-reference.md](language-reference.md)
  第 21–23 节，以及 [vas/index.md](vas/index.md)。

## 15. 包、`lmm` 与本地环境是如何工作的？

* **声明与导入。** 在 `project.yml` 的 `packages:` 下声明包（例如 `mathx: "1.0.0"`），然后
  以包名导入：`import mathx`、`import mathx::shapes`、
  `import { Circle, Shape } from mathx::shapes`、`import mathx as m` 或
  `import * from mathx::shapes`。包的 `src/mod.lk` 是其根模块；`src/foo.lk` 是
  `<pkg>::foo`。
* **安装是自动的。** `larkin build`、`run`、`check`、`test`、`debug`、`lko`、`nestle` 与
  LSP 项目索引会在使用前确保已声明的包就绪；缺失或版本不符的包会自动下载安装，而
  `.larkin-venv` 中版本与校验和都匹配的包不需要网络。`lmm install` 同步环境；
  `lmm add`/`lmm remove` 修改 `project.yml` 后安装；`lmm list` 仅访问本地。
* **包存放位置。** 项目内的 `.larkin-venv/`：`packages/<name>/`（解包后的清单与 `src/`）、
  `cache/<name>-<version>.lm`（下载的归档）、`packages.json`（状态：version、sha256、
  source、dependencies）与 `lock`。该目录可丢弃，新项目已在 git 中忽略它；`larkin fmt` 与
  LSP 源码扫描会跳过它。删除它是安全的——下一次 build/check 会重新安装 `packages:` 声明的
  内容。
* **注册表。** 默认是 GitHub 仓库 `StarShadow114/larkin-packages`（`main` 分支，raw 基础
  `https://raw.githubusercontent.com/StarShadow114/larkin-packages/main`），任何人都可以
  通过 pull request 添加包（加入 `packages/<name>/<name>-<version>.lm` 与 `index.json`
  中的条目）。`lmm publish` 可以用 GitHub 令牌 fork、建分支并打开该 PR，也可以手动编辑。
  相同布局的本地目录或 `file://` 注册表完全可离线使用；通过 `packages.<name>.registry`、
  `--registry`、`LMM_REGISTRY` 或 `lmm.registry` 选择。
* **离线**。要么使用本地注册表，要么把 `.lm` 文件留在 `.larkin-venv/cache/` 中；当所有
  需要的包都已安装且有效时，环境会被直接复用，不需要网络访问。
* **跨模块的类。** `export class` 让类可被导入；类名可用作类型、被构造
  （`lib::Animal(...)` 或具名导入后的 `Animal(...)`）以及被继承（`class Cat(lib::Animal)`），
  支持 `super.init`、`super.method`、继承字段、方法覆盖与通过基类型引用的虚派发。包中的类
  同样适用。泛型类与多继承仍不支持。
* **常见错误。** `E1201` 找不到包/版本，`E1202` 获取/注册表/校验和失败，`E1203` 归档无效
  或未经 `--force` 发布已存在版本，`E1204` 版本要求冲突，`E1205` 依赖环，`E1206` 环境/
  锁/文件系统失败。完整参考见 [lmm.md](lmm.md) 与 [error-codes.md](error-codes.md)。
* **扩展包 `vas`（VirtualASM）。** 注册表中包含 `vas` 1.0.0 与 1.0.1（显示名 **VirtualASM**）：
  官方嵌入式虚拟汇编扩展包，提供 `vas::assemble`、`vas::disassemble`、`vas::load`、
  `vas::run`、`vas::exec`、`vas::runvasfile`、`vas::step`、`vas::resume` 及其他 `vas::`
  原语，拥有按字寻址的
  64 位内存（65536 字）、16 个寄存器 `r0`–`r15`、中断与特权级、可捕获的
  `CustomError(E, "VASM101"–"VASM212", "line N: ...")` 错误，以及 FakeOS 引导示例
  （`demo/`）。用 `larkin lmm add vas@1.0.1` 安装（1.0.0 仍可用）；Larkin 模块、README 与 ASM 入门手册来自
  该包，`larkin.vas` 引擎随编译器提供。它是扩展包，不属于 `std::`，也**不是**沙箱。见
  [vas/index.md](vas/index.md)。

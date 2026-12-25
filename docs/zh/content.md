# 文档目录

Larkin 文档的总索引。每篇文档都有英文与中文版本；使用下面的链接可以直接跳到需要的页面。
各版本的发布说明位于 `version/`，VirtualASM 文档位于 `vas/`。

## 1. 从这里开始

| 页面 | 内容 |
|---|---|
| [语言规范](specification.md) | 语言、工具链与运行时的 ISO/IEC 风格规范性规范 |
| [快速开始](getting-started.md) | 安装、第一个程序，五分钟完成 build/run/check |
| [命令行界面](cli.md) | 所有子命令、参数、退出码与环境变量 |
| [项目配置](project-config.md) | `project.yml`、头定义（`#let`、`.lki`）、`cfg()`、`packages` 与 `lmm` |
| [Larkin 模块管理器（`lmm`）](lmm.md) | `.lm` 包、注册表、`.larkin-venv`、自动安装与发布 |
| [常见问题](faq.md) | 常见错误、设计取舍、第二阶段说明与未实现项 |
| [v0.2 新特性](version/v0.2.md) | try/except/finally、with、class、Long、指针、标准库、宏、LSP 与 ELF |
| [v0.2.1 新特性](version/v0.2.1.md) | `believe` 块与源码级调试器 |
| [v0.2.2 新特性](version/v0.2.2.md) | input、Python 桥接、LKO/Nestle/FlowerLarkin、AST 与标准库扩展、Python 网络服务器 |
| [v0.2.3 新特性](version/v0.2.3.md) | 单词运算符、do/until 循环、guard、defer、`is`/`as?`、解构、元组字段、提前退出的 `finally` |
| [v0.2.5 新特性](version/v0.2.5.md) | 跨模块 LSP 导航、工作区符号、导入补全、依赖扫描、`.lkc`/`.config.lks` 配置 DSL、0.2.4 编辑器收尾、`std::yml` 与 `std::network` 大幅扩展（Snapshot 1） |
| [v0.2.4 新特性](version/v0.2.4.md) | LSP 项目感知与跨文件诊断（Snapshot 1）；包、`lmm` 与跨模块的类（Snapshot 2）；静态类调用、`team`、`together`/`share`、VirtualASM（`vas`）与 E2021–E2024（PreRelease 1）；版本号提升与 LazyVim 注释高亮修复（PreRelease 2） |

## 2. 学习语言

| 页面 | 内容 |
|---|---|
| [语言参考](language-reference.md) | 语法、表达式、模式、内建函数、模块级绑定与 `lazy` |
| [类型系统](type-system.md) | 类型、可选值、转换、特质、类型子类别（`Int::Signed`、`Foo::Bar`） |
| [泛型与单态化](generics.md) | 泛型函数、结构体、枚举、特质、泛型 `impl` 块与方法 |
| [方括号：数组、索引、切片与泛型](brackets.md) | `[ ]` 的三重含义及其消歧规则 |
| [模块与导入](modules.md) | 五种导入形式、`.`/`::` 等价、目录模块、循环导入、`.lki` 头定义 |

## 3. 构建与调试

| 页面 | 内容 |
|---|---|
| [诊断](diagnostics.md) | 诊断格式、颜色、解释、相关位置、运行期堆栈 |
| [错误码参考](error-codes.md) | 全部 155 个错误、警告与运行期码，含触发示例与修复方式 |
| [标准库](stdlib.md) | `std::io`、os、sys、json、yml、base64、ast、network、crawler、py、time、random、path、hash、isyu、thread、future 与 sched 的 API 参考 |
| [VirtualASM（`vas`）](vas/index.md) | 嵌入式虚拟汇编与 FakeOS：用途、安装、[指令集](vas/instructions.md)、[API](vas/api.md)、[中断](vas/interrupts.md)、[错误](vas/errors.md)、[FakeOS](vas/fakeos.md) 与[入门](vas/primer.md)、[VC784 适配](vas/adaptation.md) |
| [增量构建](incremental-build.md) | 缓存键、manifest、锁、命中/未命中报告与损坏恢复 |
| [AOT / 虚拟机操作码覆盖率](aot-coverage.md) | 自动生成的同步报告：ISA 只声明一次，AOT 差集由源码计算 |

## 4. 第二阶段快捷入口

* v0.2.5 变更 → [v0.2.5.md](version/v0.2.5.md)
* v0.2.4 变更 → [v0.2.4.md](version/v0.2.4.md)
* 包管理器指南 → [lmm.md](lmm.md)
* VirtualASM 指南 → [vas/index.md](vas/index.md)
* v0.2.3 变更 → [v0.2.3.md](version/v0.2.3.md)
* v0.2.2 变更 → [v0.2.2.md](version/v0.2.2.md)
* v0.2.1 变更 → [v0.2.1.md](version/v0.2.1.md)
* 标准库 API → [stdlib.md](stdlib.md)
* v0.2 全部语言特性 → [v0.2.md](version/v0.2.md)
* 头定义与保留键 → [project-config.md](project-config.md#11-header-definitions-let)
* 类型子类别 → [type-system.md](type-system.md#11-type-subcategories)
* 导入形式与目录模块 → [modules.md](modules.md#9-import-forms-directory-modules-and-headers)
* 模块级绑定与 `lazy` → [language-reference.md](language-reference.md#12-module-level-bindings-and-lazy)

## 5. 其他资源

* [README](../../README.md) —— 项目概览、快速开始、特性列表。
* [ARCHITECTURE](../ARCHITECTURE.md) —— 编译器管线、AST 注释、字节码指令集、模块图、错误码目录。
* [PROJECT_LOG](../../PROJECT_LOG.md) —— 按阶段整理的维护记录。
* `examples/` —— 17 个可运行示例项目，覆盖各功能域，含 `syntax-all` 与 `network-all` 一致性测试。
* `tests/` —— 单元、CLI 集成、增量、并发与双语诊断快照测试套件。

## 6. 推荐阅读顺序

* **第一次接触 Larkin：** [语言规范](specification.md) → [快速开始](getting-started.md) → [语言参考](language-reference.md) → [examples/hello](../../examples/hello/src/main.lk)。
* **有其他语言经验：** [语言参考](language-reference.md) → [类型系统](type-system.md) → [泛型](generics.md)。
* **集成工具链：** [命令行界面](cli.md) → [项目配置](project-config.md) → [增量构建](incremental-build.md)。
* **编译器贡献者：** [语言规范](specification.md) → [ARCHITECTURE](../ARCHITECTURE.md) → [诊断](diagnostics.md) → [错误码参考](error-codes.md)。

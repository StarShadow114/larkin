# VirtualASM（`vas`）——Larkin 虚拟机内的虚拟汇编

> **用途。** `vas::` 提供在 Larkin VM 内执行虚拟汇编的能力，用于构建模拟操作系统、
> 教学演示、以及需要底层指令控制的场景；它不是通用编程接口，不提供沙箱隔离保证：
> VirtualASM 代码与你的 Larkin 程序在同一进程、同一台机器上运行。

VirtualASM 是通过 `lmm` 分发的**官方扩展库**，不是 `std::` 模块。安装该包后，
`import vas` 并调用 `vas::assemble`、`vas::load`、`vas::run`、`vas::exec` 及其他原语。

## 1. VirtualASM 是什么

VirtualASM 是一台小型寄存器机器，包含汇编器、反汇编器、中断控制器与面向 Larkin 的 API。
它面向：

* **FakeOS 与模拟操作系统** —— 引导加载器与底层切换用 `.vas` 汇编编写，内核用 Larkin
  编写。两侧共享符号表：汇编通过 `CALL_LK` 调用 Larkin 函数，Larkin 函数通过
  `vas::export` 注册。
* **教学** —— 可以在受控机器上演示寄存器、内存、栈、调用约定、中断与特权级。
* **底层指令控制** —— 需要显式操作寄存器或内存、以及确定性指令流的场景。

它不是沙箱。VirtualASM 没有安全边界，与 Python 运行时没有隔离，除配置的步数上限与内存
大小外也没有资源保证。不要在其中运行不受信任的程序。

## 2. 架构

VirtualASM 分为三层：

1. **运行时引擎 —— `larkin.vas`。** 随编译器提供的 Python 模块，实现汇编器、反汇编器、
   虚拟机与 `VasError`。`_vas_*` 内建函数把它暴露给 Larkin 虚拟机；Python 用户可以使用
   `from larkin.vas import VM, assemble, disassemble, execute`。
2. **Larkin 包 —— `vas`（显示名 VirtualASM）。** 引擎之上的薄 Larkin 门面及其文档：公开的
   Larkin 模块（`import vas`、`vas::...`）、README 与 ASM 入门手册来自通过
   `larkin lmm add vas@1.0.1` 安装的 `vas` 包。源码位于仓库的 `libraries/VirtualASM`，并
   连同 `docs/ASM-PRIMER.md` 一起打包进 `.lm` 归档。
3. **FakeOS 镜像。** 用 VirtualASM 编写的引导加载器（`.vas`）与用 Larkin 编写的内核
   （`.lk`），再加一个小型 Python 驱动将它们连接起来。

```text
  .vas bootloader ──assemble──▶ Program ──load──▶ VirtualASM VM (larkin.vas)
                                                    │  ▲
                       CALL_LK name ────────────────┘  │
                       (shared symbol table)          │
  Larkin kernel ──vas::export("name", fn)──▶ callback ┘
  Larkin side uses vas::halt() to stop the virtual machine
```

共享符号表是两种指令集之间的桥梁：`vas::export(name, function)` 以 `name` 注册一个
Larkin 函数（从 Python 侧则是 Python 可调用对象）；`CALL_LK name` 同步调用它，不传参数。
返回的 `Int` 值写入 `r0`；其他返回值被忽略。

## 3. 安装与导入

把 `vas` 包安装到项目环境：

```bash
larkin lmm add vas@1.0.1
```

或在 `project.yml` 中声明，让构建自动安装：

```yaml
packages:
  vas: "1.0.1"
```

然后在 Larkin 中导入：

```larkin
import vas

fn main() -> Void {
    let p = vas::assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n")
    println(str(vas::exec("MOVI r0, 42\nHALT\n").steps))
}
```

包名是 `vas`，显示名是 **VirtualASM**。它不属于内置标准库（`std::*`）。引擎
`larkin.vas` 是随编译器提供的运行时支持，而公开的 `vas` Larkin 模块、README 与 ASM
入门手册由 `vas` 包提供。和所有 `lmm` 包一样，未声明/安装的 `vas` 会被拒绝；安装后，
LSP 与构建会从 `.larkin-venv` 解析 `import vas`。

包归档可以在模块源码旁包含 `docs/*.md`；ASM 入门手册打包在 `docs/ASM-PRIMER.md`。
包管理、注册表与 `.lm` 布局见 [lmm.md](../lmm.md)。

## 4. 文档地图

| 页面 | 内容 |
|---|---|
| [instructions.md](instructions.md) | 汇编语法、完整指令表、内存/寄存器/栈模型、特权规则与循环示例。 |
| [api.md](api.md) | Python `larkin.vas` API 与 Larkin `vas::` API：每个原语的参数、返回值与错误情况。 |
| [interrupts.md](interrupts.md) | 向量表、`INT`/`IRET` 栈帧布局、`inject_interrupt`/`EI`/`DI`/IF、特权陷阱。 |
| [errors.md](errors.md) | `VASM101`–`VASM105` 与 `VASM201`–`VASM212`：含义、触发场景与处理方式。 |
| [fakeos.md](fakeos.md) | FakeOS 演示：`boot.vas` + `kernel.lk` + `run.py`、`vas::export` 与 `CALL_LK`。 |
| [adaptation.md](adaptation.md) | `适配 vc784 >= 1.0.2`：VC784 桥接约定、CI 互验与验收清单。 |
| [primer.md](primer.md) | 汇编速成与 `.lm` 内打包的完整 `ASM-PRIMER.md` 指引。 |

## 5. 第一个 VirtualASM 程序

机器按字寻址；没有 `PRINT` 指令。程序把结果算进寄存器或内存，可选地通过 `CALL_LK` 回调
Larkin，并以 `HALT` 结束：

```larkin
import vas

export fn report() -> Void {
    println("hello from Larkin, called by VirtualASM")
}

fn main() -> Void {
    vas::export("report", report)
    let source = "PRIV_ON\nCALL_LK report\nHALT\n"
    let result = vas::exec(source)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
}
```

`exec` 汇编并运行源码，返回 `StepResult`。若想直接从 `.vas` 文件运行，调用
`vas::runvasfile(path)` —— 名称是 "run"、"vas"、"file" 的连写缩写，等价于带
`import std::io` 的 `vas::exec(io::read_file(path))`。使用单独 `.vas` 文件的引导加载器
示例见 [fakeos.md](fakeos.md)。

## 6. 线程安全

所有 VirtualASM API **都不是线程安全的**。对同一个 VM 实例的并发调用是数据竞争，结果
未定义。避免方式：每个线程使用各自的 VM 实例，或在调用方一侧串行化调用。这条规则与
`std::thread` 及 Larkin 虚拟机相同：见 [stdlib.md](../stdlib.md) 的线程章节。

## 7. 另见

* [VC784 适配](adaptation.md) —— `vc784 >= 1.0.2` 桥接约定与互验。
* [`vas` 包与 `lmm`](../lmm.md) —— 安装、声明、发布。
* [v0.2.4 新特性](../version/v0.2.4.md) —— PreRelease 1 的 VirtualASM 新增内容。
* [语言参考](../language-reference.md) —— `import`、函数、`try`/`except` 与 `CustomError`。
* [标准库](../stdlib.md) —— `std::thread` 与线程安全规则。
* [错误码参考](../error-codes.md) —— 编译器诊断目录（`VASM*` 是 VirtualASM 库错误码，
  见 [errors.md](errors.md)）。

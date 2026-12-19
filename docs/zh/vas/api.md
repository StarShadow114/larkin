# VirtualASM API 参考

VirtualASM 在同一引擎之上提供两套 API：随编译器提供的 Python API `larkin.vas`，以及来自
`vas` 包（`larkin lmm add vas@1.0.0`，然后 `import vas`）的 Larkin `vas::` API。两者抛出
相同的错误码（`VASM1xx`/`VASM2xx`）；见 [errors.md](errors.md)。

## 1. 约定

* 所有错误消息都以 `line N: ` 开头，并指出出错指令所在行。对于没有指令的 API 原语，
  `N` 是当前/最后一条指令的行号；在任何指令执行之前为 `1`。
* Python 错误是 `larkin.vas.VasError`，含 `.code`、`.line`、`.message`；`str(err)` 以
  `"line {line}: "` 开头。Larkin 错误是可捕获的 `CustomError(E, "VASMxxx", "line N: ...")`。
* **线程安全：** 所有 VirtualASM API 都不是线程安全的；见第 8 节。

## 2. Python API：汇编器与反汇编器

`larkin.vas` 的模块级函数：

| 函数 | 签名 | 行为 |
|---|---|---|
| `assemble` | `assemble(text: str) -> Program` | 两遍汇编器（先收集标签）。`Program.size` 是指令条数，`Program.ops` 是可读助记符列表（例如 `["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]`）。汇编错误抛出带 `VASM101`–`VASM105` 的 `VasError`。 |
| `disassemble` | `disassemble(program: Program) -> str` | 规范、可再次汇编的文本：跳转/调用目标使用合成标签（如 `L0:`），`HLT` 规范化为 `HALT`，无注释、无结尾换行。往返性质：`disassemble(assemble(disassemble(p))) == disassemble(p)`。 |
| `execute` | `execute(text: str, **vm_kwargs) -> StepResult` | 便捷函数：汇编 `text`、构造 `VM(**vm_kwargs)`、运行并返回 `StepResult`。 |

`Program` 由 `assemble` 构建；把它的操作数编码视为不透明，只读取 `size`/`ops`。

## 3. Python API：`VM` 与执行

```python
VM(*, memory_size=65536, register_count=16, step_limit=1_000_000,
   start_privileged=True, vector_table_base=0x100,
   interrupts_enabled=False, privilege_vector=13, symbols=None)
```

非法配置抛出 `ValueError`（例如 `memory_size` 小于 `256 + vector_table_base`）。默认值是完整
的非玩具规格：65536 字、16 个寄存器、1,000,000 步、初始特权、向量表位于 `0x100`、中断
禁用、特权陷阱向量为 `13`。

| 成员 | 行为 |
|---|---|
| `load(program)` | 重置执行状态：`pc = 0`、`steps = 0`、`halted = False`、寄存器与内存清零、`sp = memory_size`、`privileged = start_privileged`、`interrupts_enabled` 为初始值、`cmp_flag = 0`、清空挂起中断、安装程序。**已导出的符号保留。** |
| `step() -> StepResult` | 执行一条指令，或在步开始时投递一个挂起中断。若发生投递，立即返回且不执行指令。已停止的 VM 返回停止结果不变。 |
| `resume() -> StepResult` | 运行直到 `HALT`，在指令边界投递挂起中断；故障时抛出 `VasError`。 |
| `run(program=None) -> StepResult` | 给出 `program` 时先 `load(program)`，然后 `resume()`。由于 `load` 会重置内存与挂起队列，`run` 会清除之前设置的中断处理程序或排队中断；运行前的设置请用 `load` → `set_interrupt_handler`/`inject_interrupt` → `resume`。 |
| `export(name: str, fn)` | 以 `name` 为 `CALL_LK`/`call_larkin` 注册 Python 可调用对象。调用时不传参数；返回 `int` 时写入 `r0`，其他返回值忽略（接受 `None`）。导出符号在 `load` 后仍保留。 |
| `call_larkin(name: str)` | 直接调用已注册符号并原样返回其（Python 侧）结果；符号不存在或回调失败抛出 `VASM211`。 |

`StepResult` 字段：`halted: bool`、`pc: int`、`steps: int`、`privileged: bool`、
`interrupts_enabled: bool`。

`VM` 可读状态：`pc`、`sp`、`privileged`、`interrupts_enabled`、`halted`、`steps`、
`registers`（列表）、`memory`（列表）。

## 4. Python API：原语

| 原语 | 行为与错误 |
|---|---|
| `set_sp(addr)` | 设置栈指针。有效范围是 `0..memory_size`；非法值抛出 **VASM201**。 |
| `get_sp()` | 返回当前栈指针。 |
| `set_pc(addr)` | 设置程序计数器。必须位于 `0..size-1`，否则 **VASM205**。 |
| `get_pc()` | 返回当前程序计数器。 |
| `set_privileged(flag)` | 用布尔值设置特权模式。 |
| `is_privileged()` | 返回 VM 是否处于特权模式。 |
| `halt()` | 停止 VM（`halted = True`）。在 Larkin 回调中调用 `vas::halt()` 会停止当前活动的 VirtualASM VM。 |
| `mem_read(addr)` | 读取内存字（有符号 64 位）；地址越界抛出 **VASM203**。 |
| `mem_write(addr, value)` | 写入内存字，`value` 回绕到有符号 64 位；地址越界抛出 **VASM203**。 |
| `reg_read(index)` | 读取寄存器；下标非法抛出 **VASM206**。 |
| `reg_write(index, value)` | 写入寄存器，`value` 回绕到有符号 64 位；下标非法抛出 **VASM206**。 |
| `inject_interrupt(vector)` | 把外部中断追加到挂起 FIFO 队列。向量必须为 `0..255`（否则 **VASM207**）；队列已满抛出 **VASM212**。 |
| `set_interrupt_handler(vector, address)` | 写入 `mem[vector_table_base + vector] = address`；`address = 0` 取消注册。向量必须为 `0..255`（否则 **VASM207**）。 |

原语错误使用当前或最后一条指令的行号（任何指令之前为第 `1` 行）。除操作需要 VM 状态外，
调用原语不要求已加载程序。

## 5. Python API：回调与中断

`export(name, fn)` 注册 Python 可调用对象；汇编中的 `CALL_LK name`（或 Python 中的
`call_larkin(name)`）同步调用它。`int` 结果写入 `r0`；非 `int` 结果被忽略。符号不存在抛出
**VASM211**，回调失败同样抛出 **VASM211**。通过 `vas::export` 注册的 Larkin 函数遵循相同
规则。

`inject_interrupt` 排队外部中断；只有当中断使能（`IF = True`，由 `EI` 或
`interrupts_enabled=True` 设置）时才会投递。栈帧布局、特权陷阱与投递规则见
[interrupts.md](interrupts.md)。`inject_interrupt` 与 `set_interrupt_handler` 都必须在
`load` **之后**调用（`load` 会清空内存与队列）；在 Larkin 中 `vas::run(program)` 是
`load` + `resume`，因此请依次调用 `vas::load(p)`、设置处理程序/中断、再 `vas::resume()`。
Python 的 `VM.run`、`step`、`resume` 会设置当前活动的 VirtualASM VM，使 Larkin 回调能够
调用 `vas::halt()` 停止机器。

## 6. Larkin `vas::` API

```larkin
import vas
```

`vas` 导出的类：

```larkin
export class Program {
    let size: Int,
    let ops: [Str],
}

export class StepResult {
    let halted: Bool,
    let pc: Int,
    let steps: Int,
    let privileged: Bool,
    let interrupts_enabled: Bool,
}
```

`vas` 导出的函数（以 `vas::name(...)` 调用）：

| 函数 | 签名 | 行为 |
|---|---|---|
| `assemble` | `fn assemble(text: Str) -> Program` | 汇编文本；错误抛出可捕获的 `CustomError(E, "VASM101"–"VASM105", "line N: ...")`。 |
| `disassemble` | `fn disassemble(program: Program) -> Str` | 规范汇编文本（见第 2 节）。 |
| `load` | `fn load(program: Program) -> Void` | 在当前线程的 VM 中重置并安装程序。 |
| `run` | `fn run(program: Program) -> StepResult` | 加载并运行直到 `HALT`；故障抛出可捕获错误。 |
| `exec` | `fn exec(source: Str) -> StepResult` | 一步完成汇编 `source` 并运行。 |
| `runvasfile` | `fn runvasfile(path: Str) -> StepResult` | 读取 `path` 指向的 `.vas` 源码（`io::read_file`）后交给 `exec`；名称是 "run vas file" 的连写缩写。 |
| `step` | `fn step() -> StepResult` | 执行一条指令或投递一个挂起中断。 |
| `resume` | `fn resume() -> StepResult` | 继续运行直到 `HALT`。 |
| `inject_interrupt` | `fn inject_interrupt(vector: Int) -> Void` | 排队外部中断（`0..255`；否则 **VASM207**；队列满 **VASM212**）。 |
| `set_interrupt_handler` | `fn set_interrupt_handler(vector: Int, address: Int) -> Void` | 在向量表中注册（`0` 取消）处理程序；向量须为 `0..255`（否则 **VASM207**）。 |
| `export` | `fn export(name: Str, function: Any) -> Void` | 以 `name` 注册 Larkin 函数供 `CALL_LK`/`call_larkin` 调用。 |
| `call_larkin` | `fn call_larkin(name: Str) -> Int` | 直接调用已注册的 Larkin 函数并返回其 `Int` 结果（回调返回非 `Int` 时返回 `0`）；符号不存在或回调失败抛出 **VASM211**。 |
| `set_sp` | `fn set_sp(addr: Int) -> Void` | 设置 `sp`；非法值抛出 **VASM201**。 |
| `get_sp` | `fn get_sp() -> Int` | 读取 `sp`。 |
| `set_pc` | `fn set_pc(addr: Int) -> Void` | 设置 `pc`（`0..size-1`；否则 **VASM205**）。 |
| `get_pc` | `fn get_pc() -> Int` | 读取当前 `pc`。 |
| `set_privileged` | `fn set_privileged(flag: Bool) -> Void` | 设置特权模式。 |
| `is_privileged` | `fn is_privileged() -> Bool` | 读取特权模式。 |
| `halt` | `fn halt() -> Void` | 停止当前活动的 VirtualASM VM。 |
| `mem_read` | `fn mem_read(addr: Int) -> Int` | 读取内存字；越界抛出 **VASM203**。 |
| `mem_write` | `fn mem_write(addr: Int, value: Int) -> Void` | 写入内存字（回绕到 64 位）；越界抛出 **VASM203**。 |
| `reg_read` | `fn reg_read(index: Int) -> Int` | 读取寄存器；下标非法抛出 **VASM206**。 |
| `reg_write` | `fn reg_write(index: Int, value: Int) -> Void` | 写入寄存器（回绕到 64 位）；下标非法抛出 **VASM206**。 |
| `configure` | `fn configure(memory_size: Int, register_count: Int, step_limit: Int) -> Void` | 用给定配置替换并重置当前线程的 VM；非法配置抛出可捕获的 **VASM209**。 |
| `memory_size` | `fn memory_size() -> Int` | 当前内存大小（字）。 |
| `register_count` | `fn register_count() -> Int` | 当前寄存器数量。 |
| `step_limit` | `fn step_limit() -> Int` | 当前步数上限。 |

`VC784-ADAPT-001` 第 1 条锁定 `StepResult` 字段与 VC784 桥接层所用原语的签名
（见 [adaptation.md](adaptation.md) §2）：其语义保持稳定，使
`vc784::observe_vas` 能无歧义接收 `StepResult`。状态映射归 VC784 侧所有，本页
只列出 VAS API。

`vas::run`、`vas::step`、`vas::resume`、`vas::exec` 与 `vas::runvasfile` 通过
`LarkinThrown` 抛出可捕获的 Larkin 错误，因此 FakeOS 内核可以包裹它们
（`runvasfile` 的汇编错误行号来自 `.vas` 文件；路径缺失或不可读会在汇编前由
`std::io` 抛出可捕获的运行时错误 `R0012`「File operation failed」）：

```larkin
import vas

fn try_boot() -> Void {
    try {
        let result = vas::exec("PRIV_ON\nCALL_LK kernel_main\nHALT\n")
        println("halted=" + str(result.halted))
    } except CustomError(E, "VASM210") as err {
        println("privilege violation: " + err.message)
    } except CustomError(E, "VASM204") as err {
        println("step limit: " + err.message)
    }
}
```

## 7. 配置与按线程 VM

* 每个 Larkin 线程拥有各自的当前 VirtualASM VM，使用默认配置创建。
  `vas::configure(memory_size, register_count, step_limit)` 替换/重置当前线程的 VM。
* Python API 用户自行构造显式 `VM` 实例；Python 的 `VM.run`、`step`、`resume` 会设置
  当前活动的 VirtualASM VM，使通过 `CALL_LK` 执行的 Larkin 回调能够调用 `vas::halt()` 与
  其他 `vas::` 原语。
* 通过 `vas::export` 注册的 Larkin 回调会按 `FnVal` 名称调用注册它的 Larkin VM 中的函数。
  `CALL_LK` 同步执行回调。通过 `VM.export` 注册的 Python 回调就是 Python 可调用对象。
* `configure` 使用与 Python `VM` 构造函数相同的校验：`memory_size` 至少为
  `256 + vector_table_base`，`register_count`/`step_limit` 为正数；非法配置抛出可捕获的
  **VASM209**。
* **线程：** 每个 Larkin 线程拥有各自的当前 VirtualASM 实例，因此不同 Larkin 线程的
  `vas::` 调用不共享该默认实例。显式共享的 Python `VM` 对象、跨线程传递的 `Program` 句柄
  或共享的回调/导出状态由调用方负责（见第 8 节）。

## 8. 线程安全

所有 VirtualASM API **都不是线程安全的**。对同一个 VM 实例的并发调用是数据竞争，结果未
定义。避免方式：每个线程使用各自的 VM 实例，或在调用方一侧串行化调用。这条规则与措辞
与 `std::thread` 相同；见 [stdlib.md](../stdlib.md)。在 Larkin 中每个线程已有各自的当前
实例，因此该规则主要针对显式共享的 Python `VM`、共享的 `Program` 句柄或共享的回调状态。

## 9. 另见

* [instructions.md](instructions.md) —— 指令表与机器模型。
* [interrupts.md](interrupts.md) —— 向量、`INT`/`IRET`、`EI`/`DI`。
* [errors.md](errors.md) —— 所有 `VASM` 错误码。
* [fakeos.md](fakeos.md) —— 完整的 `vas::export` + `CALL_LK` 示例。
* [index.md](index.md) —— 安装与架构。
* [adaptation.md](adaptation.md) —— VC784 桥接契约与发布规范。

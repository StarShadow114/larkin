# VirtualASM 汇编入门

本页是 VirtualASM 汇编语言的速成。完整、更长的入门手册是 `docs/ASM-PRIMER.md`，它打包在
`vas` 包归档中（仓库内位于 `libraries/VirtualASM/docs/ASM-PRIMER.md`）。执行
`larkin lmm add vas@1.0.1` 后可在 `.larkin-venv/packages/vas/docs/ASM-PRIMER.md` 阅读；
建议读完本页后继续阅读它，获取更多示例与练习。

## 1. 一段话了解机器

VirtualASM 是按字寻址的寄存器机器。默认有 16 个有符号 64 位寄存器 `r0`–`r15`、65536 字
内存、一个向下增长且指针存于 `sp` 的栈、由 `CMP` 设置的比较标志、一个特权位和一个中断
使能标志 `IF`。每行一条指令，`;` 开始注释。没有 `PRINT` 指令：输出通过 `CALL_LK` 回调
Larkin 完成（见 [fakeos.md](fakeos.md)），或在执行结束后从宿主 API 读取寄存器与内存。

## 2. 寄存器与立即数

```text
MOVI r0, 6          ; r0 = 6
MOVI r1, 7          ; r1 = 7
MUL r2, r0, r1      ; r2 = 42 (wrapping 64-bit)
NEG r3, r2          ; r3 = -42
NOT r4, r3          ; r4 = ~(-42)
HALT
```

立即数是十进制或带可选符号的 `0x` 十六进制（`-5`、`42`、`0x1F`），按有符号 64 位值解析。
助记符与寄存器名不区分大小写；标签区分大小写。用 Python 运行并检查 `r2`：

```python
from larkin.vas import VM, assemble
vm = VM()
vm.run(assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nNEG r3, r2\nHALT\n"))
print(vm.reg_read(2), vm.reg_read(3))   # 42 -42
```

在 Larkin 中，使用 `vas::exec(source)` 或 `vas::run(vas::assemble(source))` 并读取
`vas::reg_read(2)`；汇编放在 `.vas` 文件中时改用 `vas::runvasfile(path)`。见
[api.md](api.md)。

## 3. 标签、比较与循环

`CMP rA, rB` 把比较标志设为：`rA < rB` 时为 `-1`，相等为 `0`，`rA > rB` 时为 `1`。`JMP`
无条件跳转；`JZ`/`JEQ` 在标志为 `0` 时跳转，`JNZ` 在不为 `0` 时跳转，`JGT` 在 `> 0` 时
跳转，`JLT` 在 `< 0` 时跳转。

```text
; sum 1..10 into r0
MOVI r0, 0          ; sum
MOVI r1, 1          ; i
MOVI r2, 10         ; limit
loop:
CMP r1, r2
JGT done            ; stop when i > limit
ADD r0, r0, r1
MOVI r3, 1
ADD r1, r1, r3
JMP loop
done:
HALT
```

每条指令执行前 PC 都会推进，因此跳转目标是指令下标（`0..size-1`）；目标超出程序范围报
**VASM205**。忘记写 `HALT` 会执行越过程序末尾，同样报 **VASM205**。无限循环最终会触达
步数上限（默认 1,000,000）并抛出 **VASM204**。

## 4. 内存、栈与调用

`LOAD rD, [rA]` 读取 `mem[rA]`；`STORE [rA], rS` 写入它。内存按字寻址：一个地址就是一个
64 位字，默认 `0..65535` 合法。越界访问报 **VASM203**。

```text
MOVI r0, 42
MOVI r1, 7
STORE [r1], r0      ; mem[7] = 42
LOAD r2, [r1]       ; r2 = 42
PUSH r2             ; sp -= 1; mem[sp] = 42
POP r3              ; r3 = mem[sp]; sp += 1
HALT
```

`PUSH`/`POP` 与 `CALL`/`RET` 及中断帧使用同一个栈。`CALL label` 压入下一条 PC 并跳转；
`RET` 弹出 PC 并跳回。栈溢出/下溢（或非法 `sp`）报 **VASM201**。

```text
MOVI r0, 5
CALL double
HALT
double:
ADD r0, r0, r0
RET
```

执行后 `r0` 为 10。`sp` 初始为 `memory_size`（65536）并向下增长；`0x100`–`0x1FF` 默认是
中断向量表，因此使用中断的内核应让栈与数据避开该区域。

## 5. 特权、中断与调用 Larkin

机器初始为特权模式（`start_privileged` 默认为 `true`）。`PRIV_OFF`/`PRIV_ON` 改变特权位。
特权指令为 `SET_SP`、`SET_PC`、`PRIV_ON`、`PRIV_OFF`、`CALL_LK`、`IRET`、`EI`、`DI` 与
`HALT`；非特权执行它们会经由向量 13 陷阱（若已注册），否则抛出 **VASM210**。

`CALL_LK name` 调用通过 `vas::export(name, fn)` 注册的 Larkin 函数；`Int` 返回值写入 `r0`。
`INT vector` 触发软件中断（处理程序注册在向量表中）；`IRET` 从中返回。`EI`/`DI` 启用/禁用
由 `inject_interrupt` 排队的外部中断。栈帧布局与投递规则见 [interrupts.md](interrupts.md)；
完整的内核示例见 [fakeos.md](fakeos.md)。由于 `vas::run(program)` 是 `load` + `resume`，
它会清空向量表与挂起队列：注册处理程序或注入中断请用 `vas::load(p)` →
`set_interrupt_handler` / `inject_interrupt` → `vas::resume()`。

## 6. 汇编与反汇编

```larkin
import vas

fn main() -> Void {
    let source = "MOVI r0, 2\nMOVI r1, 3\nADD r2, r0, r1\nHALT\n"
    let program = vas::assemble(source)
    println(str(program.size))        // 4
    println(vas::disassemble(program))
}
```

`vas::disassemble` 输出规范汇编：跳转/调用目标使用标签（源码没有标签时使用 `L0:` 形式的
合成名），`HLT` 规范化为 `HALT`，无注释、无结尾换行。往返性质
`disassemble(assemble(disassemble(p))) == disassemble(p)` 成立。

## 7. 接下来

* [instructions.md](instructions.md) —— 每条指令、内存模型、特权规则与循环示例。
* [api.md](api.md) —— 全部 Python 与 Larkin 原语。
* [interrupts.md](interrupts.md) —— 向量、`INT`/`IRET`、`EI`/`DI`、陷阱。
* [errors.md](errors.md) —— `VASM101`–`VASM212`。
* [fakeos.md](fakeos.md) —— FakeOS 引导加载器与内核。
* `vas` 包中的 `docs/ASM-PRIMER.md` —— 带更多示例与练习的完整速成手册。

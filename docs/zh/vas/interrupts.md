# 中断、异常与特权

VirtualASM 有一个 256 项向量表、软件中断指令（`INT`）、从中断返回的指令（`IRET`）、中断
使能标志（`IF`）与特权陷阱。本页定义确切行为；指令形式见 [instructions.md](instructions.md)，
API 调用见 [api.md](api.md)。

## 1. 向量表

* 向量表占据 `vector_table_base .. vector_table_base + 255`（默认基址 `0x100`，即字
  `0x100`–`0x1FF`），共有 256 项，对应向量 `0..255`。
* `mem[vector_table_base + v]` 是处理程序的**指令地址**。`0` 表示“未注册”。
* `set_interrupt_handler(vector, address)` 写入表项；传入 `address = 0` 取消注册。汇编也
  可以用 `STORE` 直接写表项。
* 向量表位于普通内存中。`load` 会把内存清零，因此处理程序必须在 `load` 之后注册（或由
  程序自己在任何中断发生前写入）。非法或未注册的向量报 **VASM207**。
* `vas::run(program)` 等价于 `load` + `resume`，因此它会重置内存（包括向量表）并清空挂起
  中断。若程序运行前就需要装好处理程序或挂起中断，请在 Larkin 中依次调用
  `vas::load(p)` → `vas::set_interrupt_handler(...)` / `vas::inject_interrupt(...)` →
  `vas::resume()`（Python `VM` 上也一样）。

## 2. 中断帧布局

中断、软件 `INT` 或特权陷阱投递时，机器：

1. 压入**返回 PC**，再压入 **flags** 字；
2. 设置 `pc = handler`、`privileged = True`、`IF = False`。

flags 字有两个位：

| 位 | 含义 |
|---|---|
| 0 | 之前的 `privileged` 值 |
| 1 | 之前的 `IF`（中断使能）值 |

`IRET` 按相反顺序操作：先弹出 flags 字，再弹出返回 PC，恢复
`privileged = flags & 1` 与 `IF = (flags >> 1) & 1`，并跳到弹出的 PC。`IRET` 是特权的；
`IRET` 期间栈下溢报 **VASM201**。

该帧使用与 `PUSH`/`CALL` 相同的栈，因此进入时 `sp` 减少两个字，`IRET` 时增加两个字。压入
的返回 PC 是**下一条**指令（中断投递前 PC 已推进），所以 `IRET` 从原本接下来要执行的指令
恢复。

## 3. 软件中断：`INT vector`

* `INT vector` 接受立即数向量 `0..255`，在**任意**模式（特权或非特权）都允许，且不依赖
  `IF`。
* 该向量必须已注册处理程序，否则 VM 抛出 **VASM207**。
* 中断立即生效：返回 PC 是下一条指令，按第 2 节压入栈帧，执行在 `privileged = True`、
  `IF = False` 下转到处理程序。
* 栈帧与外部中断完全相同，因此处理程序无论中断如何触发都可以用 `IRET` 返回。

## 4. 外部中断：`inject_interrupt`、`EI`/`DI` 与 `IF`

外部中断通过挂起 **FIFO 队列**进入：

* `inject_interrupt(vector)` 校验向量（`0..255`，否则在调用时抛出 **VASM207**）并把向量
  追加到队列。队列最多 256 项；已满时抛出 **VASM212**。
* `IF` 是中断使能标志，初始为 `false`（Python `VM` 构造函数的 `interrupts_enabled` 默认
  值）。特权指令 `EI`、`DI` 分别把 `IF` 设为 `true`、`false`。
* **投递：** 执行指令前，若队列非空且 `IF = True`，VM 弹出一个向量并投递：压入当前 PC，
  再压入 flags；`pc = handler`；`privileged = True`；`IF = False`。投递的中断**不**增加
  `steps`。
* 在 `step()` 开始时以及 `resume()` 的指令边界都会检查投递。若 `step()` 投递了中断，它
  立即返回且不执行指令；下一次 `step()` 执行处理程序的第一条指令。
* 若从队列弹出的向量没有注册处理程序，投递抛出 **VASM207**。
* `IF = False` 时排队的挂起中断会等待 `EI`（或 `IRET` 恢复 `IF = True`），然后在下一个
  指令边界按 FIFO 顺序逐个投递，每个边界一个。
* `load` 清空挂起队列并把 `IF` 重置为初始值。由于 `vas::run(program)` 会先加载，它也会
  清除之前排队的挂起中断或注册的处理程序；运行前的设置请用 `load` → `set_interrupt_handler`
  / `inject_interrupt` → `resume`（见下面的示例）。

## 5. 特权与特权陷阱

除非另行配置，VM 初始为特权模式（`start_privileged = True`）。特权指令为 `SET_SP`、
`SET_PC`、`PRIV_ON`、`PRIV_OFF`、`CALL_LK`、`IRET`、`EI`、`DI` 与 `HALT`；其他所有
指令（包括 `GET_SP`、`GET_PC` 与 `INT`）任意模式可用。

非特权程序执行特权指令时：

* 若**特权陷阱向量**（`privilege_vector`，默认 **13**）已注册处理程序，VM 像中断一样投递
  陷阱：压入下一条 PC，再压入 flags；`pc = handler`；`privileged = True`；`IF = False`。
  保存的返回地址是**下一条**指令，因此 `IRET` 从故障指令之后继续，而不是重试它。这不是
  致命错误。
* 若陷阱向量没有注册处理程序，VM 抛出 **VASM210**，消息形如
  `line N: privilege violation: <INSTR> requires privileged mode`。

`PRIV_OFF` 降为非特权模式；`PRIV_ON` 恢复特权（两者本身都是特权指令，因此非特权程序
没有陷阱处理程序时无法重新开启特权）。`CALL_LK` 是特权的：非特权代码不能直接调用
Larkin 函数。

## 6. 示例：外部中断

下面的引导程序开启中断、在 `HALT` 等待，并通过向量 1 的处理程序返回。Python 在 `load`
之后注册处理程序（`load` 会清零内存）、注入中断并单步走过投递过程。

```text
; boot program: EI; HALT; handler at address 2
EI
HALT
handler:
MOVI r3, 1
ADD r0, r0, r3
IRET
```

```python
from larkin.vas import VM, assemble

source = "EI\nHALT\nhandler:\nMOVI r3, 1\nADD r0, r0, r3\nIRET\n"
vm = VM()
vm.load(assemble(source))
vm.set_interrupt_handler(1, 2)   # 向量 1 -> 地址 2（`handler` 标签）
vm.step()                        # EI：IF 变为 True（1 步）
vm.inject_interrupt(1)           # 排队向量 1
vm.step()                        # 投递中断；不执行指令、不计步：
                                 # pc=2，privileged=True，IF=False
vm.step()                        # MOVI r3, 1
vm.step()                        # ADD r0, r0, r3
vm.step()                        # IRET：恢复 flags，pc=1（HALT）
result = vm.step()               # HALT
print(vm.reg_read(0), vm.halted) # 1 True
```

处理程序的 `IRET` 返回到 `HALT` 指令（地址 1），随后停止机器。如果把处理程序注册在向量 13
并以非特权模式执行，同一帧布局就用于特权陷阱。

在 Larkin 中请使用 `vas::load` → 注册/注入 → `vas::resume`；`vas::run` 会重新加载并清除
处理程序与挂起中断：

```larkin
import vas

fn main() -> Void {
    let p = vas::assemble("EI\nHALT\nMOVI r1, 9\nIRET\n")
    vas::load(p)                        // 内存清零；地址 2 是 MOVI r1, 9
    vas::set_interrupt_handler(4, 2)    // 向量 4 -> 地址 2
    vas::inject_interrupt(4)            // 排队；在 EI 开启 IF 后投递
    let r = vas::resume()
    println(str(vas::reg_read(1)))      // 9
    println(str(r.steps))               // 4
    println(str(r.halted))              // true
}
```

这次运行中，地址 0 的 `EI` 先执行（1 步）；随后挂起的向量 4 在下一个边界被投递（不计步）；
处理程序的 `MOVI r1, 9` 与 `IRET` 执行（2 步），返回到地址 1 的 `HALT`（1 步）——共 4 步。

## 7. 另见

* [instructions.md](instructions.md) —— 指令表，包括 `INT`、`IRET`、`EI`、`DI`、
  `PRIV_ON`、`PRIV_OFF`、`CALL_LK`。
* [api.md](api.md) —— `inject_interrupt`、`set_interrupt_handler`、`configure`。
* [errors.md](errors.md) —— `VASM207`、`VASM210`、`VASM212`。
* [fakeos.md](fakeos.md) —— `CALL_LK` 与 FakeOS 引导演示。

# VirtualASM 指令集与机器模型

本页是 VirtualASM 机器的参考：汇编语法、完整指令表、内存/寄存器/栈行为与特权规则。
Python 与 Larkin API 见 [api.md](api.md)，中断投递见 [interrupts.md](interrupts.md)。

## 1. 汇编语言

* 每行一条指令。空行被忽略；`;` 或 `#` 开始行尾注释。
* 标签是 `[A-Za-z_][A-Za-z0-9_]*` 后跟 `:`。标签可以单独成行，也可以与指令同行；标签区分
  大小写且必须唯一（**VASM105**）。引用未定义的标签是 **VASM104**。
* 助记符与寄存器名不区分大小写（`MOVI`/`movi`、`r0`/`R0`）；标签区分大小写。`HLT` 是
  `HALT` 的别名；反汇编器总是输出 `HALT`。
* 立即数是十进制或带可选符号的 `0x` 十六进制（`-5`、`42`、`0x1F`），按有符号 64 位值
  解析；超出范围是 **VASM103**。
* 标签与跳转/调用目标是**指令下标**（`0..size-1`），不是字地址。程序计数器与跳转目标
  会按程序大小校验（**VASM205**）。
* **PC 推进：** 当前指令执行前，程序计数器已推进到下一条指令。因此 `GET_PC` 返回
  *下一条* PC，`CALL` 与中断帧压入的也是*下一条* PC 作为返回地址。
* 所有源操作数都在写入目标寄存器之前读取，因此 `ADD r0, r0, r1` 与 `MOV r0, r0` 的行为
  是良定义的。
* 寄存器操作数写作 `r0`、`r1`、…。汇编器在语法上接受下标 `0..65535`；执行时若指令的
  寄存器下标超出配置的寄存器数量（默认 16，即 `r0`–`r15`），抛出 **VASM206**。形式错误的
  操作数（个数或形式错误、非法寄存器名、越界立即数或向量）报 **VASM103**。

一个小程序：

```text
; sum 1..6 into r0
MOVI r0, 0          ; sum
MOVI r1, 1          ; i
MOVI r2, 6          ; limit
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

## 2. 指令参考

寄存器操作数：`rD` 是目标，`rA`/`rB`/`rS` 是源。`imm` 是立即数，`label` 是指令下标。
“特权”表示该指令需要特权模式，除非注册了特权陷阱处理程序（见第 5 节）。

| 指令 | 形式 | 语义与副作用 | 模式 | 标志 |
|---|---|---|---|---|
| `MOVI` | `MOVI rD, imm` | `rD = imm`（有符号 64 位）。 | 任意 | — |
| `MOV` | `MOV rD, rS` | 复制寄存器。 | 任意 | — |
| `ADD` | `ADD rD, rA, rB` | `rD = rA + rB`（64 位回绕）。 | 任意 | — |
| `SUB` | `SUB rD, rA, rB` | `rD = rA - rB`（64 位回绕）。 | 任意 | — |
| `MUL` | `MUL rD, rA, rB` | `rD = rA * rB`（64 位回绕）。 | 任意 | — |
| `DIV` | `DIV rD, rA, rB` | 向零截断的除法；`rB == 0` 报 **VASM202**。 | 任意 | — |
| `MOD` | `MOD rD, rA, rB` | 余数符号随被除数；`rB == 0` 报 **VASM202**。 | 任意 | — |
| `AND` | `AND rD, rA, rB` | 按位与。 | 任意 | — |
| `OR` | `OR rD, rA, rB` | 按位或。 | 任意 | — |
| `XOR` | `XOR rD, rA, rB` | 按位异或。 | 任意 | — |
| `NEG` | `NEG rD, rA` | 算术取负（`-rA`，回绕）。 | 任意 | — |
| `NOT` | `NOT rD, rA` | 按位取反（`~rA`）。 | 任意 | — |
| `CMP` | `CMP rA, rB` | 有符号比较：`rA < rB` 时 `cmp_flag = -1`，相等为 `0`，`rA > rB` 为 `1`。 | 任意 | 设置 `cmp_flag` |
| `JMP` | `JMP label` | `pc = label`。 | 任意 | — |
| `JZ` | `JZ label` | `cmp_flag == 0` 时跳转。 | 任意 | — |
| `JEQ` | `JEQ label` | `cmp_flag == 0` 时跳转（`JZ` 的别名）。 | 任意 | — |
| `JNZ` | `JNZ label` | `cmp_flag != 0` 时跳转。 | 任意 | — |
| `JGT` | `JGT label` | `cmp_flag > 0` 时跳转。 | 任意 | — |
| `JLT` | `JLT label` | `cmp_flag < 0` 时跳转。 | 任意 | — |
| `LOAD` | `LOAD rD, [rA]` | `rD = mem[rA]`；地址超出 `0..memory_size-1` 报 **VASM203**。 | 任意 | — |
| `STORE` | `STORE [rA], rS` | `mem[rA] = rS`（回绕到有符号 64 位）；地址越界报 **VASM203**。 | 任意 | — |
| `PUSH` | `PUSH rS` | `sp -= 1; mem[sp] = rS`；`sp < 0` 报 **VASM201**（栈溢出）。 | 任意 | — |
| `POP` | `POP rD` | `rD = mem[sp]; sp += 1`；`sp >= memory_size` 报 **VASM201**（栈下溢）。 | 任意 | — |
| `CALL` | `CALL label` | 压入下一条 PC，然后 `pc = label`；栈溢出报 **VASM201**。 | 任意 | — |
| `RET` | `RET` | 弹出 PC（下溢报 **VASM201**）并跳转。 | 任意 | — |
| `SET_SP` | `SET_SP imm` | `sp = imm`；非法栈指针报 **VASM201**。 | **特权** | — |
| `GET_SP` | `GET_SP rD` | `rD = sp`（非特权可读）。 | 任意 | — |
| `SET_PC` | `SET_PC imm` | `pc = imm`；必须位于 `0..size-1`，否则 **VASM205**。 | **特权** | — |
| `GET_PC` | `GET_PC rD` | `rD =` 下一条 PC（当前指令的后继）。 | 任意 | — |
| `PRIV_ON` | `PRIV_ON` | `privileged = True`。 | **特权** | — |
| `PRIV_OFF` | `PRIV_OFF` | `privileged = False`。 | **特权** | — |
| `CALL_LK` | `CALL_LK name` | 同步调用已导出的 Larkin 函数 `name`，不传参数；返回 `Int` 时写入 `r0`，其他返回值保持 `r0` 不变。未知符号或回调失败报 **VASM211**。 | **特权** | — |
| `INT` | `INT vector` | 软件中断：`0..255`；必须已注册处理程序（否则 **VASM207**）；压入下一条 PC，再压入 flags；`pc = handler`；`privileged = True`；`IF = False`。任意模式可用。 | 任意 | — |
| `IRET` | `IRET` | 先弹出 flags，再弹出 PC；恢复 `privileged = flags & 1` 与 `IF = (flags >> 1) & 1`；栈下溢报 **VASM201**。 | **特权** | — |
| `EI` | `EI` | `IF = True`；挂起的中断在下一条指令边界投递。 | **特权** | — |
| `DI` | `DI` | `IF = False`。 | **特权** | — |
| `HALT` | `HALT`（别名 `HLT`） | `halted = True`；`pc` 停在下一条指令；计为一步已执行指令。 | **特权** | — |
| `NOP` | `NOP` | 什么也不做（推进到下一条指令）。 | 任意 | — |

## 3. 内存、寄存器与字

* **按字寻址的内存。** 内存是 `memory_size` 个单元（默认 **65536**），地址为
  `0..memory_size-1`。它不是按字节寻址；每个地址对应一个字。
* **有符号 64 位字。** 每个内存单元与寄存器保存有符号 64 位二补码整数。算术与存储溢出会
  回绕，与 Larkin 的 `Int` 相同。`mem_write`/`reg_write` 把值回绕到有符号 64 位；
  `mem_read`/`reg_read` 返回有符号值。
* **寄存器。** 默认 **16** 个寄存器 `r0..r15`（下标 `0..register_count-1`），`load` 后
  全部为 `0`。数量可配置（Python 的 `register_count`，Larkin 的 `vas::configure`）。
* **栈。** `sp` 是 `0..memory_size` 中的内存地址，初始为 `memory_size`。栈向下增长并与
  数据共享内存：`PUSH` 执行 `sp -= 1; mem[sp] = v`（`sp < 0` 报 **VASM201**）；`POP`
  执行 `v = mem[sp]; sp += 1`（`sp >= memory_size` 报 **VASM201**）。`CALL`/`RET` 与
  中断帧使用同一个栈。
* **向量表。** `vector_table_base .. vector_table_base + 255`（默认基址 `0x100`，即
  `0x100`–`0x1FF`）是 256 字的表；`mem[base + v]` 是向量 `v` 的处理程序指令地址。`0`
  表示“未注册”。`set_interrupt_handler(vector, address)` 写入该表；汇编也可以直接
  `STORE`。见 [interrupts.md](interrupts.md)。
* **比较标志与中断标志。** `cmp_flag` 为 `-1`、`0` 或 `1`，只有 `CMP` 会修改它。`IF`
  （中断使能）初始为 `false`，由 `EI`/`DI`、进入中断（变为 `false`）与 `IRET`（从保存
  的 flags 恢复）修改。保存的 flags 字中，bit 0 是之前的特权状态，bit 1 是之前的 IF。
* **没有 I/O 指令。** VirtualASM 没有 `PRINT`、输入、字符串或浮点指令。可观察的输出通过
  `CALL_LK` 回调 Larkin（例如调用 `println` 的内核函数），或在执行结束后从宿主 API
  读取寄存器与内存。

## 4. 执行模型

* `load(program)` 重置执行状态：`pc = 0`、`steps = 0`、`halted = false`、寄存器与内存
  清零、`sp = memory_size`、`privileged = start_privileged`、`interrupts_enabled` 为
  配置的初始值、`cmp_flag = 0`、清空挂起中断、安装程序。已导出的符号保留。
* `step()` 执行一条指令，或在步开始时投递一个挂起中断。若发生投递，`step()` 立即返回，
  不执行指令。
* `resume()` 运行直到 `HALT`，在指令边界投递挂起中断，遇到故障抛出 `VasError`。
  `run(program)` 加载（若给出）并调用 `resume()`。
* 步数上限默认为每次运行 **1,000,000** 条已执行指令（`HALT` 计为一步）；超出报
  **VASM204**。程序执行越过末尾，或跳转到 `0..size-1` 之外的地址，报 **VASM205**。
* 已停止的 VM（`halted = True`）保持稳定：后续 `step()`/`resume()` 返回停止结果不变。
  加载新程序会重置它。

## 5. 特权规则

VM 初始为特权模式（`start_privileged = True`）。**特权**指令为：

```text
SET_SP  SET_PC  PRIV_ON  PRIV_OFF  CALL_LK  IRET  EI  DI  HALT
```

其他所有指令在任意模式下都允许，包括 `GET_SP`、`GET_PC`、`INT`、算术、跳转、内存访问、
`PUSH`/`POP` 与 `CALL`/`RET`。

非特权指令尝试执行特权指令时：

* 若**特权陷阱向量**（`privilege_vector`，默认 **13**）在向量表中已注册处理程序，VM 像
  中断一样投递陷阱：压入下一条 PC，再压入 flags；`pc = handler`；`privileged = True`；
  `IF = False`。保存的返回地址是**下一条**指令，因此 `IRET` 从故障指令之后继续，而不是
  重试它。不会抛出致命错误。
* 若陷阱向量没有注册处理程序，VM 抛出 **VASM210**，消息形如
  `line N: privilege violation: <INSTR> requires privileged mode`。

`INT` 允许在非特权模式使用；中断入口本身会设置 `privileged = True`、`IF = False`。
`IRET` 是特权的，并从保存的 flags 恢复两者。栈帧布局见 [interrupts.md](interrupts.md)。

## 6. 示例：循环与宿主检查

由于没有 `PRINT` 指令，请运行第 1 节的循环示例，并从 Python 检查结果（或像
[fakeos.md](fakeos.md) 那样用 `CALL_LK` 回调 Larkin）：

```python
from larkin.vas import VM, assemble

source = """
MOVI r0, 0
MOVI r1, 1
MOVI r2, 6
loop:
CMP r1, r2
JGT done
ADD r0, r0, r1
MOVI r3, 1
ADD r1, r1, r3
JMP loop
done:
HALT
"""
vm = VM()
result = vm.run(assemble(source))
print(result.halted, result.steps, vm.reg_read(0))   # True 39 21
```

循环执行 6 次：每次 `CMP`、`JGT`、`ADD`、`MOVI`、`ADD`、`JMP` 共 6 条（6 × 6 = 36），
加上最后一次 `CMP`、`JGT` 与 `HALT`（3 条）——共 39 步——并把 1 到 6 累加到 `r0`。

## 7. 另见

* [api.md](api.md) —— 汇编、加载、单步与各原语。
* [interrupts.md](interrupts.md) —— 向量、`INT`/`IRET`、`inject_interrupt`。
* [errors.md](errors.md) —— `VASM101`–`VASM212`。
* [fakeos.md](fakeos.md) —— `CALL_LK` 与 FakeOS 演示。
* [primer.md](primer.md) —— 汇编速成。

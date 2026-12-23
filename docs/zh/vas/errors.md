# VirtualASM 错误（`VASM1xx` / `VASM2xx`）

VirtualASM 以结构化错误报告失败：错误码稳定，消息始终以 `line N: ` 开头。汇编错误使用
`VASM1xx`；运行时错误使用 `VASM2xx`。

## 1. 错误格式与传播

* **消息格式。** 每条 VirtualASM 错误消息都以 `line N: ` 开头（稳定契约）。`N` 是出错指令
  所在行。对于没有指令的 API 原语，`N` 是当前或最后一条指令的行号；任何指令执行之前为 `1`。
* **Python。** 错误是 `larkin.vas.VasError`，含 `.code`（`"VASM101"` …）、`.line`（`int`）
  与 `.message`（**不含** `"line N: "` 前缀的 detail 文本）；`str(err)` 为
  `line N: <detail>`。汇编错误由 `assemble` 抛出；运行时错误由 `run`、`resume`、`step` 与
  失败的原语抛出。
* **Larkin。** `vas::run`、`vas::step`、`vas::resume`、`vas::exec`、
  `vas::runvasfile`、`assemble` 与原语抛出
  形如 `CustomError(E, "VASMxxx", "line N: ...")` 的可捕获错误，因此 `try`/`except` 可用；
  绑定的 `err.code` 是 `VASMxxx` 字符串，`err.message` 是完整的 `line N: ...` 文本：

```larkin
import vas

fn main() -> Void {
    try {
        let bad = vas::exec("MOVI r0, 1\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n")
        println(str(bad.steps))
    } except CustomError(E, "VASM202") as err {
        println(str(err.code) + ": " + err.message)
    }
}
```

* `VASM` 错误码是 VirtualASM 库错误码，不是编译器消息表错误码。编译器诊断目录（152 个
  `E`/`W`/`R` 码）见 [../error-codes.md](../error-codes.md)；`VASM*` 不会由解析器、检查器或
  字节码虚拟机抛出。

## 2. 汇编错误（`VASM101`–`VASM105`）

在汇编源码文本时抛出（`assemble`、`vas::assemble`、`vas::exec`、`vas::run`）。`N` 是出错
指令或标签的源码行号。

| 错误码 | 含义 | 典型场景 |
|---|---|---|
| `VASM101` | 语法错误 | 行格式错误、多余标记、标签语法错误、标签后没有合法指令。 |
| `VASM102` | 未知助记符 | 不在指令表中的助记符（例如 `FROB`）。 |
| `VASM103` | 非法操作数 | 操作数个数或形式错误、非法寄存器名、不是合法有符号 64 位值的立即数、越界向量，或无操作数指令带了多余操作数。 |
| `VASM104` | 未定义标签 | 跳转/调用目标从未定义。 |
| `VASM105` | 标签重复 | 两个标签同名（区分大小写）。 |

```text
MOVI r0, 1
FROB
HALT
```

用 `vas::exec` 运行这段程序会得到 `VASM102`，消息以 `line 2: ` 开头。

## 3. 运行时错误（`VASM201`–`VASM212`）

由 `run`/`resume`/`step`/`exec`、各原语以及中断投递抛出。`N` 是正在执行的指令行号（或按
第 1 节的 API 规则）。

| 错误码 | 含义 | 典型场景 |
|---|---|---|
| `VASM201` | 栈溢出、栈下溢或非法 SP | `PUSH` 时 `sp < 0`；`POP`/`RET`/`IRET` 时 `sp >= memory_size`；栈满时的 `CALL` 或中断帧；`SET_SP` 传入非法栈指针。 |
| `VASM202` | 除零或取模零 | `DIV`/`MOD` 的 `rB == 0`。 |
| `VASM203` | 非法内存访问 | `LOAD`/`STORE` 地址超出 `0..memory_size-1`；`mem_read`/`mem_write` 地址越界。 |
| `VASM204` | 超出步数上限 | 一次运行中执行超过 `step_limit`（默认 1,000,000）条指令仍未到达 `HALT`；`HALT` 本身计为一步。 |
| `VASM205` | 非法指令指针 | 跳转/调用目标或 `SET_PC` 超出 `0..size-1`；`RET` 弹出非法返回地址或处理程序地址非法；执行越过程序末尾。 |
| `VASM206` | 非法寄存器下标 | 寄存器 API 与指令操作数：`reg_read`/`reg_write` 或执行的指令使用超出 `0..register_count-1` 的寄存器下标。 |
| `VASM207` | 非法或未注册的中断向量 | `INT` 或挂起中断投递时没有注册处理程序；`inject_interrupt` 或 `set_interrupt_handler` 的向量超出 `0..255`。 |
| `VASM208` | 保留 | 保留；当前实现不抛出，不要依赖它。 |
| `VASM209` | 未加载程序或 VM 状态非法 | 未加载程序就调用 `step`/`resume`（或 `set_pc`）、`Program` 句柄无效、操作需要不可用的 VM 状态，或传给 `configure` 的配置非法。 |
| `VASM210` | 特权违规 | 非特权指令是特权指令，且特权陷阱向量（`privilege_vector`，默认 13）没有注册处理程序。消息：`line N: privilege violation: <INSTR> requires privileged mode`。若注册了陷阱处理程序，则改为投递陷阱且不抛出致命错误。 |
| `VASM211` | 未知 Larkin 符号或 `CALL_LK` 回调失败 | `CALL_LK name` / `call_larkin(name)` 的 `name` 从未导出，或已注册回调失败。 |
| `VASM212` | 挂起中断队列溢出 | `inject_interrupt` 时挂起 FIFO 队列已满 256 项。 |

## 4. 与 VC784 状态码对齐

`VC784-ADAPT-001` 第 4 条登记了 VC784 桥接层使用的 `VASM2xx` ↔ `ST_*`
（TRM 6.3）映射。登记表由 VC784 维护方维护，[adaptation.md](adaptation.md) §4
引用其作为唯一来源，因此本页不重复其行。VAS 不得新增与 `ST_*` 冲突却未经双方
共同登记的码；未登记码在 VC784 侧按 `ST_FAULT` 或 `ST_UNDEFINED` 处理并记入勘误。
`ci/bridge-interop.py` 触发并捕获全部「已登记」项（`VASM203`、`VASM205`、
`VASM206`、`VASM207`、`VASM209`、`VASM210`、`VASM211`）；待双方确认项不计入断言。

## 5. 处理错误

在 Larkin 中，用 `except CustomError(E, "VASMxxx")` 捕获特定错误码，或用
`except CustomError(E, _)` 这类模式捕获任意 VirtualASM 错误；错误的 `message` 字段携带完整的
`line N: ...` 文本：

```larkin
import vas

fn boot() -> Bool {
    try {
        let result = vas::exec("PRIV_ON\nCALL_LK kernel_main\nHALT\n")
        result.halted
    } except CustomError(E, "VASM210") as err {
        println("privilege trap: " + err.message)
        false
    } except CustomError(E, "VASM211") as err {
        println("missing kernel symbol: " + err.message)
        false
    }
}
```

例如，`vas::exec("PRIV_OFF\nHALT\n")` 会抛出可捕获的 `VASM210`，消息为
`line 2: privilege violation: HALT requires privileged mode`（该程序没有为向量 13 注册陷阱
处理程序）。

在 Python 中，捕获 `VasError` 并检查 `code`、`line` 与 `message`：

```python
from larkin.vas import VM, VasError, assemble

try:
    VM().run(assemble("MOVI r0, 1\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n"))
except VasError as err:
    print(err.code, err.line, str(err))
    # VASM202 3 line 3: ...   （"line N: " 之后的 detail 描述具体故障）
```

## 6. 另见

* [instructions.md](instructions.md) —— 指令行为与故障条件。
* [interrupts.md](interrupts.md) —— 语境中的 `VASM207`、`VASM210`、`VASM212`。
* [api.md](api.md) —— 哪个调用抛出哪个错误码。
* [../error-codes.md](../error-codes.md) —— 编译器诊断（`E*`/`W*`/`R*`）。

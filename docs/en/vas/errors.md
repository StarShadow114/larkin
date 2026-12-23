# VirtualASM errors (`VASM1xx` / `VASM2xx`)

VirtualASM reports failures as structured errors with a stable code and a
message that always begins with `line N: `. Assembly errors use `VASM1xx`;
runtime errors use `VASM2xx`.

## 1. Error format and propagation

* **Message format.** Every VirtualASM error message starts with `line N: `
  (a stable contract). `N` is the line of the offending instruction. For API
  primitives that have no instruction, `N` is the line of the current or last
  instruction, or `1` before any instruction has executed.
* **Python.** Errors are `larkin.vas.VasError` with `.code` (`"VASM101"` …),
  `.line` (`int`) and `.message` (the detail text **without** the `"line N: "`
  prefix); `str(err)` is `line N: <detail>`. Assembly errors are raised by
  `assemble`; runtime errors by `run`, `resume`, `step` and the failing
  primitive.
* **Larkin.** `vas::run`, `vas::step`, `vas::resume`, `vas::exec`,
  `vas::runvasfile`, `assemble` and the primitives raise catchable errors of the form
  `CustomError(E, "VASMxxx", "line N: ...")`, so `try`/`except` works; the bound
  `err.code` is the `VASMxxx` string and `err.message` is the full
  `line N: ...` text:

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

* `VASM` codes are VirtualASM library codes, not compiler message-table codes.
  The compiler diagnostic catalog (152 `E`/`W`/`R` codes) is documented in
  [../error-codes.md](../error-codes.md); `VASM*` codes are never emitted by
  the parser, checker or bytecode VM.

## 2. Assembly errors (`VASM101`–`VASM105`)

Raised while assembling source text (`assemble`, `vas::assemble`,
`vas::exec`, `vas::run`). `N` is the source line of the offending instruction
or label.

| Code | Meaning | Typical situations |
|---|---|---|
| `VASM101` | Syntax error | Malformed line, stray token, bad label syntax, a label not followed by a valid instruction. |
| `VASM102` | Unknown mnemonic | A mnemonic that is not in the instruction table (for example `FROB`). |
| `VASM103` | Invalid operand | Wrong operand count, wrong operand form, an invalid register name, an immediate that is not a valid signed 64-bit value, an out-of-range vector, or an unexpected operand on a no-operand instruction. |
| `VASM104` | Undefined label | A jump/call target that was never defined. |
| `VASM105` | Duplicate label | Two labels with the same (case-sensitive) name. |

```text
MOVI r0, 1
FROB
HALT
```

Running this with `vas::exec` reports a `VASM102` with a message beginning
`line 2: `.

## 3. Runtime errors (`VASM201`–`VASM212`)

Raised by `run`/`resume`/`step`/`exec`, by the primitives, and by interrupt
delivery. `N` is the line of the instruction being executed (or the API rule in
section 1).

| Code | Meaning | Typical situations |
|---|---|---|
| `VASM201` | Stack overflow, underflow or invalid SP | `PUSH` with `sp < 0`; `POP`/`RET`/`IRET` with `sp >= memory_size`; `CALL` or interrupt frame when the stack is full; `SET_SP` with an invalid stack pointer. |
| `VASM202` | Division or modulo by zero | `DIV`/`MOD` with `rB == 0`. |
| `VASM203` | Invalid memory access | `LOAD`/`STORE` with an address outside `0..memory_size-1`; `mem_read`/`mem_write` with an out-of-range address. |
| `VASM204` | Step limit exceeded | More than `step_limit` (default 1,000,000) instructions executed in one run without reaching `HALT`; `HALT` itself counts as an executed step. |
| `VASM205` | Invalid instruction pointer | Jump/call target or `SET_PC` outside `0..size-1`; an invalid return address popped by `RET` or an invalid handler address; running past the end of the program. |
| `VASM206` | Invalid register index | Register API and instruction operands: `reg_read`/`reg_write` or an executed instruction with a register index outside `0..register_count-1`. |
| `VASM207` | Invalid or unregistered interrupt vector | `INT` or pending-interrupt delivery with no registered handler; `inject_interrupt` or `set_interrupt_handler` with a vector outside `0..255`. |
| `VASM208` | Reserved | Reserved; not emitted by the current implementation. Do not rely on it. |
| `VASM209` | No program loaded or invalid VM state | Calling `step`/`resume` (or `set_pc`) without a loaded program, an invalid `Program` handle, an operation that requires VM state that is not available, or an invalid configuration passed to `configure`. |
| `VASM210` | Privilege violation | An unprivileged instruction is privileged and no handler is registered for the privilege trap vector (`privilege_vector`, default 13). Message: `line N: privilege violation: <INSTR> requires privileged mode`. If a trap handler is registered, the trap is delivered instead and no fatal error is raised. |
| `VASM211` | Unknown Larkin symbol or `CALL_LK` callback failure | `CALL_LK name` / `call_larkin(name)` where `name` was never exported, or the registered callback failed. |
| `VASM212` | Pending interrupt queue overflow | `inject_interrupt` when the pending FIFO queue already holds 256 entries. |

## 4. VC784 status-code alignment

`VC784-ADAPT-001` clause 4 registers the `VASM2xx` ↔ `ST_*` (TRM 6.3)
mappings used by the VC784 bridge. The registration table is maintained by
the VC784 maintainer and cited as the single source in
[adaptation.md](adaptation.md) §4, so this page does not repeat its rows.
VAS shall not add a code that conflicts with `ST_*` without a jointly
registered mapping; unregistered codes are treated as `ST_FAULT` or
`ST_UNDEFINED` on the VC784 side and recorded in its errata.
`ci/bridge-interop.py` triggers and catches every "registered" row
(`VASM203`, `VASM205`, `VASM206`, `VASM207`, `VASM209`, `VASM210`,
`VASM211`); rows awaiting joint confirmation are not part of the assertion.

## 5. Handling errors

From Larkin, catch the specific code with `except CustomError(E, "VASMxxx")`,
or catch any VirtualASM error with `except CustomError(E, _)`-style patterns;
the error's `message` field carries the full `line N: ...` text:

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

For example, `vas::exec("PRIV_OFF\nHALT\n")` raises a catchable `VASM210` whose
message is `line 2: privilege violation: HALT requires privileged mode` (there
is no trap handler registered for vector 13 in that program).

From Python, catch `VasError` and inspect `code`, `line` and `message`:

```python
from larkin.vas import VM, VasError, assemble

try:
    VM().run(assemble("MOVI r0, 1\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n"))
except VasError as err:
    print(err.code, err.line, str(err))
    # VASM202 3 line 3: ...   (the detail after "line N: " names the fault)
```

## 6. See also

* [instructions.md](instructions.md) — instruction behaviour and fault
  conditions.
* [interrupts.md](interrupts.md) — `VASM207`, `VASM210`, `VASM212` in context.
* [api.md](api.md) — which call raises which code.
* [../error-codes.md](../error-codes.md) — compiler diagnostics (`E*`/`W*`/`R*`).

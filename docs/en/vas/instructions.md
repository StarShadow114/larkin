# VirtualASM instruction set and machine model

This page is the reference for the VirtualASM machine: assembly syntax, the
complete instruction table, memory/register/stack behaviour and privilege
rules. See [api.md](api.md) for the Python and Larkin APIs and
[interrupts.md](interrupts.md) for interrupt delivery.

## 1. Assembly language

* One instruction per line. Blank lines are ignored; `;` or `#` starts a comment
  that runs to the end of the line.
* A label is `[A-Za-z_][A-Za-z0-9_]*` followed by `:`. A label may stand on its
  own line or precede an instruction on the same line; labels are
  case-sensitive and must be unique (**VASM105**). Unknown labels are
  **VASM104**.
* Mnemonics and register names are case-insensitive (`MOVI`/`movi`,
  `r0`/`R0`); labels are case-sensitive. `HLT` is accepted as an alias of
  `HALT`; the disassembler always prints `HALT`.
* Immediates are decimal or `0x` hexadecimal with an optional sign (`-5`, `42`,
  `0x1F`). They are parsed as signed 64-bit values; out-of-range values are
  **VASM103**.
* Labels and jump/call targets are **instruction indices** (`0..size-1`), not
  word addresses. Program counters and jump targets are validated against the
  program size (**VASM205**).
* **PC advance:** the program counter is advanced to the next instruction before
  the current instruction executes. `GET_PC` therefore returns the *next* PC,
  and `CALL`/interrupt frames push the *next* PC as the return address.
* All source operands are read before the destination register is written, so
  `ADD r0, r0, r1` and `MOV r0, r0` are well defined.
* Register operands are written `r0`, `r1`, … The assembler accepts register
  indices `0..65535` syntactically; executing an instruction whose register
  index is outside the configured register count (default 16, `r0`–`r15`)
  raises **VASM206**. Malformed operands (wrong count or form, invalid register
  name, out-of-range immediate or vector) are **VASM103**.

A small program:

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

## 2. Instruction reference

Register operands: `rD` destination, `rA`/`rB`/`rS` sources. `imm` is an
immediate, `label` an instruction index. "Privileged" means the instruction
requires privileged mode unless a privilege-trap handler is registered (see
section 5).

| Instruction | Form | Semantics and side effects | Mode | Flags |
|---|---|---|---|---|
| `MOVI` | `MOVI rD, imm` | `rD = imm` (64-bit signed). | any | — |
| `MOV` | `MOV rD, rS` | Copy register. | any | — |
| `ADD` | `ADD rD, rA, rB` | `rD = rA + rB` (64-bit wrapping). | any | — |
| `SUB` | `SUB rD, rA, rB` | `rD = rA - rB` (64-bit wrapping). | any | — |
| `MUL` | `MUL rD, rA, rB` | `rD = rA * rB` (64-bit wrapping). | any | — |
| `DIV` | `DIV rD, rA, rB` | Truncating division toward zero; `rB == 0` is **VASM202**. | any | — |
| `MOD` | `MOD rD, rA, rB` | Remainder with the sign of the dividend; `rB == 0` is **VASM202**. | any | — |
| `AND` | `AND rD, rA, rB` | Bitwise AND. | any | — |
| `OR` | `OR rD, rA, rB` | Bitwise OR. | any | — |
| `XOR` | `XOR rD, rA, rB` | Bitwise XOR. | any | — |
| `NEG` | `NEG rD, rA` | Arithmetic negation (`-rA`, wrapping). | any | — |
| `NOT` | `NOT rD, rA` | Bitwise complement (`~rA`). | any | — |
| `CMP` | `CMP rA, rB` | Signed compare: `cmp_flag = -1` if `rA < rB`, `0` if equal, `1` if `rA > rB`. | any | sets `cmp_flag` |
| `JMP` | `JMP label` | `pc = label`. | any | — |
| `JZ` | `JZ label` | Jump if `cmp_flag == 0`. | any | — |
| `JEQ` | `JEQ label` | Jump if `cmp_flag == 0` (alias of `JZ`). | any | — |
| `JNZ` | `JNZ label` | Jump if `cmp_flag != 0`. | any | — |
| `JGT` | `JGT label` | Jump if `cmp_flag > 0`. | any | — |
| `JLT` | `JLT label` | Jump if `cmp_flag < 0`. | any | — |
| `LOAD` | `LOAD rD, [rA]` | `rD = mem[rA]`; address outside `0..memory_size-1` is **VASM203**. | any | — |
| `STORE` | `STORE [rA], rS` | `mem[rA] = rS` (wrapped to signed 64 bits); out-of-range address is **VASM203**. | any | — |
| `PUSH` | `PUSH rS` | `sp -= 1; mem[sp] = rS`; `sp < 0` is **VASM201** (stack overflow). | any | — |
| `POP` | `POP rD` | `rD = mem[sp]; sp += 1`; `sp >= memory_size` is **VASM201** (stack underflow). | any | — |
| `CALL` | `CALL label` | Push the next PC, then `pc = label`; stack overflow is **VASM201**. | any | — |
| `RET` | `RET` | Pop a PC (`RET` underflow is **VASM201**) and jump to it. | any | — |
| `SET_SP` | `SET_SP imm` | `sp = imm`; an invalid stack pointer is **VASM201**. | **privileged** | — |
| `GET_SP` | `GET_SP rD` | `rD = sp` (unprivileged read). | any | — |
| `SET_PC` | `SET_PC imm` | `pc = imm`; must be `0..size-1`, otherwise **VASM205**. | **privileged** | — |
| `GET_PC` | `GET_PC rD` | `rD =` the next PC (the current instruction's successor). | any | — |
| `PRIV_ON` | `PRIV_ON` | `privileged = True`. | **privileged** | — |
| `PRIV_OFF` | `PRIV_OFF` | `privileged = False`. | **privileged** | — |
| `CALL_LK` | `CALL_LK name` | Invoke the exported Larkin function `name` synchronously with no arguments; an `Int` return value goes to `r0`, anything else leaves `r0` unchanged. Unknown symbol or callback failure is **VASM211**. | **privileged** | — |
| `INT` | `INT vector` | Software interrupt: `0..255`; a registered handler is required (else **VASM207**); push the next PC, then flags; `pc = handler`; `privileged = True`; `IF = False`. Allowed in any mode. | any | — |
| `IRET` | `IRET` | Pop flags, then PC; restore `privileged = flags & 1` and `IF = (flags >> 1) & 1`; stack underflow is **VASM201**. | **privileged** | — |
| `EI` | `EI` | `IF = True`; pending interrupts are delivered at the next instruction boundary. | **privileged** | — |
| `DI` | `DI` | `IF = False`. | **privileged** | — |
| `HALT` | `HALT` (alias `HLT`) | `halted = True`; `pc` stays at the next instruction; counts as one executed step. | **privileged** | — |
| `NOP` | `NOP` | Nothing (advance to the next instruction). | any | — |

## 3. Memory, registers and words

* **Word-addressed memory.** Memory is a sequence of `memory_size` cells
  (default **65536**), addressed `0..memory_size-1`. It is not byte-addressed;
  every address names one word.
* **64-bit signed words.** Each memory cell and each register holds a signed
  64-bit two's-complement integer. Arithmetic and stores wrap on overflow, the
  same as Larkin's `Int`. `mem_write`/`reg_write` wrap values to signed 64 bits;
  `mem_read`/`reg_read` return signed values.
* **Registers.** Default **16** registers, `r0..r15` (indices
  `0..register_count-1`), all initialised to `0` by `load`. The count is
  configurable (`register_count` in Python, `vas::configure` in Larkin).
* **Stack.** `sp` is a memory address in `0..memory_size`, initially
  `memory_size`. The stack grows downward and shares memory with data: `PUSH`
  does `sp -= 1; mem[sp] = v` (`sp < 0` is **VASM201**); `POP` does
  `v = mem[sp]; sp += 1` (`sp >= memory_size` is **VASM201**). `CALL`/`RET` and
  interrupt frames use the same stack.
* **Vector table.** `vector_table_base .. vector_table_base + 255` (default base
  `0x100`, so `0x100`–`0x1FF`) is a 256-word table; `mem[base + v]` is the
  handler instruction address for vector `v`. `0` means "unregistered".
  `set_interrupt_handler(vector, address)` writes the table; assembly can also
  `STORE` entries directly. See [interrupts.md](interrupts.md).
* **Comparison flag and interrupt flag.** `cmp_flag` is `-1`, `0` or `1`,
  changed only by `CMP`. `IF` (interrupts enabled) is initially `false` and is
  changed by `EI`/`DI`, by interrupt entry (`false`) and by `IRET` (restored
  from the saved flags). The saved flags word uses bit 0 for the previous
  privileged state and bit 1 for the previous IF.
* **No I/O instructions.** VirtualASM has no `PRINT`, input, string or float
  instruction. Observable output happens through `CALL_LK` callbacks into
  Larkin (for example a kernel function that calls `println`), or by inspecting
  registers and memory from the host API after execution.

## 4. Execution model

* `load(program)` resets the execution state: `pc = 0`, `steps = 0`,
  `halted = false`, registers and memory to `0`, `sp = memory_size`,
  `privileged = start_privileged`, `interrupts_enabled =` the configured initial
  value, `cmp_flag = 0`, pending interrupts cleared. Exported symbols are kept.
* `step()` executes one instruction, or delivers one pending interrupt at the
  start of the step. If delivery happens, `step()` returns immediately without
  executing an instruction.
* `resume()` runs until `HALT`, delivering pending interrupts at instruction
  boundaries and raising `VasError` on a fault. `run(program)` loads (if given)
  and resumes.
* The step limit defaults to **1,000,000** executed instructions per run (a
  `HALT` counts as one step); exceeding it is **VASM204**. A program that runs
  past the end of its instructions, or jumps to an address outside
  `0..size-1`, is **VASM205**.
* A halted VM (`halted = True`) is stable: further `step()`/`resume()` calls
  return the halted result unchanged. Loading a new program resets it.

## 5. Privilege rules

The VM starts privileged (`start_privileged = True` by default). The
**privileged** instructions are:

```text
SET_SP  SET_PC  PRIV_ON  PRIV_OFF  CALL_LK  IRET  EI  DI  HALT
```

All other instructions are allowed in any mode, including `GET_SP`, `GET_PC`,
`INT`, arithmetic, jumps, memory access, `PUSH`/`POP` and `CALL`/`RET`.

If an unprivileged instruction is one of the privileged instructions:

* If the **privilege trap vector** (`privilege_vector`, default **13**) has a
  registered handler in the vector table, the VM delivers a trap like an
  interrupt: push the next PC, then the flags; `pc = handler`;
  `privileged = True`; `IF = False`. The saved return address is the **next**
  instruction, so `IRET` resumes after the faulting instruction rather than
  retrying it. No fatal error is raised.
* If no handler is registered for the trap vector, the VM raises **VASM210**
  with a message like
  `line N: privilege violation: <INSTR> requires privileged mode`.

`INT` is allowed in unprivileged mode; the interrupt entry itself sets
`privileged = True` and `IF = False`. `IRET` is privileged and restores both
from the saved flags. See [interrupts.md](interrupts.md) for the frame layout.

## 6. Worked example: a loop and host inspection

Because there is no `PRINT` instruction, run the loop example in section 1 and
inspect the result from Python (or call back into Larkin with `CALL_LK`, as in
[fakeos.md](fakeos.md)):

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

The loop runs 6 times: `CMP`, `JGT`, `ADD`, `MOVI`, `ADD`, `JMP` (6
instructions × 6 = 36) plus the final `CMP`, `JGT` and `HALT` (3) — 39 steps —
and sums 1 through 6 into `r0`.

## 7. See also

* [api.md](api.md) — assembling, loading, stepping, primitives.
* [interrupts.md](interrupts.md) — vectors, `INT`/`IRET`, `inject_interrupt`.
* [errors.md](errors.md) — `VASM101`–`VASM212`.
* [fakeos.md](fakeos.md) — `CALL_LK` and the FakeOS demo.
* [primer.md](primer.md) — an assembly crash course.

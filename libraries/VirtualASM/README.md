# VirtualASM (`vas`)

**VirtualASM** gives you a small, real virtual assembly machine inside the
Larkin VM. `vas::` provides the ability to execute virtual assembly inside the
Larkin VM, for building simulated operating systems (FakeOS), teaching
demonstrations, and scenarios that need low-level instruction control.
**It is not a general-purpose programming interface and provides no sandbox
isolation guarantee.**

> `vas::` 提供在 Larkin VM 内执行虚拟汇编的能力，用于构建模拟操作系统、教学演示、
> 以及需要底层指令控制的场景。它不是通用编程接口，不提供沙箱隔离保证。

| | |
|---|---|
| Package name (lmm) | `vas` |
| Display name | VirtualASM |
| Version | `1.0.1` |
| Import in Larkin | `import vas` → `vas::...` |
| Package source | `src/mod.lk` (the public `vas` module) |
| Python engine | `larkin.vas` (built into the Larkin toolchain) |
| Packed docs | `README.md`, `docs/ASM-PRIMER.md` |
| License | MIT (see `LICENSE`) |
| VC784 adaptation | `适配 vc784 >= 1.0.2` (VirtualCPU-VC784, maintained by StarShadow114) |

The engine (`larkin/vas.py` and the `_vas_*` builtins) is part of Larkin
0.2.4-PreRelease1; this lmm package is the official extension library that
installs the public `vas` module and its documentation into a project. It is
**not** part of the compiler's standard library: a project that uses `vas::`
must declare the `vas` package.

> **New to assembly?** Read the packed crash course
> [`docs/ASM-PRIMER.md`](docs/ASM-PRIMER.md) first — it is a friendly
> step-by-step introduction written for FakeOS authors.

## 0. VC784 adaptation statement

**VirtualASM (`vas` 1.0.0 and 1.0.1) adapts `vc784 >= 1.0.2`.** VirtualCPU-VC784 is an
**independent third-party package** maintained by StarShadow114; its lmm
package name is `vc784`, its normative architectural entry point is the
[TRM](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm),
and the bridge contract is
[Appendix A](https://github.com/StarShadow114/larkin-packages/blob/main/packages/vc784/vc784-1.0.2.lm)
(extracted as `.larkin-venv/packages/vc784/docs/TRM.md` and
`docs/APPENDIX_VAS.md`). The adaptation relationship is recorded by
`VC784-ADAPT-001` r1p0, confirmed by the VAS maintainer; the VAS-side record
is `docs/{en,zh}/vas/adaptation.md`, and the "Bridge agreement with VC784"
section of `VASM_SPEC.md` is the confirmation reference that makes it
effective.

The state mapping in Appendix A.3/A.4 is the **only valid convention** and
belongs to the VC784 maintainer; VAS neither redefines nor copies it here.
VAS keeps `StepResult` semantics and the `vas::` primitive signatures used by
the bridge stable, and enforces Appendix A.8 conformance through
`ci/bridge-interop.py`. VAS does **not** declare a dependency on `vc784`
(`vc784` 1.0.2 already depends on `vas` 1.0.0), so the version floor lives in
this statement rather than a `packages:` entry. **VAS and VC784 interoperate
through the bridge layer**: VC784 is not part of VAS, a VAS submodule or a
built-in backend, and its source, docs and interfaces are not merged into the
`vas` package, Larkin `stdlib` or the `vas::` namespace. Precedence: Appendix A
> protocol clauses > descriptive README text.

`vas` 1.0.1 syncs the published package with this repository's current VAS
source: it publishes this adaptation statement in the packed README and
ships `vas::runvasfile` (already documented in `VASM_SPEC.md` and the v0.2.4
notes), with **no breaking change** — `StepResult` and every `vas::`
signature used by the bridge are unchanged, so the `vc784 >= 1.0.2` floor
stays put (clause 2.3). `vc784` 1.0.2 still pins `vas: "1.0.0"`, so the
bridge interop check continues to install 1.0.0.

> **适配声明（中文）：VirtualASM（`vas` 1.0.0 与 1.0.1）适配 `vc784 >= 1.0.2`。**
> VirtualCPU-VC784 由 StarShadow114 维护，是独立第三方包，lmm 包名为 `vc784`；
> TRM 与附录 A 是状态映射的唯一规范性来源（见上方链接）。适配协议为
> `VC784-ADAPT-001` r1p0，已由 VAS 维护方确认。VAS 与 VC784 通过桥接层互操作，
> 不存在合并或吸收关系；VAS 侧记录见 `docs/zh/vas/adaptation.md`。

## 1. Installing

```sh
larkin lmm add vas@1.0.1
```

or declare it in `project.yml` and let `larkin run` install it automatically:

```yaml
packages:
  vas: "1.0.1"
```

Installed packages live in `.larkin-venv/` and are reused offline. For a local
or custom registry, pass `--registry /path/to/registry` to `lmm add`, or set
`lmm.registry` in `project.yml`.

After installation the package is extracted to
`.larkin-venv/packages/vas/`:

```text
.larkin-venv/packages/vas/
  larkin-package.json      package manifest
  src/mod.lk               the public `vas` module (import vas)
  README.md                this document
  docs/ASM-PRIMER.md        the Chinese ASM crash course (also packed in the .lm)
  LICENSE
```

`larkin lmm list` shows the installed version; `larkin lmm info vas` shows
registry metadata (including 1.0.0 and 1.0.1).

## 2. Quick start (Larkin)

```larkin
import vas

fn main() -> Void {
    // r0 = 6; r1 = 7; r2 = r0 * r1; halt
    let result = vas::exec("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n")
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
    println("r2=" + str(vas::reg_read(2)))
}
```

Output:

```text
halted=true steps=4
r2=42
```

The Python API is available as `larkin.vas`:

```python
from larkin.vas import VM, assemble

vm = VM()
result = vm.run(assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n"))
print("halted =", result.halted, "steps =", result.steps)
print("r2 =", vm.reg_read(2))
```

## 3. Larkin API (`import vas`)

`src/mod.lk` is the public `vas` module. All exported classes and functions
below are reachable as `vas::Program`, `vas::assemble(...)`, and so on.

### 3.1 Classes

```larkin
class Program {
    size: Int          // number of instructions
    ops: [Str]         // readable mnemonic per instruction, e.g. ["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]
}

class StepResult {
    halted: Bool
    pc: Int
    steps: Int
    privileged: Bool
    interrupts_enabled: Bool
}
```

* `Program` is an immutable value returned by `vas::assemble`; `size` and `ops`
  describe the assembled program. (`Program` also carries an internal handle
  used by the runtime; treat it as opaque.)
* `StepResult` is a snapshot of the current Instance after `run`/`exec`/`step`/
  `resume`. `pc` is the next instruction index, `steps` is the number of
  executed instructions (including `HALT` when it was executed), `privileged`
  is the current privilege mode and `interrupts_enabled` is the `IF` flag.

### 3.2 Functions

| Function | Description |
|---|---|
| `vas::assemble(text: Str) -> Program` | Two-pass assemble (`labels` first). Errors raise `CustomError(E, "VASM1xx", "line N: ...")`. |
| `vas::disassemble(program: Program) -> Str` | Canonical, re-assemblable text: synthetic labels for jump/call targets (`L0:`…), `HLT` normalized to `HALT`, no comments, no trailing newline. Round trip holds. |
| `vas::load(program: Program) -> Void` | Load `program` and reset execution state (see below). |
| `vas::run(program: Program) -> StepResult` | Load and run until `HALT`; returns the final state. |
| `vas::exec(source: Str) -> StepResult` | Assemble `source` and run it until `HALT`. |
| `vas::runvasfile(path: Str) -> StepResult` | Read the `.vas` source at `path` (`std::io::read_file`) and run it; short for "run vas file", equivalent to `vas::exec(io::read_file(path))`. |
| `vas::step() -> StepResult` | Execute one instruction, or deliver one pending interrupt, then return the state. A halted VM returns the halted state unchanged. |
| `vas::resume() -> StepResult` | Continue from the current position until `HALT`. |
| `vas::inject_interrupt(vector: Int) -> Void` | Queue an external interrupt (vector `0..255`). |
| `vas::set_interrupt_handler(vector: Int, address: Int) -> Void` | Write a handler address into the vector table (`address` `0` unregisters). |
| `vas::export(name: Str, function: Any) -> Void` | Register a Larkin function so assembly `CALL_LK name` can invoke it. |
| `vas::call_larkin(name: Str) -> Int` | Invoke an exported Larkin function directly; returns its `Int` result. |
| `vas::set_sp(addr: Int) -> Void` / `vas::get_sp() -> Int` | Set / read the stack pointer. |
| `vas::set_pc(addr: Int) -> Void` / `vas::get_pc() -> Int` | Set / read the program counter. |
| `vas::set_privileged(flag: Bool) -> Void` / `vas::is_privileged() -> Bool` | Switch / query privileged mode. |
| `vas::halt() -> Void` | Halt the active instance. |
| `vas::mem_read(addr: Int) -> Int` / `vas::mem_write(addr: Int, value: Int) -> Void` | Read / write one memory word. |
| `vas::reg_read(index: Int) -> Int` / `vas::reg_write(index: Int, value: Int) -> Void` | Read / write one register. |
| `vas::configure(memory_size: Int, register_count: Int, step_limit: Int) -> Void` | Replace and reset the current thread's instance with a new configuration. An invalid configuration raises `CustomError(E, "VASM209", ...)`. |
| `vas::memory_size() -> Int`, `vas::register_count() -> Int`, `vas::step_limit() -> Int` | Current configuration values. |

Notes:

* `vas::run`, `vas::exec`, `vas::runvasfile`, `vas::step` and `vas::resume`
  raise catchable Larkin errors `CustomError(E, "VASMxxx", "line N: ...")` —
  see section 8. A missing or unreadable `.vas` path fails as a file I/O error
  before assembly.
* Integer values written through `vas::reg_write` / `vas::mem_write` and by
  instructions are wrapped to signed 64 bits (two's complement).
* Every Larkin thread has its own current VirtualASM instance (default
  configuration: 65536 memory words, 16 registers, step limit 1,000,000).
  `vas::configure(memory_size, register_count, step_limit)` replaces and resets
  that thread's instance; `vas::load(program)` resets execution state but keeps
  exported symbols.

### 3.3 Resetting state with `load`

`load(program)` fixes the program and resets:

* `pc = 0`, `steps = 0`, `halted = false`;
* all registers and all memory words to `0`;
* `sp = memory_size`, `privileged = start_privileged` (default `true` for the
  Larkin instance), `interrupts_enabled = false`;
* the comparison flag `cmp_flag = 0` (equal);
* pending external interrupts are cleared;
* exported symbols are **kept**.

## 4. Python API (`larkin.vas`)

```python
from larkin.vas import (
    VM, StepResult, Program, VasError,
    assemble, disassemble, execute,
)
```

### 4.1 Module-level helpers

| Name | Description |
|---|---|
| `assemble(text: str) -> Program` | Two-pass assembler (`labels` first). Raises `VasError` on error. `Program.size` is the instruction count; `Program.ops` is the list of readable mnemonics (e.g. `["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]`). |
| `disassemble(program: Program) -> str` | Canonical, assemble-able source. Jump/call targets get synthetic labels (`L0:`, `L1:`, …), `HLT` is normalized to `HALT`, there are no comments and no trailing newline. `disassemble(assemble(disassemble(p))) == disassemble(p)`. |
| `execute(text: str, **vm_kwargs) -> StepResult` | Convenience: create a `VM(**vm_kwargs)`, assemble and run `text`, return the final `StepResult`. |

### 4.2 `VasError`

```python
class VasError(Exception):
    code: str      # "VASM1xx" (assembly) or "VASM2xx" (runtime)
    line: int      # offending instruction line (1-based)
    message: str   # detail text WITHOUT the "line N: " prefix
```

`str(err)` is always `"line {line}: {message}"` and therefore starts with
`"line {line}: "` (stable contract). Example: `str(err)` may be
`line 2: unknown mnemonic 'FROB'` (the detail text after the prefix varies by
error; use `err.message` when you want the detail without the prefix).

### 4.3 `StepResult`

Fields: `halted: bool`, `pc: int`, `steps: int`, `privileged: bool`,
`interrupts_enabled: bool`.

### 4.4 `VM`

```python
VM(*, memory_size=65536, register_count=16, step_limit=1_000_000,
   start_privileged=True, vector_table_base=0x100,
   interrupts_enabled=False, privilege_vector=13, symbols=None)
```

* Invalid configuration raises `ValueError` (for example `memory_size` must be
  large enough for the vector table: at least `256 + vector_table_base`;
  `register_count` must be at least 1; `step_limit` must be non-negative;
  `privilege_vector` must be in `0..255`; `start_privileged` and
  `interrupts_enabled` must be booleans).
* `load(program)` — install `program` and reset state exactly as described in
  section 3.3 (exported symbols are kept).
* `step() -> StepResult` — execute one instruction. If an external interrupt is
  pending and interrupts are enabled, one interrupt is delivered instead and
  `step()` returns immediately without executing an instruction (delivery does
  not increment `steps`). A halted VM returns the halted result unchanged.
* `resume() -> StepResult` — continue until `HALT`; raises `VasError` on fault.
* `run(program=None) -> StepResult` — `load(program)` when given, then `resume()`.
* `export(name: str, fn)` — register a Python callable for assembly
  `CALL_LK name` / `call_larkin(name)`. The callable is invoked with no
  arguments; an `int` return value is written to `r0` (anything else is
  ignored; returning `None` is fine).
* `call_larkin(name: str)` — invoke a registered symbol directly and return its
  result; a missing symbol raises `VasError` with code `VASM211`.
* Primitives: `set_sp(addr)`, `get_sp()`, `set_pc(addr)`, `get_pc()`,
  `set_privileged(flag)`, `is_privileged()`, `halt()`, `mem_read(addr)`,
  `mem_write(addr, value)`, `reg_read(index)`, `reg_write(index, value)`,
  `inject_interrupt(vector)`, `set_interrupt_handler(vector, address)`.
* Readable state: `pc`, `sp`, `privileged`, `interrupts_enabled`, `halted`,
  `steps`, `registers` (list), `memory` (list).
* `VM.run`/`step`/`resume` set the active VirtualASM VM while running, so a
  Larkin callback invoked through `CALL_LK` can use `vas::halt()` and the other
  `vas::` primitives on the running instance.

## 5. Machine model

### 5.1 Memory, words and registers

* Memory is **word-addressed** (not byte-addressed): `memory_size` cells,
  addresses `0..memory_size-1`. The default is **65536 words**.
* Each memory cell and each register is a **signed 64-bit two's-complement
  integer**; arithmetic **wraps** on overflow (the same as Larkin `Int`).
  `mem_write` / `reg_write` wrap their value to signed 64 bits.
* Registers are configurable; default **16**: `r0..r15` (indices
  `0..register_count-1`).
* The **stack pointer `SP`** is a memory address in `0..memory_size`, initially
  `memory_size`. The stack grows downward and **shares memory** with data and
  code-free space:

  ```text
  PUSH rS:  sp = sp - 1;  mem[sp] = rS     (sp < 0            -> VASM201)
  POP  rD:  rD = mem[sp]; sp = sp + 1      (sp >= memory_size -> VASM201)
  ```

  `CALL`, `RET` and interrupt/privilege-trap frames use the same stack.
* The **vector table** lives at `vector_table_base .. vector_table_base + 255`
  (256 words; default base `0x100` = 256, so words `256..511`). Entry
  `mem[base + vector]` holds the handler's instruction address; `0` means
  "unregistered". `set_interrupt_handler` writes the table; assembly can also
  write entries with `STORE`.

### 5.2 Program counter and steps

* `pc` is an instruction index in `0..size-1`. It starts at `0` after `load`.
* The PC is advanced to the next instruction **before** the current instruction
  executes: `GET_PC` returns the next pc, `CALL` pushes the next pc, `INT` and
  privilege traps push the next pc as the return address.
* The default step limit is **1,000,000** executed instructions. `steps`
  includes `HALT` itself when `HALT` executes. Exceeding the limit raises
  `VASM204`.
* Executing past the end of the program, or jumping/`SET_PC`-ing to an invalid
  target, raises `VASM205`.
* All source operands are read before the destination is written, so
  `ADD r0, r0, r1` is well defined.

### 5.3 Privilege modes

* A fresh VM starts **privileged** (`start_privileged=True` by default; the
  Larkin default instance is also privileged at start).
* Privileged instructions are: `SET_SP`, `SET_PC`, `PRIV_ON`, `PRIV_OFF`,
  `CALL_LK`, `IRET`, `EI`, `DI`, `HALT`. `INT` is allowed in any mode.
* **Privilege trap:** if an unprivileged program executes a privileged
  instruction and the privilege-trap vector (`privilege_vector`, default `13`)
  has a registered handler in the vector table, the VM delivers a trap just
  like an interrupt: it pushes the **next pc**, then the flags word, sets
  `pc = handler`, `privileged = True`, `IF = False`. The faulting instruction
  is **not executed** and does **not** count as a step. The return address is
  the instruction after the faulting one, so `IRET` does not retry the faulting
  instruction. This is **not** a fatal error.
* If no handler is registered for the privilege-trap vector, the fault raises
  `VASM210`: `line N: privilege violation: <INSTR> requires privileged mode`.
* The kernel should keep privileged handlers short and drop back to user mode
  (`PRIV_OFF`) before returning to unprivileged code.

### 5.4 Interrupts

Interrupt frames and `IRET`:

* An interrupt pushes two words on the stack: first `return_pc`, then
  `flags`. `flags` bit 0 is the previous `privileged` flag and bit 1 is the
  previous `interrupts_enabled` (`IF`) flag (`flags = privileged + 2*IF`).
* Entry sets `privileged = True` and `IF = False`.
* `IRET` (privileged) pops `flags`, then `pc`, and restores
  `privileged = flags & 1`, `IF = (flags >> 1) & 1`. Stack underflow raises
  `VASM201`.

Software interrupts — `INT vector`:

* Allowed in any privilege mode; `vector` is `0..255`.
* The handler must be registered in `mem[vector_table_base + vector]`;
  otherwise `VASM207`.
* `return_pc` is the instruction after `INT`; same frame/entry as above.

External interrupts — `inject_interrupt(vector)`:

* Validates `vector` in `0..255` (else `VASM207` at the call) and appends it to
  a FIFO queue (capacity 256; a full queue raises `VASM212`).
* Before executing an instruction, if the queue is non-empty and `IF` is true,
  the VM pops one interrupt and delivers it: pushes the **current pc** (so
  `IRET` resumes at the interrupted instruction), pushes `flags`, sets
  `pc = handler`, `privileged = True`, `IF = False`. `steps` is **not**
  incremented for delivery.
* Delivery happens in `resume()` and at the start of `step()`. If `step()`
  delivers an interrupt, it returns immediately without executing an
  instruction.
* If the vector has no registered handler, delivery raises `VASM207`.

Registering handlers:

* From assembler: write the handler's instruction address into
  `mem[vector_table_base + vector]` with `STORE` (see the primer for a
  `GET_PC`-based technique to compute a label's address).
* From Larkin/Python: `vas::set_interrupt_handler(vector, address)` /
  `vm.set_interrupt_handler(vector, address)`; address `0` unregisters.
* Enable/disable delivery with `EI` / `DI` (privileged) or the VM's
  `interrupts_enabled` configuration (`inject_interrupt` still queues while
  `IF` is false; delivery waits until `IF` becomes true — `EI` makes pending
  interrupts deliverable at the next instruction boundary).

### 5.5 Calling Larkin from assembly — `CALL_LK`

* `vas::export(name, function)` registers a Larkin function; Python
  `VM.export(name, fn)` registers a Python callable.
* `CALL_LK name` (privileged) invokes the registered function synchronously with
  no arguments. If it returns an `Int`, that value is written to `r0`; any
  other return value leaves `r0` unchanged. Missing symbol or a callback
  failure raises `VASM211`.
* The callback runs on the Larkin VM. From a Larkin callback, `vas::halt()` (and
  other `vas::` primitives) operate on the active VirtualASM instance; calling
  `vas::halt()` halts the running VM.
* `vas::call_larkin(name)` / `vm.call_larkin(name)` invoke an exported symbol
  directly without executing an assembly instruction. In Larkin the result is
  an `Int` (`0` when the callback returns a non-`Int`); in Python the callback's
  return value is returned unchanged.

## 6. Assembly language reference

### 6.1 Source format

* One instruction per line; blank lines are ignored.
* `;` or `#` starts a comment running to the end of the line.
* A label is an identifier followed by `:`, on its own line or before an
  instruction. Label names are case-sensitive and match
  `[A-Za-z_][A-Za-z0-9_]*`; they must be unique and every jump/call target must
  exist.
* Mnemonics and register names are **case-insensitive** (`MOVI` / `movi`,
  `r0` / `R0`).
* Register operands are written `r0`, `r1`, … The assembler accepts register
  indices `0..65535` syntactically; executing an instruction whose register
  index is outside the machine's configured register count (default 16:
  `r0..r15`) raises `VASM206`. Immediates are decimal or `0x` hexadecimal with
  an optional leading `-` or `+`, and are parsed as signed 64-bit values (out
  of range → `VASM103`).
* Operands are comma-separated: `MOVI r0, -5`, `STORE [r1], r0`,
  `LOAD r2, [r1]`. Square brackets are part of the `LOAD`/`STORE` syntax; only
  register-indirect memory access is provided.
* PC and label addresses are **instruction indices** (`0..size-1`), not memory
  addresses.

### 6.2 Instruction table

| Instruction | Form and semantics | Flags | Privilege |
|---|---|---|---|
| `MOVI` | `MOVI rD, imm` — `rD = imm` | — | user |
| `MOV` | `MOV rD, rS` — `rD = rS` | — | user |
| `ADD` | `ADD rD, rA, rB` — `rD = rA + rB` (64-bit wrapping) | — | user |
| `SUB` | `SUB rD, rA, rB` — `rD = rA - rB` (64-bit wrapping) | — | user |
| `MUL` | `MUL rD, rA, rB` — `rD = rA * rB` (64-bit wrapping) | — | user |
| `DIV` | `DIV rD, rA, rB` — `rD = rA / rB`, truncates toward zero; `rB == 0` → `VASM202` | — | user |
| `MOD` | `MOD rD, rA, rB` — `rD = rA % rB`, sign of the dividend; `rB == 0` → `VASM202` | — | user |
| `AND` | `AND rD, rA, rB` — bitwise AND | — | user |
| `OR` | `OR rD, rA, rB` — bitwise OR | — | user |
| `XOR` | `XOR rD, rA, rB` — bitwise XOR | — | user |
| `NEG` | `NEG rD, rA` — arithmetic negation | — | user |
| `NOT` | `NOT rD, rA` — bitwise complement (`~`) | — | user |
| `CMP` | `CMP rA, rB` — signed compare; sets `cmp_flag` to `-1` (`rA < rB`), `0` (equal) or `1` (`rA > rB`) | sets `cmp_flag` | user |
| `JMP` | `JMP label` — `pc = label` | — | user |
| `JZ` / `JEQ` | `JZ label` / `JEQ label` — jump if `cmp_flag == 0` | — | user |
| `JNZ` | `JNZ label` — jump if `cmp_flag != 0` | — | user |
| `JGT` | `JGT label` — jump if `cmp_flag > 0` | — | user |
| `JLT` | `JLT label` — jump if `cmp_flag < 0` | — | user |
| `LOAD` | `LOAD rD, [rA]` — `rD = mem[rA]`; out of range → `VASM203` | — | user |
| `STORE` | `STORE [rA], rS` — `mem[rA] = rS`; out of range → `VASM203` | — | user |
| `PUSH` | `PUSH rS` — `sp -= 1; mem[sp] = rS`; overflow → `VASM201` | — | user |
| `POP` | `POP rD` — `rD = mem[sp]; sp += 1`; underflow → `VASM201` | — | user |
| `CALL` | `CALL label` — push next pc; `pc = label`; overflow → `VASM201` | — | user |
| `RET` | `RET` — pop pc (underflow → `VASM201`); `pc = popped` (an invalid return address → `VASM205`) | — | user |
| `SET_SP` | `SET_SP imm` — `sp = imm`; invalid (outside `0..memory_size`) → `VASM201` | — | **privileged** |
| `GET_SP` | `GET_SP rD` — `rD = sp` | — | user |
| `SET_PC` | `SET_PC imm` — `pc = imm`; must be `0..size-1`, else `VASM205` | — | **privileged** |
| `GET_PC` | `GET_PC rD` — `rD = pc` (the next instruction's index) | — | user |
| `PRIV_ON` | enter privileged mode | — | **privileged** |
| `PRIV_OFF` | leave privileged mode | — | **privileged** |
| `CALL_LK` | `CALL_LK name` — call exported Larkin function `name`; `Int` return → `r0`; missing/failed → `VASM211` | — | **privileged** |
| `INT` | `INT vector` — software interrupt (`0..255`); unregistered vector → `VASM207`; pushes next pc then flags; `pc = handler`; `privileged = True`; `IF = False` | — | user |
| `IRET` | pop flags then pc; restore `privileged = flags&1`, `IF = (flags>>1)&1`; underflow → `VASM201` | — | **privileged** |
| `EI` | set `IF = True`; pending interrupts become deliverable at the next boundary | `IF` | **privileged** |
| `DI` | set `IF = False` | `IF` | **privileged** |
| `HALT` (alias `HLT`) | halt; `pc` stays at the next instruction; counts as one step | — | **privileged** |
| `NOP` | do nothing | — | user |

Notes:

* There is no `PRINT`, input or I/O instruction: VirtualASM is a bare machine.
  Output and system services go through `CALL_LK` (Larkin callbacks) or the
  host inspecting memory/registers.
* Register-indirect memory access only: to access word `0x20`, load the address
  into a register first (`MOVI r1, 0x20` then `LOAD r2, [r1]`).
* A program must reach `HALT`; running past the last instruction raises
  `VASM205`.
* `HALT` is privileged: an unprivileged program that executes `HALT` either
  takes the privilege trap (if a handler is registered for the privilege
  vector) or raises `VASM210`.

## 7. FakeOS pattern

VirtualASM is designed for a small simulated OS: a **bootloader written in
VirtualASM** plus a **kernel written in Larkin**, connected through `CALL_LK`
and, when needed, interrupts.

`boot.vas` (instruction indices are assigned by the assembler):

```text
; boot.vas -- minimal FakeOS bootloader
SET_SP 65536          ; stack at the top of the default 65536-word memory
PRIV_ON               ; make sure we run privileged
CALL_LK kernel_main   ; hand control to the Larkin kernel (synchronous)
HALT                  ; kernel returned: stop the machine
```

`kernel.lk` (compiled by the normal Larkin toolchain; `kernel_main` is
exported so the VirtualASM `CALL_LK` can find it):

```larkin
import vas

export fn kernel_main() -> Void {
    println("FakeOS kernel: hello from Larkin")
    // ... kernel work; may use vas::halt() to stop the VM immediately ...
    vas::halt()
}

fn main() -> Void {
    // Normal Larkin entry; an empty main lets `larkin build`/`check` succeed.
}
```

A pure-Larkin host (no Python needed) that boots the kernel:

```larkin
import vas

export fn kernel_main() -> Void {
    println("FakeOS kernel: hello from Larkin")
    vas::halt()
}

fn main() -> Void {
    vas::export("kernel_main", kernel_main)
    let boot = "SET_SP 65536\nPRIV_ON\nCALL_LK kernel_main\nHALT\n"
    let result = vas::exec(boot)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
}
```

How it runs:

1. `vas::export("kernel_main", kernel_main)` registers the Larkin function for
   `CALL_LK`.
2. `vas::exec(boot)` assembles `boot.vas` and starts the default instance:
   `SET_SP` sets the stack, `PRIV_ON` ensures privileged mode, `CALL_LK
   kernel_main` calls the Larkin kernel synchronously, and `HALT` stops after
   the kernel returns.
3. Inside the callback, `vas::halt()` halts the active instance immediately
   (the `HALT` instruction after `CALL_LK` is then never executed). If the
   kernel returns normally instead, the bootloader's `HALT` ends execution.
4. The returned `StepResult` reports `halted`, `pc`, `steps`, `privileged` and
   `interrupts_enabled`.

The repository also ships a Python demo at `demo/run.py` (boot.vas + kernel.lk
compiled through `larkin.build` and executed with `larkin.vas.VM.export`). See
`docs/ASM-PRIMER.md` for a complete, hand-held bootloader walkthrough and for
interrupt handling in a FakeOS kernel.

## 8. Errors

### 8.1 Contract

* Every error is a `VasError` in Python and a catchable
  `CustomError(E, code, message)` in Larkin.
* `code` is one of `VASM1xx` (assembly) or `VASM2xx` (runtime).
* `str(err)` is always `"line N: "` followed by the detail text, where `N` is
  the offending instruction's 1-based source line. For API primitive errors
  with no instruction, `N` is the line of the current/last instruction (or `1`
  before any instruction).
* In Python, `VasError` exposes `.code`, `.line` (int) and `.message` (the
  detail text **without** the `"line N: "` prefix); `str(err)` adds the prefix.
  In Larkin the bound error `err` exposes `err.code` (the `VASMxxx` string) and
  `err.message` (the full `"line N: ..."` text, because the Larkin error value
  carries `str(err)`).

### 8.2 Assembly errors (`VASM1xx`)

Raised by `assemble` / `vas::assemble` (and therefore `exec`/`vas::exec`).

| Code | Meaning |
|---|---|
| `VASM101` | Syntax error (malformed line, bad token, missing comma/bracket, bad label syntax) |
| `VASM102` | Unknown mnemonic |
| `VASM103` | Invalid operand: wrong count, invalid register, invalid/out-of-range immediate, invalid vector, or wrong operand form |
| `VASM104` | Undefined label |
| `VASM105` | Duplicate label |

### 8.3 Runtime errors (`VASM2xx`)

Raised by `run`/`resume`/`step`/`exec` (Larkin `vas::run` / `vas::exec` /
`vas::step` / `vas::resume`), or by API primitives.

| Code | Meaning |
|---|---|
| `VASM201` | Stack overflow/underflow or invalid SP (`PUSH`/`POP`/`CALL`/`RET`/`IRET`, `SET_SP`) |
| `VASM202` | Division or modulo by zero |
| `VASM203` | Invalid memory access (`LOAD`/`STORE` out of range, and the memory API) |
| `VASM204` | Step limit exceeded (default 1,000,000; `steps` includes `HALT` itself) |
| `VASM205` | Invalid instruction pointer: jump target past the end, `SET_PC` out of range, invalid return/handler address, or execution fell off the end |
| `VASM206` | Invalid register index (register API and instruction operands) |
| `VASM207` | Invalid or unregistered interrupt vector (`INT`, `inject_interrupt`, delivery, handler registration) |
| `VASM208` | Reserved |
| `VASM209` | No program loaded / invalid VM state |
| `VASM210` | Privilege violation: an unprivileged instruction requires privileged mode and no privilege-trap handler is registered |
| `VASM211` | Unknown Larkin symbol / `CALL_LK` callback failure |
| `VASM212` | Pending interrupt queue overflow (capacity 256) |

### 8.4 Catching errors in Larkin

```larkin
import vas

fn main() -> Void {
    try {
        let program = vas::assemble("MOVI r0, 1\nFROB\nHALT\n")
        println(vas::disassemble(program))
    } except CustomError(E, "VASM102") as err {
        println(str(err.code) + ": " + err.message)
    }
}
```

prints something like `VASM102: line 2: ...` (the message always starts with
`line 2: `).

Privilege violation and trap handler:

```larkin
import vas

fn main() -> Void {
    try {
        // PRIV_OFF, then a privileged instruction with no trap handler
        let result = vas::exec("PRIV_OFF\nHALT\n")
        println("unexpected halted=" + str(result.halted))
    } except CustomError(E, "VASM210") as err {
        println("trap: " + err.message)
    }
}
```

### 8.5 Catching errors in Python

```python
from larkin.vas import VasError, assemble

try:
    assemble("MOVI r0, 1\nFROB\nHALT\n")
except VasError as err:
    print(err.code, err.line, str(err))   # VASM102 2 line 2: ...
    # err.message is the detail without the "line 2: " prefix
```

## 9. Thread safety

**None of the API is thread-safe. Concurrent calls on the same VM instance are
a data race with undefined results. Avoid it by using one VM instance per
thread, or by serialising calls yourself.**

> 所有 API 都不是线程安全的；同一 VM 实例并发调用构成数据竞争，结果未定义；
> 规避：每线程独立 VM 实例，或调用方自行串行化。

In Larkin, each thread has its own current VirtualASM instance, so `vas::`
calls from different Larkin threads do not share that default instance. An
explicitly shared Python `VM` object, a `Program` handle passed across threads,
or a shared callback/exported state is the caller's responsibility: use one VM
instance per thread or serialise access.

## 10. Limits and notes

* Default memory: 65536 words; default registers: 16 (`r0..r15`); default step
  limit: 1,000,000 instructions; interrupt queue capacity: 256; interrupt vector
  range: 0..255.
* Word size: signed 64-bit, two's-complement wrapping; addresses are word
  indices.
* VirtualASM is an emulator, **not** a security boundary. It provides no sandbox
  isolation guarantee; do not use it to run untrusted code.
* `Program` describes assembled code; it does not carry memory or register
  state. Loading a program resets state (section 3.3).
* `disassemble` output is stable, canonical and re-assemblable; the assembler
  accepts `HLT` as an alias of `HALT` and always reports `HALT` when
  disassembling.

## 11. Packed documentation and license

* `README.md` — this reference (packed into the `.lm`).
* `docs/ASM-PRIMER.md` — **《VirtualASM 汇编速成》**, a Chinese crash course for
  FakeOS authors: registers/memory/SP, first program, arithmetic, `CMP` and
  jumps, loops, the stack, `CALL`/`RET`, `LOAD`/`STORE`, privilege, interrupts
  (`INT`/`IRET`/`EI`/`DI`), `CALL_LK` and `kernel_main`, error handling,
  debugging with `step`/`reg_read`/`mem_read`, and a complete mini-bootloader
  walkthrough (packed into the `.lm` and extracted to
  `.larkin-venv/packages/vas/docs/ASM-PRIMER.md`).
* `LICENSE` — MIT.

## 12. Package layout and building

```text
libraries/VirtualASM/
  project.yml            lmm package manifest (name vas, version 1.0.1)
  src/mod.lk             the public `vas` module (wraps the _vas_* builtins)
  README.md              this document
  docs/ASM-PRIMER.md     Chinese ASM crash course
  LICENSE                MIT license
```

Pack and publish the package with lmm:

```sh
larkin lmm pack libraries/VirtualASM
larkin lmm publish libraries/VirtualASM --registry /path/to/local/registry
```

The `.lm` payload contains `src/mod.lk`, `README.md`, `docs/ASM-PRIMER.md`,
`LICENSE` and the generated `larkin-package.json` manifest. The package is an
official **extension library** for Larkin's lmm ecosystem, not part of the
compiler standard library.

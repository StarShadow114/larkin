# VirtualASM API reference

VirtualASM exposes two APIs over the same engine: the Python API in
`larkin.vas` (the runtime engine shipped with the compiler) and the Larkin
`vas::` API from the `vas` package (`larkin lmm add vas@1.0.0`, then
`import vas`). Both raise the same error codes (`VASM1xx`/`VASM2xx`); see
[errors.md](errors.md).

## 1. Conventions

* All error messages start with `line N: ` and identify the offending
  instruction line. For API primitives with no instruction, `N` is the line of
  the current/last instruction, or `1` before any instruction has executed.
* Python errors are `larkin.vas.VasError` with `.code`, `.line` and `.message`;
  `str(err)` starts with `"line {line}: "`. Larkin errors are catchable
  `CustomError(E, "VASMxxx", "line N: ...")` values.
* **Thread safety:** all VirtualASM APIs are not thread-safe; see section 8.

## 2. Python API: assembler and disassembler

Module-level functions in `larkin.vas`:

| Function | Signature | Behaviour |
|---|---|---|
| `assemble` | `assemble(text: str) -> Program` | Two-pass assembler (labels collected first). `Program.size` is the number of instructions and `Program.ops` is the readable mnemonic list (for example `["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]`). Raises `VasError` with `VASM101`–`VASM105` on assembly errors. |
| `disassemble` | `disassemble(program: Program) -> str` | Canonical, assemble-able text: synthetic labels (for example `L0:`) for jump/call targets, `HLT` normalised to `HALT`, no comments and no trailing newline. Round trip: `disassemble(assemble(disassemble(p))) == disassemble(p)`. |
| `execute` | `execute(text: str, **vm_kwargs) -> StepResult` | Convenience: assemble `text`, construct `VM(**vm_kwargs)`, run it and return the `StepResult`. |

`Program` is built by `assemble`; treat its operand encoding as opaque and read
`size`/`ops` only.

## 3. Python API: `VM` and execution

```python
VM(*, memory_size=65536, register_count=16, step_limit=1_000_000,
   start_privileged=True, vector_table_base=0x100,
   interrupts_enabled=False, privilege_vector=13, symbols=None)
```

Invalid configuration raises `ValueError` (for example `memory_size` smaller
than `256 + vector_table_base`). Defaults are the full non-toy sizes:
65536 words, 16 registers, 1,000,000 steps, privileged start, vector table at
`0x100`, interrupts disabled, privilege trap vector `13`.

| Member | Behaviour |
|---|---|
| `load(program)` | Reset execution state: `pc = 0`, `steps = 0`, `halted = False`, registers and memory to `0`, `sp = memory_size`, `privileged = start_privileged`, `interrupts_enabled` = initial, `cmp_flag = 0`, pending interrupts cleared, program installed. **Exported symbols are kept.** |
| `step() -> StepResult` | Execute one instruction, or deliver one pending interrupt at the start of the step. If delivery occurs, returns immediately without executing an instruction. A halted VM returns the halted result unchanged. |
| `resume() -> StepResult` | Continue until `HALT`, delivering pending interrupts at boundaries; raises `VasError` on a fault. |
| `run(program=None) -> StepResult` | `load(program)` when `program` is given, then `resume()`. Since `load` resets memory and the pending queue, `run` clears any interrupt handler or queued interrupt set earlier; use `load` → `set_interrupt_handler`/`inject_interrupt` → `resume` for pre-run interrupt setup. |
| `export(name: str, fn)` | Register a Python callable under `name` for `CALL_LK`/`call_larkin`. The callable is invoked with no arguments; an `int` return value goes to `r0`, any other value is ignored (`None` is accepted). Exported symbols survive `load`. |
| `call_larkin(name: str)` | Invoke a registered symbol directly and return its (Python-side) result unchanged; a missing symbol or callback failure raises `VASM211`. |

`StepResult` fields: `halted: bool`, `pc: int`, `steps: int`,
`privileged: bool`, `interrupts_enabled: bool`.

Readable state on a `VM`: `pc`, `sp`, `privileged`, `interrupts_enabled`,
`halted`, `steps`, `registers` (list), `memory` (list).

## 4. Python API: primitives

| Primitive | Behaviour and errors |
|---|---|
| `set_sp(addr)` | Set the stack pointer. The valid range is `0..memory_size`; an invalid value raises **VASM201**. |
| `get_sp()` | Return the current stack pointer. |
| `set_pc(addr)` | Set the program counter. Must be `0..size-1`; otherwise **VASM205**. |
| `get_pc()` | Return the current program counter. |
| `set_privileged(flag)` | Set privileged mode from a boolean. |
| `is_privileged()` | Return whether the VM is privileged. |
| `halt()` | Halt the VM (`halted = True`). Calling `vas::halt()` from a Larkin callback halts the active VirtualASM VM. |
| `mem_read(addr)` | Read a memory cell (signed 64-bit); an out-of-range address is **VASM203**. |
| `mem_write(addr, value)` | Write a memory cell, wrapping `value` to signed 64 bits; an out-of-range address is **VASM203**. |
| `reg_read(index)` | Read a register; an invalid index is **VASM206**. |
| `reg_write(index, value)` | Write a register, wrapping `value` to signed 64 bits; an invalid index is **VASM206**. |
| `inject_interrupt(vector)` | Append an external interrupt to the pending FIFO queue. The vector must be `0..255` (otherwise **VASM207**); a full queue is **VASM212**. |
| `set_interrupt_handler(vector, address)` | Write `mem[vector_table_base + vector] = address`; `address = 0` unregisters the handler. The vector must be `0..255` (otherwise **VASM207**). |

The primitive errors use the current or last instruction's line (line `1`
before any instruction). Primitive calls do not require a program to be loaded
except where the operation needs VM state.

## 5. Python API: callbacks and interrupts

`export(name, fn)` registers a Python callable; `CALL_LK name` in assembly (or
`call_larkin(name)` from Python) invokes it synchronously. An `int` result is
written to `r0`; non-`int` results are ignored. A missing symbol is
**VASM211**, as is a callback that fails. The same rule applies to Larkin
functions registered with `vas::export`.

`inject_interrupt` queues external interrupts; they are delivered only when
interrupts are enabled (`IF = True`, set by `EI` or by
`interrupts_enabled=True`). See [interrupts.md](interrupts.md) for the frame
layout, the privilege trap and the exact delivery rules. Both
`inject_interrupt` and `set_interrupt_handler` must be called **after** `load`
(which clears memory and the queue); in Larkin, `vas::run(program)` is `load` +
`resume`, so call `vas::load(p)`, then set up handlers/interrupts, then
`vas::resume()`. Python `VM.run`, `step` and `resume` set the active VirtualASM
VM so that Larkin callbacks can call `vas::halt()` and stop the machine.

## 6. Larkin `vas::` API

```larkin
import vas
```

Classes exported by `vas`:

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

Functions exported by `vas` (call them as `vas::name(...)`):

| Function | Signature | Behaviour |
|---|---|---|
| `assemble` | `fn assemble(text: Str) -> Program` | Assemble text; errors raise catchable `CustomError(E, "VASM101"–"VASM105", "line N: ...")`. |
| `disassemble` | `fn disassemble(program: Program) -> Str` | Canonical assembly text (see section 2). |
| `load` | `fn load(program: Program) -> Void` | Reset and install a program in the current thread's VM. |
| `run` | `fn run(program: Program) -> StepResult` | Load and run until `HALT`; faults raise catchable errors. |
| `exec` | `fn exec(source: Str) -> StepResult` | Assemble `source` and run it in one call. |
| `runvasfile` | `fn runvasfile(path: Str) -> StepResult` | Read the `.vas` source at `path` (`io::read_file`), then `exec` it; a concatenation of "run vas file". |
| `step` | `fn step() -> StepResult` | Execute one instruction or deliver a pending interrupt. |
| `resume` | `fn resume() -> StepResult` | Continue until `HALT`. |
| `inject_interrupt` | `fn inject_interrupt(vector: Int) -> Void` | Queue an external interrupt (`0..255`; else **VASM207**; full queue **VASM212**). |
| `set_interrupt_handler` | `fn set_interrupt_handler(vector: Int, address: Int) -> Void` | Register (or unregister with `0`) a handler in the vector table. |
| `export` | `fn export(name: Str, function: Any) -> Void` | Register a Larkin function under `name` for `CALL_LK`/`call_larkin`. |
| `call_larkin` | `fn call_larkin(name: Str) -> Int` | Invoke a registered Larkin function directly; returns its `Int` result (`0` when the callback returns a non-`Int`); a missing symbol or callback failure is **VASM211**. |
| `set_sp` | `fn set_sp(addr: Int) -> Void` | Set `sp`; invalid value is **VASM201**. |
| `get_sp` | `fn get_sp() -> Int` | Read `sp`. |
| `set_pc` | `fn set_pc(addr: Int) -> Void` | Set `pc` (`0..size-1`; else **VASM205**). |
| `get_pc` | `fn get_pc() -> Int` | Read the current `pc`. |
| `set_privileged` | `fn set_privileged(flag: Bool) -> Void` | Set privileged mode. |
| `is_privileged` | `fn is_privileged() -> Bool` | Read privileged mode. |
| `halt` | `fn halt() -> Void` | Halt the active VirtualASM VM. |
| `mem_read` | `fn mem_read(addr: Int) -> Int` | Read a memory word; out of range is **VASM203**. |
| `mem_write` | `fn mem_write(addr: Int, value: Int) -> Void` | Write a memory word (wrapped to 64 bits); out of range is **VASM203**. |
| `reg_read` | `fn reg_read(index: Int) -> Int` | Read a register; invalid index is **VASM206**. |
| `reg_write` | `fn reg_write(index: Int, value: Int) -> Void` | Write a register (wrapped to 64 bits); invalid index is **VASM206**. |
| `configure` | `fn configure(memory_size: Int, register_count: Int, step_limit: Int) -> Void` | Replace and reset the current thread's VM with the given configuration; an invalid configuration raises catchable **VASM209**. |
| `memory_size` | `fn memory_size() -> Int` | Current memory size in words. |
| `register_count` | `fn register_count() -> Int` | Current register count. |
| `step_limit` | `fn step_limit() -> Int` | Current step limit. |

`VC784-ADAPT-001` clause 1 locks the `StepResult` fields and the signatures
of the primitives used by the VC784 bridge (see [adaptation.md](adaptation.md)
§2): they stay semantically stable so `vc784::observe_vas` can consume a
`StepResult` without ambiguity. The VC784 side owns the state mapping; this
page only lists the VAS API.

`vas::run`, `vas::step`, `vas::resume`, `vas::exec` and `vas::runvasfile`
raise catchable Larkin errors through `LarkinThrown`, so a FakeOS kernel can
wrap them (assembly errors from `runvasfile` report the source lines of that file,
and a missing/unreadable path raises the catchable runtime error `R0012`
"File operation failed" from `std::io` before assembly):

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

## 7. Configuration and per-thread VMs

* Each Larkin thread has its own current VirtualASM VM, created with the
  default configuration. `vas::configure(memory_size, register_count,
  step_limit)` replaces/resets the current thread's VM.
* Python API users construct explicit `VM` instances; Python `VM.run`, `step`
  and `resume` set the active VirtualASM VM so that Larkin callbacks executed
  through `CALL_LK` can call `vas::halt()` and other `vas::` primitives.
* A Larkin callback registered with `vas::export` invokes the registering
  Larkin VM's function by its `FnVal` name. `CALL_LK` executes callbacks
  synchronously. A Python callback registered with `VM.export` is a Python
  callable (`VM.export`).
* `configure` uses the same validation as the Python `VM` constructor:
  `memory_size` must be at least `256 + vector_table_base`, and
  `register_count`/`step_limit` must be positive; an invalid configuration
  raises catchable **VASM209**.
* **Threads:** every Larkin thread has its own current VirtualASM instance, so
  `vas::` calls from different Larkin threads do not share that default
  instance. An explicitly shared Python `VM` object, a `Program` handle passed
  across threads, or shared callback/exported state is the caller's
  responsibility (see section 8).

## 8. Thread safety

All VirtualASM APIs are **not thread-safe**. Concurrent calls on one VM
instance are a data race with undefined results. Avoid this by using one VM
instance per thread, or by serializing calls on the caller side. This is the
same rule and wording as `std::thread`; see [stdlib.md](../stdlib.md). In
Larkin, each thread already has its own current instance, so the rule matters
for an explicitly shared Python `VM`, a shared `Program` handle or shared
callback state.

## 9. See also

* [instructions.md](instructions.md) — instruction table and machine model.
* [interrupts.md](interrupts.md) — vectors, `INT`/`IRET`, `EI`/`DI`.
* [errors.md](errors.md) — every `VASM` code.
* [fakeos.md](fakeos.md) — a complete `vas::export` + `CALL_LK` example.
* [index.md](index.md) — installation and architecture.
* [adaptation.md](adaptation.md) — VC784 bridge contract and release policy.

# Interrupts, exceptions and privilege

VirtualASM has a 256-entry vector table, a software interrupt instruction
(`INT`), a return instruction (`IRET`), an interrupt-enable flag (`IF`) and a
privilege trap. This page defines the exact behaviour; the instruction forms
are in [instructions.md](instructions.md) and the API calls in [api.md](api.md).

## 1. Vector table

* The vector table occupies `vector_table_base .. vector_table_base + 255`
  (default base `0x100`, so words `0x100`–`0x1FF`). It has 256 entries, one per
  vector `0..255`.
* `mem[vector_table_base + v]` is the handler's **instruction address**.
  `0` means "unregistered".
* `set_interrupt_handler(vector, address)` writes the table entry; passing
  `address = 0` unregisters the handler. Assembly may also write entries
  directly with `STORE`.
* The vector table lives in ordinary memory. `load` resets memory to `0`, so
  handlers must be registered after `load` (or stored by the program itself
  before any interrupt). Invalid or unregistered vectors are **VASM207**.
* `vas::run(program)` is `load` + `resume`, so it resets memory (including the
  vector table) and clears pending interrupts. When a program needs a handler or
  a pending interrupt installed before it runs, use `vas::load(p)` →
  `vas::set_interrupt_handler(...)` / `vas::inject_interrupt(...)` →
  `vas::resume()` from Larkin (or the same calls on a Python `VM`).

## 2. Interrupt frame layout

When an interrupt, a software `INT` or a privilege trap is delivered, the
machine:

1. pushes the **return PC**, then pushes the **flags** word;
2. sets `pc = handler`, `privileged = True`, `IF = False`.

The flags word has two bits:

| Bit | Meaning |
|---|---|
| 0 | previous `privileged` value |
| 1 | previous `IF` (interrupts enabled) value |

`IRET` reverses the sequence: it pops the flags word, then the return PC,
restoring `privileged = flags & 1` and `IF = (flags >> 1) & 1`, and jumps to the
popped PC. `IRET` is privileged; a stack underflow during `IRET` is
**VASM201**.

The frame uses the same stack as `PUSH`/`CALL`, so `sp` moves down by two words
on entry and back up by two on `IRET`. The pushed return PC is the **next**
instruction (the PC was advanced before the interrupt was delivered), so `IRET`
resumes at the instruction that would have run next.

## 3. Software interrupts: `INT vector`

* `INT vector` takes an immediate vector `0..255` and is allowed in **any**
  mode (privileged or unprivileged). It does **not** depend on `IF`.
* A handler must be registered for the vector; otherwise the VM raises
  **VASM207**.
* The interrupt takes effect immediately: the return PC is the next
  instruction, the frame is pushed as in section 2, and execution continues at
  the handler with `privileged = True`, `IF = False`.
* The frame is identical to an external interrupt, so the handler can use
  `IRET` to return regardless of how the interrupt was raised.

## 4. External interrupts: `inject_interrupt`, `EI`/`DI` and `IF`

External interrupts enter through a pending **FIFO queue**:

* `inject_interrupt(vector)` validates the vector (`0..255`, otherwise
  **VASM207** at the call) and appends it to the queue. The queue holds at most
  256 entries; a full queue raises **VASM212**.
* `IF` is the interrupts-enabled flag, initially `false` (the Python `VM`
  constructor's `interrupts_enabled` default). The privileged instructions `EI`
  and `DI` set `IF` to `true` and `false`.
* **Delivery:** before executing an instruction, if the queue is non-empty and
  `IF = True`, the VM pops one vector and delivers it: push the current PC, then
  the flags; `pc = handler`; `privileged = True`; `IF = False`. The delivered
  interrupt does **not** increment `steps`.
* Delivery is checked at the start of `step()` and on instruction boundaries in
  `resume()`. If `step()` delivers an interrupt, it returns immediately without
  executing an instruction. A following `step()` executes the handler's first
  instruction.
* If the vector popped from the queue has no registered handler, delivery
  raises **VASM207**.
* Pending interrupts queued while `IF = False` wait until `EI` (or until
  `IRET` restores `IF = True`) and are then delivered at the next instruction
  boundary, one per boundary, FIFO order.
* `load` clears the pending queue and resets `IF` to the initial value. Because
  `vas::run(program)` loads first, it also clears any interrupt queued or
  handler registered earlier; do pre-run setup with `load` → `set_interrupt_handler`
  / `inject_interrupt` → `resume` (see the worked example below).

## 5. Privilege and the privilege trap

The VM starts privileged (`start_privileged = True`) unless configured
otherwise. The privileged instructions are `SET_SP`, `SET_PC`, `PRIV_ON`,
`PRIV_OFF`, `CALL_LK`, `IRET`, `EI`, `DI` and `HALT`; everything else,
including `GET_SP`, `GET_PC` and `INT`, is allowed in any mode.

When an unprivileged program executes a privileged instruction:

* If a handler is registered for the **privilege trap vector**
  (`privilege_vector`, default **13**), the VM delivers a trap exactly like an
  interrupt: push the next PC, then flags; `pc = handler`; `privileged = True`;
  `IF = False`. The saved return address is the **next** instruction, so `IRET`
  resumes after the faulting instruction instead of retrying it. This is not a
  fatal error.
* If no handler is registered for the trap vector, the VM raises **VASM210**
  with a message of the form
  `line N: privilege violation: <INSTR> requires privileged mode`.

`PRIV_OFF` drops to unprivileged mode; `PRIV_ON` restores it (both are
themselves privileged, so an unprivileged program cannot re-enable privilege
without a trap handler). `CALL_LK` is privileged: unprivileged code cannot call
a Larkin function directly.

## 6. Worked example: an external interrupt

The following boot program enables interrupts, waits in `HALT`, and returns
from a vector-1 handler. Python registers the handler after `load` (memory is
zeroed by `load`), injects an interrupt, and steps through delivery.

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
vm.set_interrupt_handler(1, 2)   # vector 1 -> address 2 (the `handler` label)
vm.step()                        # EI: IF becomes True (1 step)
vm.inject_interrupt(1)           # queue vector 1
vm.step()                        # delivers the interrupt; no instruction executed,
                                 # no step counted: pc=2, privileged=True, IF=False
vm.step()                        # MOVI r3, 1
vm.step()                        # ADD r0, r0, r3
vm.step()                        # IRET: restore flags, pc=1 (HALT)
result = vm.step()               # HALT
print(vm.reg_read(0), vm.halted) # 1 True
```

The handler's `IRET` returns to the `HALT` instruction (address 1), which then
stops the machine. If the handler were registered under vector 13 and executed
unprivileged, the same frame layout would be used for a privilege trap.

From Larkin, use `vas::load` → register/inject → `vas::resume`; `vas::run` would
load again and clear the handler and pending interrupt:

```larkin
import vas

fn main() -> Void {
    let p = vas::assemble("EI\nHALT\nMOVI r1, 9\nIRET\n")
    vas::load(p)                        // memory cleared; address 2 is MOVI r1, 9
    vas::set_interrupt_handler(4, 2)    // vector 4 -> address 2
    vas::inject_interrupt(4)            // queued; delivered after EI enables IF
    let r = vas::resume()
    println(str(vas::reg_read(1)))      // 9
    println(str(r.steps))               // 4
    println(str(r.halted))              // true
}
```

In this run the `EI` at address 0 executes first (1 step); the pending vector 4
is then delivered at the next boundary without counting a step; the handler
`MOVI r1, 9` and `IRET` execute (2 steps), returning to `HALT` at address 1
(1 step) — 4 steps in total.

## 7. See also

* [instructions.md](instructions.md) — instruction table, including `INT`,
  `IRET`, `EI`, `DI`, `PRIV_ON`, `PRIV_OFF`, `CALL_LK`.
* [api.md](api.md) — `inject_interrupt`, `set_interrupt_handler`, `configure`.
* [errors.md](errors.md) — `VASM207`, `VASM210`, `VASM212`.
* [fakeos.md](fakeos.md) — `CALL_LK` and the FakeOS boot demo.

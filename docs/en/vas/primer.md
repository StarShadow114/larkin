# VirtualASM assembly primer

This page is a short crash course for the VirtualASM assembly language. The
full, longer primer is `docs/ASM-PRIMER.md`, packed inside the `vas` package
archive (and kept in `libraries/VirtualASM/docs/ASM-PRIMER.md` in the
repository). After `larkin lmm add vas@1.0.1` it is available under
`.larkin-venv/packages/vas/docs/ASM-PRIMER.md`; read it after this page for
more worked examples and exercises.

## 1. The machine in one paragraph

VirtualASM is a word-addressed register machine. By default it has 16 signed
64-bit registers `r0`–`r15`, 65536 words of memory, a downward-growing stack
whose pointer lives in `sp`, a comparison flag set by `CMP`, a privilege bit
and an interrupt-enable flag `IF`. Instructions are one per line; `;` starts a
comment. There is no `PRINT` instruction: output happens by calling back into
Larkin with `CALL_LK` (see [fakeos.md](fakeos.md)), or by reading registers and
memory from the host API after execution.

## 2. Registers and immediates

```text
MOVI r0, 6          ; r0 = 6
MOVI r1, 7          ; r1 = 7
MUL r2, r0, r1      ; r2 = 42 (wrapping 64-bit)
NEG r3, r2          ; r3 = -42
NOT r4, r3          ; r4 = ~(-42)
HALT
```

Immediates are decimal or `0x` hexadecimal with an optional sign (`-5`, `42`,
`0x1F`), parsed as signed 64-bit values. Mnemonics and register names are
case-insensitive; labels are case-sensitive. Run the program from Python and
inspect `r2`:

```python
from larkin.vas import VM, assemble
vm = VM()
vm.run(assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nNEG r3, r2\nHALT\n"))
print(vm.reg_read(2), vm.reg_read(3))   # 42 -42
```

From Larkin, use `vas::exec(source)` or `vas::run(vas::assemble(source))` and
read `vas::reg_read(2)`. When the assembly lives in a `.vas` file, use
`vas::runvasfile(path)` instead; see [api.md](api.md).

## 3. Labels, comparisons and loops

`CMP rA, rB` sets the comparison flag to `-1` when `rA < rB`, `0` when equal
and `1` when `rA > rB`. `JMP` jumps unconditionally; `JZ`/`JEQ` jump when the
flag is `0`, `JNZ` when it is not `0`, `JGT` when it is `> 0` and `JLT` when it
is `< 0`.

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

The PC is advanced before each instruction executes, so a jump target is the
instruction's index (`0..size-1`); a target outside the program is **VASM205**.
Forgetting `HALT` runs off the end of the program and is also **VASM205**. An
infinite loop eventually hits the step limit (default 1,000,000) and raises
**VASM204**.

## 4. Memory, stack and calls

`LOAD rD, [rA]` reads `mem[rA]`; `STORE [rA], rS` writes it. Memory is
word-addressed: one address is one 64-bit word, and `0..65535` are valid by
default. An out-of-range access is **VASM203**.

```text
MOVI r0, 42
MOVI r1, 7
STORE [r1], r0      ; mem[7] = 42
LOAD r2, [r1]       ; r2 = 42
PUSH r2             ; sp -= 1; mem[sp] = 42
POP r3              ; r3 = mem[sp]; sp += 1
HALT
```

`PUSH`/`POP` use the same stack as `CALL`/`RET` and interrupt frames. `CALL
label` pushes the next PC and jumps; `RET` pops the PC and jumps back. Stack
overflow/underflow (or an invalid `sp`) is **VASM201**.

```text
MOVI r0, 5
CALL double
HALT
double:
ADD r0, r0, r0
RET
```

After this program `r0` is 10. `sp` starts at `memory_size` (65536) and grows
downward; `0x100`–`0x1FF` holds the interrupt vector table by default, so a
kernel that uses interrupts should keep its stack and data clear of it.

## 5. Privilege, interrupts and calling Larkin

The machine starts privileged (`start_privileged` defaults to `true`).
`PRIV_OFF`/`PRIV_ON` change the privilege bit. The privileged instructions are
`SET_SP`, `SET_PC`, `PRIV_ON`, `PRIV_OFF`, `CALL_LK`, `IRET`, `EI`, `DI` and
`HALT`; executing one unprivileged traps through vector 13 (if registered) or
raises **VASM210**.

`CALL_LK name` calls a Larkin function registered with `vas::export(name, fn)`;
an `Int` return value lands in `r0`. `INT vector` raises a software interrupt
(handler registered in the vector table); `IRET` returns from it. `EI`/`DI`
enable/disable external interrupts queued with `inject_interrupt`. The frame
layout and delivery rules are in [interrupts.md](interrupts.md); a complete
kernel example is in [fakeos.md](fakeos.md). Because `vas::run(program)` is
`load` + `resume`, it clears the vector table and pending queue: install
handlers or inject interrupts with `vas::load(p)` → `set_interrupt_handler` /
`inject_interrupt` → `vas::resume()`.

## 6. Assembling and disassembling

```larkin
import vas

fn main() -> Void {
    let source = "MOVI r0, 2\nMOVI r1, 3\nADD r2, r0, r1\nHALT\n"
    let program = vas::assemble(source)
    println(str(program.size))        // 4
    println(vas::disassemble(program))
}
```

`vas::disassemble` prints canonical assembly: labels for jump/call targets
(synthetic `L0:`-style names when the source had none), `HLT` normalised to
`HALT`, no comments and no trailing newline. The round trip
`disassemble(assemble(disassemble(p))) == disassemble(p)` holds.

## 7. Where to go next

* [instructions.md](instructions.md) — every instruction, memory model,
  privilege rules, worked loop.
* [api.md](api.md) — all Python and Larkin primitives.
* [interrupts.md](interrupts.md) — vectors, `INT`/`IRET`, `EI`/`DI`, trap.
* [errors.md](errors.md) — `VASM101`–`VASM212`.
* [fakeos.md](fakeos.md) — the FakeOS bootloader and kernel.
* `docs/ASM-PRIMER.md` in the `vas` package — the full crash course with more
  examples and exercises.

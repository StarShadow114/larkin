# VirtualASM (vas) — internal implementation spec (0.2.4-PreRelease2)

This is the contract for the new VirtualASM subsystem. It supersedes the old
`libraries/VirtualASM` toy package (8 regs / 256 words). VirtualASM is part of
the Larkin compiler/runtime (`larkin/vas.py` + builtins) and
is published as the lmm third-party/official extension package **`vas`**
(`libraries/VirtualASM/src/mod.lk`, display name VirtualASM; import `vas`, API `vas::`).
Positioning: embedded virtual assembly used to build FakeOS (bootloader in
VirtualASM, kernel in Larkin, shared symbol table via `CALL_LK`).

## Python API (`larkin/vas.py`)

- `assemble(text: str) -> Program`
  - Two-pass assembler (labels first). On error raise `VasError(code, msg, line)`.
  - `Program.size: int` = number of instructions; `Program.ops: list[str]` =
    readable mnemonic list (e.g. `["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]`).
- `disassemble(program: Program) -> str`
  - Canonical, assemble-able text. Synthetic labels (e.g. `L0:`) for jump/call
    targets, `HLT` normalized to `HALT`, no comments, no trailing newline.
  - Round trip: `disassemble(assemble(disassemble(p))) == disassemble(p)`.
- `class VasError(Exception)`:
  - `.code: str` (`VASM1xx` assembly / `VASM2xx` runtime), `.line: int`,
    `.message: str`; `str(err)` MUST start with `"line {line}: "` (stable contract).
- `class StepResult`: fields `halted: bool`, `pc: int`, `steps: int`,
  `privileged: bool`, `interrupts_enabled: bool`.
- `class VM`:
  - `VM(*, memory_size=65536, register_count=16, step_limit=1_000_000,
    start_privileged=True, vector_table_base=0x100,
    interrupts_enabled=False, privilege_vector=13, symbols=None)`.
    Invalid configuration -> `ValueError`. `memory_size >= 256 +
    vector_table_base` etc. Defaults are the required non-toy sizes.
  - `load(program)` — reset execution state: pc=0, steps=0, halted=False,
    registers=0, memory=0, sp=memory_size, privileged=start_privileged,
    interrupts_enabled=initial, cmp_flag=0, pending interrupts cleared,
    program installed. Exported symbols are kept.
  - `step() -> StepResult` — one instruction (or pending interrupt delivery,
    see below). Halted VM returns the halted result unchanged.
  - `resume() -> StepResult` — continue until HALT, raising `VasError` on fault.
  - `run(program=None) -> StepResult` — `load(program)` if given, then `resume()`.
  - `execute` module-level convenience: `execute(text, **vm_kwargs) -> StepResult`.
  - `export(name: str, fn)` — register a Python callable (called with no args;
    an `int` return goes to r0; anything else ignored; `None` accepted).
  - `call_larkin(name: str)` — invoke registered symbol directly; returns its
    result; missing symbol -> VASM211.
  - Primitives: `set_sp(addr)`, `get_sp()`, `set_pc(addr)`, `get_pc()`,
    `set_privileged(flag)`, `is_privileged()`, `halt()`, `mem_read(addr)`,
    `mem_write(addr, value)`, `reg_read(index)`, `reg_write(index, value)`,
    `inject_interrupt(vector)`, `set_interrupt_handler(vector, address)`.
  - Readable state: `pc`, `sp`, `privileged`, `interrupts_enabled`, `halted`,
    `steps`, `registers` (list), `memory` (list).
  - All API methods are NOT thread-safe; same rules/wording as std::thread.

## Memory / registers / word size
- Word-addressed memory (not byte-addressed): `memory_size` cells (default
  65536), addresses `0..memory_size-1`. Each cell/register is a signed 64-bit
  two's-complement integer, wrapping on overflow (Larkin `Int` is signed 64-bit
  wrapping). `mem_write`/`reg_write` wrap values to signed 64 bits.
- Registers configurable, default 16: `r0..r15` (indices 0..register_count-1).
- SP is a memory address (`0..memory_size`, initial `memory_size`); stack grows
  downward and shares memory: PUSH: `sp -= 1; mem[sp] = v` (sp<0 -> VASM201);
  POP: `v = mem[sp]; sp += 1` (sp>=memory_size -> VASM201). CALL/RET and
  interrupt frames use the same stack.
- Vector table: `vector_table_base` .. `+255`, 256 words, entry `mem[base+v]`
  = handler instruction address; 0 = unregistered. `set_interrupt_handler`
  writes it (address 0 unregisters); assembly can also STORE entries.

## Assembly language
One instruction per line; `;`/`#` comments; labels `name:` (own line or before
instruction), `[A-Za-z_][A-Za-z0-9_]*`; mnemonics and register names
case-insensitive; labels case-sensitive. Immediates decimal or `0x` hex with
optional sign; parse as 64-bit signed (out of range -> VASM103). PC / label
addresses are instruction indices (`0..size-1`). PC is advanced to the next
instruction before executing the current one, so GET_PC returns the next pc and
CALL pushes the next pc. All source operands are read before destination write.

| Instruction | Semantics / side effects | Flags |
|---|---|---|
| `MOVI rD, imm` | `rD = imm` | — |
| `MOV rD, rS` | copy register | — |
| `ADD/SUB/MUL/DIV/MOD/AND/OR/XOR rD, rA, rB` | 64-bit wrapping; DIV truncates toward zero, MOD sign of dividend; div/mod 0 -> VASM202 | — |
| `NEG rD, rA` / `NOT rD, rA` | arithmetic negate / bitwise NOT (`~`) | — |
| `CMP rA, rB` | compare signed; cmp_flag = -1/0/1 (a<b, =, >) | sets cmp_flag |
| `JMP label` | pc = label | — |
| `JZ label` / `JEQ label` | jump if cmp_flag == 0 | — |
| `JNZ label` | jump if cmp_flag != 0 | — |
| `JGT label` | jump if cmp_flag > 0 | — |
| `JLT label` | jump if cmp_flag < 0 | — |
| `LOAD rD, [rA]` | `rD = mem[rA]`; out of range -> VASM203 | — |
| `STORE [rA], rS` | `mem[rA] = rS`; out of range -> VASM203 | — |
| `PUSH rS` / `POP rD` | memory stack; stack overflow/underflow -> VASM201 | — |
| `CALL label` | push next pc; pc = label; overflow -> VASM201 | — |
| `RET` | pop pc (underflow -> VASM201); pc = popped | — |
| `SET_SP imm` | **privileged**: sp = imm; invalid -> VASM201 | — |
| `GET_SP rD` | `rD = sp` (unprivileged read) | — |
| `SET_PC imm` | **privileged**: pc = imm; must be 0..size-1 else VASM205 | — |
| `GET_PC rD` | `rD = current pc` (next instruction) | — |
| `PRIV_ON` | **privileged**: privileged = True | — |
| `PRIV_OFF` | **privileged**: privileged = False | — |
| `CALL_LK name` | **privileged**: invoke exported Larkin function `name` (no args; Int return -> r0, else r0 unchanged); missing/failed -> VASM211 | — |
| `INT vector` | software interrupt: allowed in any mode; 0..255; registered handler required (else VASM207); push next pc then flags; pc=handler; privileged=True; IF=False | — |
| `IRET` | **privileged**: pop flags then pc; restore privileged = flags&1, IF = (flags>>1)&1; stack underflow -> VASM201 | — |
| `EI` / `DI` | **privileged**: IF = True / False (pending interrupts delivered after EI at next boundary) | — |
| `HALT` (alias `HLT`) | **privileged**: halted = True; pc stays at next instruction; counts as one step | — |
| `NOP` | nothing | — |

Privilege trap: if an unprivileged instruction is privileged and the privilege
trap vector (`privilege_vector`, default 13) has a registered handler in the
vector table, deliver a trap like an interrupt: push next pc then flags (same
encoding), pc = handler, privileged=True, IF=False (return address = next
instruction, so IRET does not retry the faulting instruction). If no handler is
registered, raise `VASM210` (`line N: privilege violation: <INSTR> requires
privileged mode`). Handler if registered: no fatal error.

Interrupt delivery:
- External: `inject_interrupt(vector)` appends to a FIFO queue (cap 256, full ->
  VASM212). Before executing an instruction, if queue non-empty and IF=True:
  pop one, push current pc then flags, pc=handler, privileged=True, IF=False
  (steps not incremented). This happens in resume() and at the start of step();
  if delivery occurs, step() returns immediately without executing an
  instruction. If vector not registered -> VASM207.
- Frame encoding: push return_pc, then push flags; flags bit0 = previous
  privileged, bit1 = previous IF. IRET pops flags then pc.
- `INT vector`: immediate software interrupt (bypasses IF), return_pc = next pc,
  same frame/entry and unregistered -> VASM207.
- `inject_interrupt` validates vector 0..255 (else VASM207 at call).

## Errors (all messages MUST start `line N: `; N = offending instruction line)
Assembly (VASM1xx): VASM101 syntax error; VASM102 unknown mnemonic; VASM103
invalid operand (count/register/immediate/vector/expected form); VASM104
undefined label; VASM105 duplicate label.
Runtime (VASM2xx): VASM201 stack overflow/underflow/invalid SP; VASM202
division/modulo by zero; VASM203 invalid memory access; VASM204 step limit
exceeded (default 1,000,000; `steps` includes HALT itself); VASM205 invalid
instruction pointer/jump target/past end; VASM206 invalid register index (API);
VASM207 invalid/unregistered interrupt vector (INT/inject/queue?); VASM208
reserved; VASM209 no program loaded / invalid VM state; VASM210 privilege
violation; VASM211 unknown Larkin symbol / CALL_LK callback failure; VASM212
pending interrupt queue overflow.
For API primitive errors with no instruction, use the line of the current/last
instruction (or line 1 before any instruction). `VasError.code` carries the
code; `str(err)` is `line N: <detail>`.

## Larkin-facing API (lmm package `vas`: `libraries/VirtualASM/src/mod.lk` wrapping `_vas_*` builtins)
Classes: `Program { size: Int, ops: [Str] }`, `StepResult { halted: Bool, pc: Int,
steps: Int, privileged: Bool, interrupts_enabled: Bool }`.
Functions: `assemble(text: Str) -> Program`, `disassemble(program: Program) ->
Str`, `load(program: Program) -> Void`, `run(program: Program) -> StepResult`,
`exec(source: Str) -> StepResult`, `runvasfile(path: Str) -> StepResult`
(read a `.vas` file with `std::io::read_file` and `exec` it; the package module
imports `std::io` for this), `step() -> StepResult`, `resume() ->
StepResult`, `inject_interrupt(vector: Int) -> Void`,
`set_interrupt_handler(vector: Int, address: Int) -> Void`,
`export(name: Str, function: Any) -> Void`, `call_larkin(name: Str) -> Int`,
`set_sp(addr: Int) -> Void`, `get_sp() -> Int`, `set_pc(addr: Int) -> Void`,
`get_pc() -> Int`, `set_privileged(flag: Bool) -> Void`, `is_privileged() ->
Bool`, `halt() -> Void`, `mem_read(addr: Int) -> Int`,
`mem_write(addr: Int, value: Int) -> Void`, `reg_read(index: Int) -> Int`,
`reg_write(index: Int, value: Int) -> Void`,
`configure(memory_size: Int, register_count: Int, step_limit: Int) -> Void`,
`memory_size() -> Int`, `register_count() -> Int`, `step_limit() -> Int`.
`vas::run/step/resume/exec` raise catchable Larkin errors
`CustomError(E, "VASMxxx", "line N: ...")` (via `LarkinThrown`), so FakeOS can
`try { ... } except CustomError(E, "VASM210") as err { ... }`.
Each Larkin thread has its own current VAS VM (default config); `configure`
replaces/reset it. Python API users construct explicit `VM` instances. A
Larkin builtin callback (`vas::export`) invokes the registering Larkin VM's
function by its FnVal name; Python API `VM.export` registers Python callables.
`CALL_LK` executes the callback synchronously; if it calls `vas::halt()` it
halts the active VAS VM. Python `VM.run/step/resume` set the active VAS VM so
Larkin callbacks can use `vas::halt()`.

## Demo (repo root `demo/`)
- `boot.vas`: SET_SP, PRIV_ON, CALL_LK kernel_main, HALT.
- `kernel.lk`: `import vas`; exported `fn kernel_main() -> Void { println(...);
  vas::halt() }` plus empty `fn main() -> Void {}` so normal build works.
- `run.py`: stdlib-only Python, bootstraps repo root on sys.path, compiles
  `kernel.lk` via `larkin.project`/`larkin.build`, creates `larkin.vm.VM` with
  captured stdout, finds the `*::kernel_main` function, registers it with
  `larkin.vas.VM.export("kernel_main", callback)`, assembles/runs `boot.vas`,
  then prints the kernel's captured line. Exit 0. `python3 demo/run.py` from
  repo root must print the kernel line.

## lmm package `vas` (VirtualASM, `libraries/VirtualASM/`)
- The package `src/mod.lk` IS the public `vas` module (Program, StepResult, all primitives); it wraps `_vas_*` builtins and must not import itself.
- `README.md` (purpose, install, API, instructions, interrupts, errors,
  thread-safety, FakeOS example) and `docs/ASM-PRIMER.md` (WELL-WRITTEN Chinese
  ASM crash course adapted to VirtualASM) packed into the `.lm`.
- lmm package payload must allow `docs/*.md` (extend `larkin/lmm.py` validation,
  pack and install safely); update lmm tests.
- Repo docs: version docs move to `docs/{en,zh}/version/` (v0.2.0..v0.2.4);
  VASM docs live in `docs/{en,zh}/vas/`; `tools/check-docs.py` must support
  subdirectories and updated REQUIRED lists; all links updated.

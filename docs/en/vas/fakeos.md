# FakeOS: booting a Larkin kernel from VirtualASM

FakeOS is the reference use of VirtualASM: a **bootloader written in virtual
assembly** (`.vas`) starts the machine, switches to a privileged mode, and
calls a **kernel written in Larkin**. The two sides meet at a shared symbol
table built from `vas::export` and `CALL_LK`.

## 1. The idea

* The bootloader is an ordinary VirtualASM program: `SET_SP` to select a stack,
  `PRIV_ON` to stay privileged, `CALL_LK kernel_main` to enter the kernel, and
  `HALT` as the final instruction.
* The kernel is a Larkin module: `import vas`, an exported entry function
  `kernel_main`, and an empty `main` so the module is also a valid Larkin
  program on its own.
* `vas::export("kernel_main", kernel_main)` publishes a Larkin function under a
  name; `CALL_LK kernel_main` invokes it synchronously with no arguments. The
  kernel can print through Larkin's `println`, read and write VirtualASM
  registers and memory, and stop the machine with `vas::halt()`.
* The driver (`demo/run.py`) compiles the kernel, captures the Larkin VM's
  output, registers `kernel_main` and runs the assembled bootloader.

## 2. The demo layout

```text
demo/
  boot.vas     VirtualASM bootloader
  kernel.lk    Larkin kernel (import vas; export fn kernel_main; vas::halt())
  run.py       stdlib-only Python driver
```

From the repository root:

```bash
python3 demo/run.py
```

The driver exits `0` and prints the line printed by the kernel.

## 3. `boot.vas`

```text
; demo/boot.vas — FakeOS bootloader
SET_SP 65536           ; stack at the top of the default 65536-word memory
PRIV_ON                ; make sure we run privileged
CALL_LK kernel_main    ; hand control to the Larkin kernel (synchronous)
HALT                   ; kernel returned: stop the machine
```

* `SET_SP 65536` puts the stack at the top of the default 65536-word memory
  (the stack grows downward). Any valid stack pointer works; a kernel that uses
  interrupts should keep its stack and data clear of the vector table at
  `0x100`–`0x1FF`.
* `PRIV_ON` ensures privileged mode (the VM starts privileged, so this is
  explicit documentation of intent and keeps the boot path correct even when
  the VM is configured with `start_privileged=False`).
* `CALL_LK kernel_main` looks up the exported symbol and calls it
  synchronously. The callback runs on the Python/Larkin side; `CALL_LK` is
  privileged.
* `HALT` ends the boot program if the kernel returns normally. When the kernel
  calls `vas::halt()` itself, the machine is already halted and the bootloader's
  `HALT` is never executed.

## 4. `kernel.lk`

```larkin
import vas

export fn kernel_main() -> Void {
    println("FakeOS kernel: hello from Larkin")
    vas::halt()
}

fn main() -> Void {
    // Normal `larkin run` / `larkin build` entry point. The FakeOS boot path
    // calls kernel_main through CALL_LK instead.
}
```

* `export` makes `kernel_main` visible to `vas::export` and to other modules.
* `vas::halt()` stops the active VirtualASM VM immediately; the bootloader's
  `HALT` is then never executed. If the kernel simply returns instead,
  `CALL_LK` returns to VirtualASM and the bootloader's `HALT` ends execution.
* `fn main() -> Void {}` keeps the module a normal Larkin program, so `larkin
  check` and `larkin build` work without special cases.

## 5. `run.py`

`demo/run.py` is stdlib-only Python and works offline. It performs these steps:

1. Put the repository root on `sys.path` (relative to `__file__`).
2. Pack the local `libraries/VirtualASM` package as `vas` 1.0.1 into a
   temporary local registry (`index.json` + `packages/vas/vas-1.0.1.lm`), so the
   demo needs no network.
3. Create a temporary project containing `kernel.lk` and a `project.yml` with
   `packages: vas: "1.0.1"`, `lmm.registry` pointing at that local registry and
   `lmm.venv: .larkin-venv`, then compile it through `larkin.project` /
   `larkin.build` — the normal Larkin pipeline, not a separate compiler.
4. Create a `larkin.vm.VM` for the compiled bundle with captured stdout, locate
   the compiled entry `*::kernel_main`, and create a `larkin.vas.VM`.
5. Register the kernel callback with `machine.export("kernel_main", ...)`,
   assemble `demo/boot.vas`, run it, and check that the bootloader halted.
6. Print the kernel's captured line and exit `0`.

The VirtualASM half of the driver is small:

```python
from pathlib import Path
from larkin.vas import VM, assemble

machine = VM()
machine.export("kernel_main", lambda: kernel.run_function(entry, []))
boot = assemble(Path("demo/boot.vas").read_text(encoding="utf-8"))
state = machine.run(boot)
print(state.halted)          # True
```

The callback is a Python callable accepting no arguments: it runs the compiled
Larkin `kernel_main` on the kernel VM (whose stdout is captured), and the
kernel's `vas::halt()` halts this VirtualASM instance. The same registration can
be done from Larkin code — a pure-Larkin FakeOS host needs no Python at all:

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

## 6. Running and extending the demo

* A pure-Larkin host can boot straight from a file with
  `vas::runvasfile("boot.vas")` instead of pasting the source into
  `vas::exec` (register `kernel_main` with `vas::export` first).
* `python3 demo/run.py` from the repository root (or from any directory) packs
  the `vas` package locally, compiles the kernel, boots it, prints the kernel
  line (for example `FakeOS kernel: hello from Larkin`) and exits `0`.
* To add a second kernel entry, export it in `kernel.lk` (`export fn ...`) and
  register it with `machine.export("name", ...)` (or `vas::export` in a
  pure-Larkin host); call it from `boot.vas` with `CALL_LK name`.
* For interrupt-driven kernels, register handlers with
  `set_interrupt_handler`/`STORE`, enable `EI`, and queue interrupts with
  `inject_interrupt`; see [interrupts.md](interrupts.md). Do this **after**
  `load` and before `resume`: `vas::run(program)` reloads the program and
  clears handlers and pending interrupts, so from Larkin use `vas::load(p)` →
  `vas::set_interrupt_handler(...)` / `vas::inject_interrupt(...)` →
  `vas::resume()`.
* For an assembly walkthrough, read [primer.md](primer.md) and the full
  `docs/ASM-PRIMER.md` packed in the `vas` package.

## 7. See also

* [index.md](index.md) — purpose, architecture, installation.
* [api.md](api.md) — `vas::export`, `call_larkin`, `VM.export`.
* [instructions.md](instructions.md) — `SET_SP`, `PRIV_ON`, `CALL_LK`, `HALT`.
* [interrupts.md](interrupts.md) — vector table and `IRET`.
* [errors.md](errors.md) — `VASM210` when `CALL_LK` runs unprivileged, `VASM211`
  for a missing symbol.

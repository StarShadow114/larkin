# VirtualASM (`vas`) — virtual assembly inside the Larkin VM

> **Purpose.** `vas::` provides the ability to execute virtual assembly inside
> the Larkin VM. It is intended for building simulated operating systems,
> teaching demonstrations, and scenarios that need low-level instruction
> control. It is **not** a general-purpose programming interface and offers
> **no sandbox-isolation guarantees**: VirtualASM code runs in-process on the
> same machine as the rest of your Larkin program.

VirtualASM is an *official extension library* distributed through `lmm`, not a
`std::` module. Install the package once, then `import vas` and call
`vas::assemble`, `vas::load`, `vas::run`, `vas::exec` and the other primitives.

## 1. What VirtualASM is

VirtualASM is a small register machine with an assembler, a disassembler, an
interrupt controller and a Larkin-facing API. It is designed for:

* **FakeOS and simulated operating systems** — write the bootloader and low-level
  transitions in `.vas` assembly, and the kernel in Larkin. The two sides share
  a symbol table: assembly calls Larkin functions with `CALL_LK`, and Larkin
  functions are registered with `vas::export`.
* **Teaching** — registers, memory, the stack, calling conventions, interrupts
  and privilege levels can be demonstrated in a controlled machine.
* **Low-level instruction control** — scenarios that need explicit register or
  memory manipulation and a deterministic instruction stream.

It is not a sandbox. VirtualASM has no security boundary, no isolation from the
Python runtime, and no resource guarantee beyond the configured step limit and
memory size. Do not run untrusted programs in it.

## 2. Architecture

VirtualASM has three layers:

1. **Runtime engine — `larkin.vas`.** The Python module shipped with the
   compiler implements the assembler, disassembler, virtual machine and
   `VasError`. The `_vas_*` builtins expose it to the Larkin VM; Python users
   can `from larkin.vas import VM, assemble, disassemble, execute`.
2. **Larkin package — `vas` (display name VirtualASM).** A thin Larkin facade
   over the engine plus its documentation: the public Larkin module
   (`import vas`, `vas::...`), its README and the ASM primer come from the
   `vas` package installed with `larkin lmm add vas@1.0.0`. Sources live in
   `libraries/VirtualASM` of the repository and are packed into the `.lm`
   archive, including `docs/ASM-PRIMER.md`.
3. **A FakeOS image.** A bootloader written in VirtualASM (`.vas`) and a kernel
   written in Larkin (`.lk`), plus a small Python driver that wires them
   together.

```text
  .vas bootloader ──assemble──▶ Program ──load──▶ VirtualASM VM (larkin.vas)
                                                    │  ▲
                       CALL_LK name ────────────────┘  │
                       (shared symbol table)          │
  Larkin kernel ──vas::export("name", fn)──▶ callback ┘
  Larkin side uses vas::halt() to stop the virtual machine
```

The shared symbol table is the bridge between the two instruction sets:
`vas::export(name, function)` registers a Larkin function (or, from Python, a
Python callable) under `name`; `CALL_LK name` invokes it synchronously with no
arguments. An `Int` return value is placed in `r0`; other return values are
ignored.

## 3. Installing and importing

Install the `vas` package into the project environment:

```bash
larkin lmm add vas@1.0.0
```

or declare it in `project.yml` so builds install it automatically:

```yaml
packages:
  vas: "1.0.0"
```

Then import it from Larkin:

```larkin
import vas

fn main() -> Void {
    let p = vas::assemble("MOVI r0, 6\nMOVI r1, 7\nMUL r2, r0, r1\nHALT\n")
    println(str(vas::exec("MOVI r0, 42\nHALT\n").steps))
}
```

The package name is `vas`; its display name is **VirtualASM**. It is not part
of the bundled standard library (`std::*`). The engine `larkin.vas` is runtime
support shipped with the compiler, while the public `vas` Larkin module, the
README and the ASM primer are delivered by the `vas` package. Like every `lmm`
package, `vas` is refused unless it is declared/installed; once installed, the
LSP and builds resolve `import vas` from `.larkin-venv`.

The package archive may contain `docs/*.md` next to the module sources; the
ASM primer is packed at `docs/ASM-PRIMER.md`. See [lmm.md](../lmm.md) for
package management, registries and `.lm` layout.

## 4. Documentation map

| Page | Contents |
|---|---|
| [instructions.md](instructions.md) | Assembly syntax, the full instruction table, memory/register/stack model, privilege rules, a worked loop example. |
| [api.md](api.md) | Python `larkin.vas` API and the Larkin `vas::` API: every primitive with parameters, returns and error cases. |
| [interrupts.md](interrupts.md) | Vector table, `INT`/`IRET` frame layout, `inject_interrupt`/`EI`/`DI`/IF, the privilege trap. |
| [errors.md](errors.md) | `VASM101`–`VASM105` and `VASM201`–`VASM212`: meaning, situations and handling. |
| [fakeos.md](fakeos.md) | The FakeOS demo: `boot.vas` + `kernel.lk` + `run.py`, `vas::export` and `CALL_LK`. |
| [primer.md](primer.md) | A short assembly crash course and a pointer to the full `ASM-PRIMER.md` packed in the `.lm`. |
| [adaptation.md](adaptation.md) | `适配 vc784 >= 1.0.2`: the VC784 bridge agreement, CI interop and acceptance checklist. |

## 5. A first VirtualASM program

The machine is word-addressed; there is no `PRINT` instruction. A program
computes into registers or memory, optionally calls back into Larkin with
`CALL_LK`, and stops with `HALT`:

```larkin
import vas

export fn report() -> Void {
    println("hello from Larkin, called by VirtualASM")
}

fn main() -> Void {
    vas::export("report", report)
    let source = "PRIV_ON\nCALL_LK report\nHALT\n"
    let result = vas::exec(source)
    println("halted=" + str(result.halted) + " steps=" + str(result.steps))
}
```

`exec` assembles and runs the source and returns a `StepResult`. To do the
same directly from a `.vas` file, call `vas::runvasfile(path)` — the name is a
concatenation of "run", "vas" and "file"; it is equivalent to
`vas::exec(io::read_file(path))` with `import std::io`. For a bootloader-style
example with a separate `.vas` file see [fakeos.md](fakeos.md).

## 6. Thread safety

All VirtualASM APIs are **not thread-safe**. Concurrent calls on one VM
instance are a data race with undefined results. Avoid this by using one VM
instance per thread, or by serializing calls on the caller side. This is the
same rule that applies to `std::thread` and the Larkin VM: see the thread
section of [stdlib.md](../stdlib.md).

## 7. See also

* [VC784 adaptation](adaptation.md) — `vc784 >= 1.0.2` bridge agreement and interop check.
* [The `vas` package and `lmm`](../lmm.md) — install, declare, publish.
* [What's new in v0.2.4](../version/v0.2.4.md) — the PreRelease 1 VirtualASM
  additions.
* [Language reference](../language-reference.md) — `import`, functions,
  `try`/`except` and `CustomError`.
* [Standard library](../stdlib.md) — `std::thread` and the thread-safety rule.
* [Error codes](../error-codes.md) — the compiler diagnostic catalog (`VASM*`
  codes are VirtualASM library codes, documented in [errors.md](errors.md)).

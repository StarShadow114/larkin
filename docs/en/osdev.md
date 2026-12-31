# osdev — Bare-metal OS Bootstrap

`std::osdev` wraps the startup prologue that every bare-metal architecture
needs, so an operating system written in Larkin needs no linker script, no
assembly stub and no C runtime. It is a normal standard-library module: the
Python 0.2.5 VM mirrors its hooks on stdout, while the C++ AOT line lowers
them to real per-architecture machine code.

## 1. Why osdev

The hard-coded startup work differs per target — i386 multiboot + COM1 versus
AArch64 QEMU `virt` + PL011 — but it is identical from the OS author's point of
view: set up a stack, mask interrupts, make the serial console ready, run the
kernel, then halt. `osdev` is that contract expressed once in
`stdlib/std/osdev.lk`; each AOT backend supplies the target-specific
instructions.

## 2. The 2-file, 8-line OS

`examples/osdev-tiny/` is the reference OS. It contains exactly two authored
files and an eight-line entry point:

```lk
import std::osdev

fn main() -> Void {
    osdev::boot()
    osdev::serial("larkin os / osdev")
    osdev::serial(osdev::arch())
    osdev::halt()
}
```

The second file, `osdev.config.lk`, declares the bare target, the QEMU command and
`stdlib = "osdev"`:

```lk
config {
    name = "osdev-tiny"
    entry = "src/main.lk"
    output = "build/osdev-tiny.elf"

    bare {
        target = "bare-amd64"
        qemu = "qemu-system-x86_64 -m 64 -kernel {elf} -nographic -serial mon:stdio"
        serial = "com1"
        stdlib = "osdev"
    }
}
```

## 3. What boot() wraps

| Hook | i386 multiboot (bare-amd64) | AArch64 virt (bare-arm64) |
|---|---|---|
| Stack | `mov esp, imm32` | `movz/movk` + `mov sp, x3` |
| Interrupts | `cli` | `msr DAIFSet, #0x3` |
| Console | `mov edx, COM1` (0x3F8) | `movz x2, PL011` (0x09000000) |
| Halt | `cli; hlt; jmp .` | `wfe; b .` |

`osdev::boot()` and `osdev::halt()` lower to `builtin::_osdev_boot` /
`builtin::_osdev_halt`; `osdev::arch()` becomes the compile-time target name
(`amd64`, `bare-amd64`, `bare-arm64`, …) via `builtin::_osdev_arch`. On the
host VM these three are no-ops, `host`, and a no-op respectively.

## 4. API

| Function | Meaning |
|---|---|
| `boot()` | Run the architecture bootstrap prologue |
| `arch() -> Str` | Compile-time architecture name |
| `serial(text: Str)` | Print one line to the boot console |
| `halt()` | Enter the architecture halt loop |

`serial` is the host-neutral `println` alias: on a bare target it goes to the
UART, on the host it goes to stdout, so the same source is a valid oracle for
both lines.

## 5. Building for six targets

```sh
./bin/larkin run examples/osdev-tiny/src/main.lk   # host VM oracle
cpp/build/larkin-cpp emit-kernel examples/osdev-tiny/src/main.lk --target amd64 -o os.elf
cpp/build/larkin-cpp emit-kernel examples/osdev-tiny/src/main.lk --target bare-amd64 -o os-bare.elf
cpp/build/larkin-cpp emit-elf examples/osdev-tiny/src/main.lk --target bare-arm64 -o os-arm.elf
cpp/build/larkin-cpp build examples/osdev-tiny --bare
cpp/build/larkin-cpp emit-asm examples/osdev-tiny/src/main.lk -o os.s
```

On GitHub Actions, `qemu-system-x86_64` boots the multiboot image and
`qemu-system-aarch64 -M virt` boots the AArch64 image; both serial streams are
compared with the frozen Python VM output, with only the architecture line
rewritten per target.

## 6. Budget gate

`ci/osdev-budget.py` enforces the promise mechanically: at most 3 authored
files and 20 source lines, `bare.stdlib = "osdev"` declared in the config, one
VM oracle, six targets checked, and real QEMU boots when an emulator exists.
It runs in `ci/run-tests.sh` and in the Actions `cpp` job, on both the x86-64
and native AArch64 runners.

## 7. Honest boundaries

`osdev` currently covers the bootstrap, console and exception-table layers. It
does not yet provide page tables, interrupt controllers or a framebuffer; `bare.framebuffer` is declared in the config schema but not wired
to a backend. AOT exceptions remain same-frame, and the C++ line still emits a
single linked image rather than a multi-module kernel. These are later phases,
not hidden failures of the budget.

## 8. Architecture subpackages

`stdlib/std/osdev/` holds one subpackage per ISA — `amd64.lk`, `amd32.lk`,
`arm64.lk`, `arm32.lk` — declaring what that architecture's OS must set up.
Each exports the same eight functions (`uart_init`, `uart_putc`, `pmm_alloc`,
`vmm_map`, `mmu_init`, `exceptions_init`, `panic`, `halt`) plus architecture
constants (`UART_BASE`, `PAGE_SIZE`, `FB_BASE`, `IDT_ENTRIES` /
`VECTOR_SLOTS`). The
parent `std::osdev` re-exports the same surface, so an OS author writes
`osdev::uart_putc(ch)` once and the selected `bare.target` decides which
instructions appear; `import std::osdev::arm64` also works when an OS wants
the constants explicitly.

| Component | amd64 / amd32 | arm64 / arm32 |
|---|---|---|
| UART | 16550 COM1 `0x3F8`, port I/O | PL011 `0x09000000`, MMIO |
| Exception table | 6-byte IDTR + 256 IDT gates, `lidt` | 16x128B VBAR_EL1 table, `msr vbar_el1` |
| Panic | `panic: <msg>` on COM1, then `cli; hlt` | same on PL011, then `wfe; b .` |

`ci/osdev-isa.py` guards the contract: four subpackages parse on both lines
and export the same API, every body lowers to its declared builtin, and the
AArch64 system-register / MMIO words are derived from the ARM encoding rules
rather than trusted as literals. It also checks the emitted IDTR descriptor
and the 2 KiB-aligned VBAR_EL1 table, and compiles component-level,
framebuffer and mm programs for both bare targets (real QEMU serial checks
on Actions).

All 12 hooks are now landed on the two bare backends; `boot()` runs the UART
and exception-table prologue automatically.

## 9. Runtime MMIO, framebuffer and real interrupt gates

Each subpackage gains `mmio_write(addr, val)`, `mmio_read(addr)`, `fb_init()`
and `fb_put(row, col, ch, attr)` plus `FB_BASE`. These are runtime
physical-address operations, not compile-time constants:

| Hook | bare-amd64 (i386) | bare-arm64 (AArch64) |
|---|---|---|
| `mmio_write` | `mov [edx], eax` | `str x0, [x1]` |
| `mmio_read` | `mov eax, [eax]` | `ldr x0, [x0]` |
| `fb_init` | `rep stosd` clears 80x25 VGA | no-op (PL011 is the console) |
| `fb_put` | runtime cell `(attr<<8)|ch` at `0xB8000` | `strb w1, [x2]` to PL011 |

The 256 IDT gates are no longer all-zero placeholders: each is a real
0x8E interrupt gate pointing at a `cli; hlt; jmp .` stub appended after the
table, and `exceptions_init` now remaps the 8259 PIC (IRQ0-7 to 0x20,
IRQ8-15 to 0x28) before masking all lines. `cpp/tests/osdev/fb.lk` is the
differential corpus — one source, both architectures, VM-mirrored output,
verified instruction words and QEMU serial check on Actions. The reference
OS in `examples/osdev-tiny/` stays 2 files / 8 lines regardless.

## 10. AArch64 memory management

`bare-arm64` now lowers the three mm hooks to real EL1 system-register
code, so an OS can allocate a frame, write a page-table entry and enable
the MMU without leaving Larkin:

| Hook | Lowering |
|---|---|
| `pmm_alloc` | bump counter in scratch RAM, returns `n*4096` |
| `vmm_map` | runtime `(va>>30)&511` index, real 1 GiB block descriptor store |
| `mmu_init` | L0/L1 identity map, `msr ttbr0_el1` / `tcr_el1` / `mair_el1`, `mrs`+`orr`+`msr sctlr_el1`, `isb` |

The hierarchy is a level-0 table at `0x400F0000` whose first entry points
to a level-1 table at `0x400F1000` (512 one-GiB block descriptors);
`mmu_init` installs a fixed identity block for the kernel RAM at
`0x40000000` and leaves the low-GiB entry that `vmm_map` wrote intact, so
the PL011 UART stays reachable after `SCTLR_EL1.M` is set. `TCR_EL1` is
`0x3510` (T0SZ=16, 4 KiB granule). All scratch addresses are fixed
4 KiB-aligned QEMU `virt` RAM, so this works on the single-function
`emit-elf` path with no heap or kernel-mode backend. `cpp/tests/osdev/
mm64.lk` is the differential corpus; `ci/osdev-isa.py` derives every
system-register word from the A64 encoding rules, checks the emitted
image and boots it in QEMU on Actions. i386 mm remains on the
`emit-kernel` path (`KernelBareAmd64Backend`) where the real heap lives.

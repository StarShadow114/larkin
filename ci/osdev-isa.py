#!/usr/bin/env python3
"""Verify the osdev subpackages and their AOT instruction encodings.

The four ``stdlib/std/osdev/<arch>.lk`` subpackages declare one shared API
for what every architecture's OS must bring up (UART, pmm/vmm/mmu, exception
table, panic, halt). This script guards that contract and the machine-code
encodings the AOT backends emit for it:

* all four subpackages exist, parse on both the Python 0.2.5 line and the
  C++ line, and export exactly the same function names plus architecture
  constants;
* every exported function body lowers to the expected architecture-neutral
  builtin in the C++ bytecode unit;
* the AArch64 system-register / MMIO instruction words are derived here from
  the ARM encoding rules, so a wrong literal in ``cpp/src/elf.cpp`` cannot
  pass unnoticed;
* the i386 IDTR descriptor and the AArch64 VBAR_EL1 vector table are present
  in the emitted bare images at the address handed to the backend.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SUB = REPO_ROOT / "stdlib" / "std" / "osdev"
CPP = REPO_ROOT / "cpp" / "build" / "larkin-cpp"
LARKIN = REPO_ROOT / "bin" / "larkin"
SRC = REPO_ROOT / "examples" / "osdev-tiny" / "src" / "main.lk"

ARCHES = ("amd64", "amd32", "arm64", "arm32")
FUNCTIONS = {
    "uart_init": "_osdev_uart_init",
    "uart_putc": "_osdev_uart_putc",
    "pmm_alloc": "_osdev_pmm_alloc",
    "vmm_map": "_osdev_vmm_map",
    "mmu_init": "_osdev_mmu_init",
    "exceptions_init": "_osdev_exceptions_init",
    "panic": "_osdev_panic",
    "halt": "_osdev_halt",
    "mmio_write": "_osdev_mmio_write",
    "mmio_read": "_osdev_mmio_read",
    "fb_init": "_osdev_fb_init",
    "fb_put": "_osdev_fb_put",
}


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def qemu_serial(cmd: list[str], expect: str, log: Path,
                timeout: int = 150) -> tuple[str, bool]:
    """Boot QEMU until `expect` appears on serial, then stop it.

    A bare kernel halts in wfe/hlt and never exits, so a fixed sleep wastes
    minutes and a too-short one reports a false failure on slow TCG runners.
    Here the serial log is polled and the emulator is stopped as soon as the
    expected text arrives (or after the generous deadline).
    """
    import shutil
    emu = shutil.which(cmd[0])
    if not emu:
        return "", False
    argv = [emu] + cmd[1:]
    with log.open("wb") as out:
        proc = subprocess.Popen(argv, stdout=out, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + timeout
        found = False
        try:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    break
                text = log.read_text(encoding="utf-8", errors="replace")
                if expect in text:
                    found = True
                    break
                time.sleep(0.2)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        return log.read_text(encoding="utf-8", errors="replace"), found


def fail(msg: str) -> int:
    print(f"FAIL {msg}", file=sys.stderr)
    return 1


def a64_sysreg_msr(op0: int, op1: int, crn: int, crm: int, op2: int,
                   rt: int) -> int:
    """Derive ``msr <sysreg>, x<rt>`` from the A64 encoding rules."""
    sysreg = (op0 << 14) | (op1 << 11) | (crn << 7) | (crm << 3) | op2
    return 0xD5100000 | (sysreg << 5) | rt


def a64_str_w3_off(off: int) -> int:
    """``str w3, [x2, #off]`` — 32-bit unsigned-offset store."""
    if off % 4 or off > 0x3FFF:
        raise ValueError(f"bad MMIO offset {off}")
    return 0xB9000000 | ((off // 4) << 10) | (2 << 5) | 3


def a64_msr(op0: int, op1: int, crn: int, crm: int, op2: int,
            rt: int) -> int:
    """Alias of a64_sysreg_msr for the explicit ``msr`` mnemonic."""
    return a64_sysreg_msr(op0, op1, crn, crm, op2, rt)


def a64_mrs(op0: int, op1: int, crn: int, crm: int, op2: int,
            rt: int) -> int:
    """``mrs x<rt>, <sysreg>`` from the A64 encoding rules."""
    sysreg = (op0 << 14) | (op1 << 11) | (crn << 7) | (crm << 3) | op2
    return 0xD5300000 | (sysreg << 5) | rt


def a64_add_reg(rn: int, rm: int, rd: int) -> int:
    """``add x<rd>, x<rn>, x<rm>`` (shifted register, LSL #0)."""
    return 0x8B000000 | (rm << 16) | (rn << 5) | rd


def a64_orr_reg(rn: int, rm: int, rd: int) -> int:
    """``orr x<rd>, x<rn>, x<rm>`` (shifted register, LSL #0)."""
    return 0xAA000000 | (rm << 16) | (rn << 5) | rd


def a64_ubfm(rn: int, rd: int, immr: int, imms: int) -> int:
    """``ubfm x<rd>, x<rn>, #immr, #imms`` (lsr/ubfx aliases)."""
    return 0xD3400000 | (immr << 16) | (imms << 10) | (rn << 5) | rd


def a64_strb(rt: int, rn: int) -> int:
    """``strb w<rt>, [x<rn>]`` — byte store with zero unsigned offset."""
    return 0x39000000 | (rn << 5) | rt


def a64_str64(rt: int, rn: int) -> int:
    """``str x<rt>, [x<rn>]`` — 64-bit store with zero unsigned offset."""
    return 0xF9000000 | (rn << 5) | rt


def a64_ldr64(rt: int, rn: int) -> int:
    """``ldr x<rt>, [x<rn>]`` — 64-bit load with zero unsigned offset."""
    return 0xF9400000 | (rn << 5) | rt


def check_subpackages() -> str:
    if not CPP.exists():
        return "larkin-cpp missing; run ./cpp/build.sh"
    for arch in ARCHES:
        path = SUB / f"{arch}.lk"
        if not path.is_file():
            return f"missing subpackage {path.relative_to(REPO_ROOT)}"
        text = path.read_text(encoding="utf-8")
        names = re.findall(r"^export fn (\w+)\(", text, re.M)
        if set(names) != set(FUNCTIONS):
            return f"{arch}: API mismatch {sorted(names)}"
        consts = re.findall(r"^export const (\w+):", text, re.M)
        if ("UART_BASE" not in consts or "PAGE_SIZE" not in consts or
                "FB_BASE" not in consts):
            return f"{arch}: missing architecture constants"
        # Python 0.2.5 line must still accept the subpackage.
        p = run([str(LARKIN), "check", str(path)])
        if p.returncode != 0:
            return f"{arch}: Python check failed: {p.stderr.strip()}"
        # C++ line must lower every body to the declared builtin.
        u = run([str(CPP), "dump-unit", str(path)])
        if u.returncode != 0:
            return f"{arch}: dump-unit failed: {u.stderr.strip()}"
        unit = json.loads(u.stdout)
        calls = []
        for fn in unit["functions"]:
            for ins in fn["code"]:
                if isinstance(ins, list) and len(ins) > 1 and ins[0] == 20:
                    calls.append(str(ins[1]))
        for name, builtin in FUNCTIONS.items():
            if "builtin::" + builtin not in calls:
                return f"{arch}: {name} did not lower to {builtin}"
        print(f"  {arch}.lk: {len(names)} exports, {len(consts)} constants, "
              "both lines agree")
    return ""


def check_encodings() -> str:
    cpp_text = (REPO_ROOT / "cpp" / "src" / "elf.cpp").read_text(
        encoding="utf-8")
    expected = {
        "msr vbar_el1, x4": a64_sysreg_msr(3, 0, 12, 0, 0, 4),
        "strb w0, [x2]": a64_strb(0, 2),
        "strb w1, [x2]": a64_strb(1, 2),
        "strb w3, [x2]": a64_strb(3, 2),
        "str x0, [x1]": a64_str64(0, 1),
        "ldr x0, [x0]": a64_ldr64(0, 0),
        "ldr x1, [x0]": a64_ldr64(1, 0),
        "str x2, [x0]": a64_str64(2, 0),
        "str x0, [x2]": a64_str64(0, 2),
        "add x1, x1, x3": a64_add_reg(1, 3, 1),
        "add x1, x1, x1": a64_add_reg(1, 1, 1),
        "add x2, x2, x1": a64_add_reg(2, 1, 2),
        "orr x0, x0, x3": a64_orr_reg(0, 3, 0),
        "orr x0, x0, x1": a64_orr_reg(0, 1, 0),
        "lsr x1, x1, #30": a64_ubfm(1, 1, 30, 63),
        "str x1, [x0]": a64_str64(1, 0),
        "ubfx x1, x1, #0, #9": a64_ubfm(1, 1, 0, 8),
        "msr ttbr0_el1, x0": a64_msr(3, 0, 2, 0, 0, 0),
        "msr tcr_el1, x0": a64_msr(3, 0, 2, 0, 2, 0),
        "msr mair_el1, x0": a64_msr(3, 0, 10, 2, 0, 0),
        "mrs x0, sctlr_el1": a64_mrs(3, 0, 1, 0, 0, 0),
        "msr sctlr_el1, x0": a64_msr(3, 0, 1, 0, 0, 0),
        "isb": 0xD5033FDF,
        "msr DAIFSet": 0xD50341DF,
        "wfe": 0xD503205F,
        "b .": 0x14000000,
    }
    for label, word in expected.items():
        literal = f"0x{word:08X}"
        if literal not in cpp_text:
            return f"{label}: expected {literal} in elf.cpp"
        print(f"  {label}: {literal} derived and present")
    # The six PL011 register offsets written by str_w3_off.
    for off in (0x30, 0x44, 0x24, 0x28, 0x2C):
        word = a64_str_w3_off(off)
        if f"str_w3_off(0x{off:X}," not in cpp_text:
            return f"PL011 offset 0x{off:X} not initialised"
        print(f"  str w3, [x2, #0x{off:X}]: 0x{word:08X}")
    return ""


def check_images() -> str:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        arm = tmp / "bare-arm64.elf"
        x86 = tmp / "bare-amd64.elf"
        for target, out in (("bare-arm64", arm), ("bare-amd64", x86)):
            p = run([str(CPP), "emit-elf", str(SRC), "--target", target,
                     "-o", str(out)])
            if p.returncode != 0:
                return f"emit-elf {target}: {p.stderr.strip()}"
        # i386: IDTR descriptor (limit 0x07FF + 32-bit base) and 2048 gate
        # bytes; the 6-byte descriptor is emitted right before the gates.
        d = x86.read_bytes()
        idx = d.find(b"\xff\x07", 64)
        if idx < 0:
            return "i386 IDTR limit 0x07FF missing"
        base = struct.unpack_from("<I", d, idx + 2)[0]
        # 0F 01 1D disp32 = lidt [disp32]; 0F 01 18 would read [eax] and
        # leave the disp32 as a stray `add eax, imm32` instruction.
        if b"\x0f\x01\x1d" not in d:
            return "i386 lidt [disp32] opcode missing"
        lidt = d.find(b"\x0f\x01\x1d")
        # bare-amd64 images are loaded at 0x00100000, so file offset idx
        # corresponds to virtual address 0x00100000 + idx.
        idtr_vaddr = 0x00100000 + idx
        if struct.unpack_from("<I", d, lidt + 3)[0] != idtr_vaddr:
            return "i386 lidt operand does not point at the IDTR descriptor"
        print(f"  i386: lidt [disp32] -> IDTR at {idtr_vaddr:#x} verified")
        phoff = struct.unpack_from("<I", d, 28)[0]
        vaddr = struct.unpack_from("<I", d, phoff + 8)[0]
        if base != vaddr + idx + 6:
            return (f"i386 IDT base {base:#x} != descriptor end "
                    f"{vaddr + idx + 6:#x}")
        if len(d) < idx + 6 + 256 * 8:
            return "i386 IDT gates truncated"
        print(f"  i386: IDTR at {vaddr + idx:#x}, "
              f"256 gates at {base:#x}")
        # AArch64: 2 KiB-aligned vector table, 16 slots x 128 B, each slot
        # starting with `b .`; VBAR must point to its base.
        a = arm.read_bytes()
        vaddr = struct.unpack_from("<Q", a, struct.unpack_from("<Q", a, 32)[0]
                                   + 16)[0]
        found = None
        for off in range(0, len(a) - 2048, 4):
            if (vaddr + off) % 2048 == 0 and all(
                    struct.unpack_from("<I", a, off + s * 128)[0] == 0x14000000
                    for s in range(16)):
                found = vaddr + off
                break
        if found is None:
            return "AArch64 VBAR_EL1 vector table missing or misaligned"
        vbar_word = a64_sysreg_msr(3, 0, 12, 0, 0, 4)
        if f"0x{vbar_word:08X}" not in (
                REPO_ROOT / "cpp" / "src" / "elf.cpp").read_text(
                    encoding="utf-8"):
            return "msr vbar_el1 encoding not wired to backend"
        print(f"  AArch64: 16-slot VBAR_EL1 table at {found:#x} "
              "(2 KiB aligned)")

        # A component-level program must actually compile to machine code
        # on both bare targets, and its output must match the host VM.
        comp = tmp / "components.lk"
        comp.write_text(
            "import std::osdev\n"
            "fn main() -> Void {\n"
            "    osdev::boot()\n"
            "    osdev::uart_putc(79)\n"
            "    osdev::uart_putc(75)\n"
            "    osdev::halt()\n"
            "}\n", encoding="utf-8")
        vm = run([str(LARKIN), "run", str(comp)])
        if vm.returncode != 0:
            return f"component VM oracle failed: {vm.stderr.strip()}"
        print(f"  component VM oracle: {vm.stdout.strip()!r}")
        import platform
        import shutil
        native = platform.machine().lower() in ("x86_64", "amd64")
        for target, qemu_cmd in (
                ("bare-amd64", ["qemu-system-x86_64", "-net", "none", "-m", "64",
                               "-kernel", "{elf}", "-nographic", "-serial",
                               "mon:stdio"]),
                ("bare-arm64", ["qemu-system-aarch64", "-M", "virt",
                                "-cpu", "cortex-a57", "-m", "64",
                                "-kernel", "{elf}", "-nographic",
                                "-serial", "mon:stdio"])):
            img = tmp / f"components-{target}.elf"
            r = run([str(CPP), "emit-elf", str(comp), "--target", target,
                     "-o", str(img)])
            if r.returncode != 0:
                return f"component {target}: {r.stderr.strip()}"
            cmd = [qemu_cmd[0]] + [x.format(elf=str(img))
                                   for x in qemu_cmd[1:]]
            text, ok = qemu_serial(
                cmd, "OK", tmp / f"components-{target}.log")
            if shutil.which(qemu_cmd[0]):
                if not ok:
                    return f"component {target}: serial missing 'OK': {text!r}"
                print(f"  component {target}: QEMU serial printed 'OK'")
            else:
                print(f"  component {target}: emitted "
                      f"({img.stat().st_size} bytes), QEMU boot skipped")
        # ---- framebuffer + runtime MMIO on both bare targets ----
        fb = tmp / "fb.lk"
        fb.write_text(
            (REPO_ROOT / "cpp" / "tests" / "osdev" / "fb.lk").read_text(
                encoding="utf-8"), encoding="utf-8")
        vm = run([str(LARKIN), "run", str(fb)])
        if vm.returncode != 0 or "fb ok" not in vm.stdout:
            return f"fb VM oracle: {vm.stdout!r} {vm.stderr.strip()!r}"
        print(f"  fb VM oracle: {vm.stdout.strip()!r}")
        words = {
            "bare-amd64": [b"\xFC", b"\xF3\xAB", b"\x66\x89\x01",
                           b"\x89\x02"],
            "bare-arm64": [0xF9000020, 0x39000041],
        }
        for target, expect in words.items():
            img = tmp / f"fb-{target}.elf"
            r = run([str(CPP), "emit-elf", str(fb), "--target", target,
                     "-o", str(img)])
            if r.returncode != 0:
                return f"fb {target}: {r.stderr.strip() or r.stdout.strip()}"
            if target == "bare-amd64":
                d = img.read_bytes()
                for w in expect:
                    if w not in d:
                        return f"fb {target}: missing i386 word {w.hex()}"
            else:
                import importlib.util
                spec = importlib.util.spec_from_file_location(
                    "targ", REPO_ROOT / "ci" / "cpp-elf-targets.py")
                m = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(m)
                d = img.read_bytes()
                phoff = struct.unpack_from("<Q", d, 32)[0]
                phentsize = struct.unpack_from("<H", d, 54)[0]
                err = m.static_instruction_check(d, target, phoff, phentsize)
                if err:
                    return f"fb {target}: {err}"
                ws = m.code_words(d, 64, phoff, phentsize)
                for w in expect:
                    if w not in ws:
                        return f"fb {target}: missing AArch64 word {w:#010x}"
            print(f"  fb {target}: emitted ({img.stat().st_size} bytes), "
                  "MMIO/VGA words present")
            emu_name = ("qemu-system-x86_64" if target == "bare-amd64"
                        else "qemu-system-aarch64")
            cmd = ([emu_name, "-net", "none", "-m", "64", "-kernel", str(img),
                    "-nographic", "-serial", "mon:stdio"] if target == "bare-amd64"
                   else [emu_name, "-M", "virt", "-cpu", "cortex-a57",
                         "-m", "64", "-kernel", str(img), "-nographic",
                         "-serial", "mon:stdio"])
            text, ok = qemu_serial(cmd, "fb ok", tmp / f"fb-{target}.log")
            if shutil.which(emu_name):
                if not ok:
                    return f"fb {target}: serial missing 'fb ok': {text!r}"
                print(f"  fb {target}: QEMU serial printed 'fb ok'")
            else:
                print(f"  fb {target}: QEMU boot skipped (emulator absent)")

        if native:
            hosted = tmp / "components-amd64.elf"
            r = run([str(CPP), "emit-elf", str(comp), "--target", "amd64",
                     "-o", str(hosted)])
            if r.returncode == 0:
                return ("component builtins must stay bare-metal-only; "
                        "hosted amd64 unexpectedly succeeded")
            print("  hosted amd64: component calls honestly unsupported")

        # ---- mm: pmm_alloc / vmm_map / mmu_init on a real bare kernel ----
        mm = tmp / "mm.lk"
        mm.write_text(
            "import std::osdev\n"
            "fn main() -> Void {\n"
            "    osdev::boot()\n"
            "    let frame = osdev::pmm_alloc()\n"
            "    osdev::vmm_map(0, 0)\n"
            "    osdev::mmu_init()\n"
            "    osdev::serial(\"mm on\")\n"
            "    osdev::halt()\n"
            "}\n", encoding="utf-8")
        vm = run([str(LARKIN), "run", str(mm)])
        if vm.returncode != 0 or vm.stdout.strip() != "mm on":
            return f"mm VM oracle: {vm.stdout!r} {vm.stderr.strip()!r}"
        img = tmp / "mm-bare-amd64.elf"
        r = run([str(CPP), "emit-kernel", str(mm), "--target",
                 "bare-amd64", "-o", str(img)])
        if r.returncode != 0:
            return f"mm emit-kernel: {r.stderr.strip()}"
        data = img.read_bytes()
        for word in (b"\x0f\x22\xd8",   # mov cr3, eax
                     b"\x0f\x22\xe0",   # mov cr4, eax
                     b"\x0f\x22\xc0",   # mov cr0, eax
                     b"\xeb\x00"):       # prefetch flush
            if word not in data:
                return f"mm kernel missing control-register word {word.hex()}"
        print(f"  mm: VM 'mm on', bare-amd64 kernel {len(data)} bytes, "
              "CR3/CR4/CR0.PG words present")
        if shutil.which("qemu-system-x86_64"):
            text, ok = qemu_serial(
                ["qemu-system-x86_64", "-net", "none", "-m", "64",
                 "-kernel", str(img), "-nographic", "-serial", "mon:stdio"],
                "mm on", tmp / "mm-boot.log")
            if not ok:
                return f"mm QEMU boot did not print 'mm on': {text!r}"
            print("  mm: QEMU boot with paging enabled printed 'mm on'")
        else:
            print("  mm: QEMU boot skipped (emulator absent); "
                  "control-register code checked statically")

        # ---- mm on AArch64: TTBR0/TCR/MAIR/SCTLR in a bare image ----
        mm64 = tmp / "mm64.lk"
        mm64.write_text(
            (REPO_ROOT / "cpp" / "tests" / "osdev" / "mm64.lk").read_text(
                encoding="utf-8"), encoding="utf-8")
        vm = run([str(LARKIN), "run", str(mm64)])
        if vm.returncode != 0 or "mm on" not in vm.stdout:
            return f"mm64 VM oracle: {vm.stdout!r} {vm.stderr.strip()!r}"
        print("  mm64 VM oracle: 'mm on'")
        img64 = tmp / "mm-bare-arm64.elf"
        r = run([str(CPP), "emit-elf", str(mm64), "--target",
                 "bare-arm64", "-o", str(img64)])
        if r.returncode != 0:
            return f"mm64 emit-elf: {r.stderr.strip() or r.stdout.strip()}"
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "targ", REPO_ROOT / "ci" / "cpp-elf-targets.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        d = img64.read_bytes()
        phoff = struct.unpack_from("<Q", d, 32)[0]
        phentsize = struct.unpack_from("<H", d, 54)[0]
        err = m.static_instruction_check(d, "bare-arm64", phoff, phentsize)
        if err:
            return f"mm64 image: {err}"
        ws = m.code_words(d, 64, phoff, phentsize)
        required = (a64_str64(1, 0),             # table/block writes
                    a64_ubfm(1, 1, 30, 63),      # lsr x1, x1, #30
                    a64_msr(3, 0, 2, 0, 0, 0),   # msr ttbr0_el1
                    a64_msr(3, 0, 2, 0, 2, 0),   # msr tcr_el1
                    a64_msr(3, 0, 10, 2, 0, 0),  # msr mair_el1
                    a64_mrs(3, 0, 1, 0, 0, 0),   # mrs sctlr_el1
                    a64_msr(3, 0, 1, 0, 0, 0),   # msr sctlr_el1
                    0xD5033FDF,                   # isb
                    a64_str64(0, 2))              # page-table write
        for w in required:
            if w not in ws:
                return f"mm64 image missing derived word {w:#010x}"
        print(f"  mm64: bare-arm64 image {len(d)} bytes, "
              "TTBR0/TCR/MAIR/SCTLR/ISB words derived and present")
        if shutil.which("qemu-system-aarch64"):
            text, ok = qemu_serial(
                ["qemu-system-aarch64", "-M", "virt", "-cpu", "cortex-a57",
                 "-m", "64", "-kernel", str(img64), "-nographic",
                 "-serial", "mon:stdio"],
                "mm on", tmp / "mm64-boot.log")
            if not ok:
                return f"mm64 QEMU boot did not print 'mm on': {text!r}"
            print("  mm64: QEMU boot with MMU enabled printed 'mm on'")
        else:
            print("  mm64: QEMU boot skipped (emulator absent); "
                  "system-register code checked statically")
    return ""


def main() -> int:
    print("osdev subpackage + ISA encoding check")
    for step in (check_subpackages, check_encodings, check_images):
        err = step()
        if err:
            return fail(err)
    print("osdev subpackage + ISA encoding check passed "
          f"({len(ARCHES)} arches, {len(FUNCTIONS)} shared hooks)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

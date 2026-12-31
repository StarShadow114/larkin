// Phase 3 — multi-target ELF AOT backend for the C++ compiler line.
//
// The Function JSON from cpp/src/codegen.cpp is translated into a
// freestanding ELF executable. No linker, assembler, libc or cross toolchain
// is involved: ELF headers, program headers and machine code are emitted byte
// by byte by the compiler itself.
//
// Targets:
//   amd64       ELF64 / EM_X86_64  (Linux x86-64, syscall)
//   arm64       ELF64 / EM_AARCH64 (Linux AArch64, svc #0)
//   arm32       ELF32 / EM_ARM     (Linux ARM EABI, svc #0)
//   amd32       ELF32 / EM_386     (Linux i386, int 0x80)
//   bare-arm64  ELF64 / EM_AARCH64 (QEMU virt EL1, PL011 UART at 0x09000000)
//   bare-amd64  ELF32 / EM_386     (multiboot, QEMU -kernel, COM1 at 0x3f8)
//
// String constants are NUL-terminated in rodata and their lengths are known
// at compile time, so print/println/eprintln become direct write syscalls
// with no runtime strlen. Non-string numeric/bool/char constants are folded
// into text at compile time. Constructs outside the subset are reported via
// `unsupported` instead of being fabricated into a success.
#include "larkin/elf.hpp"

#include <algorithm>
#include <cstdio>
#include <map>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace larkin {

namespace {

// ---- ELF constants -------------------------------------------------------
constexpr uint16_t ET_EXEC = 2;
constexpr uint32_t PF_R = 4, PF_W = 2, PF_X = 1;
constexpr uint32_t PT_LOAD = 1;

struct TargetInfo {
  std::string name;
  bool is64;
  uint16_t machine;
  uint64_t vaddr;
  size_t ehsize, phentsize, hdrsize;
  uint32_t flags;
};

const TargetInfo kTargets[] = {
    {"amd64", true, 62, 0x400000, 64, 56, 120, 0},
    {"arm64", true, 183, 0x400000, 64, 56, 120, 0},
    {"arm32", false, 40, 0x00010000, 52, 32, 84, 0x05000000},  // EABI v5
    {"amd32", false, 3, 0x08048000, 52, 32, 84, 0},
    {"bare-arm64", true, 183, 0x40080000, 64, 56, 120, 0},     // QEMU virt
    {"bare-amd64", false, 3, 0x00100000, 52, 32, 84, 0},       // multiboot 1 MiB
};

const TargetInfo* find_target(const std::string& name) {
  for (const auto& t : kTargets)
    if (t.name == name) return &t;
  return nullptr;
}

struct Emitter {
  std::vector<uint8_t> out;
  void u8(uint8_t v) { out.push_back(v); }
  void u32(uint32_t v) {
    for (int i = 0; i < 4; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
  }
  void u64(uint64_t v) {
    for (int i = 0; i < 8; ++i) u8(static_cast<uint8_t>(v >> (8 * i)));
  }
  void bytes(std::initializer_list<uint8_t> bs) {
    for (uint8_t b : bs) u8(b);
  }
};

// ---- Phase 8 heap layout (kernel mode) ---------------------------------
// The single PT_LOAD is extended by p_memsz so this region is mapped R/W and
// zero-filled by the ELF loader; p_filesz stays the real image size.
//   [heap_base + 0]              bump offset (0 = first free data byte)
//   [heap_base + slot .. 0x1000) global slots, one per GLOBAL_* name
//   [heap_base + 0x1000 .. )     bump-allocated aggregates
constexpr uint64_t kHeapOffset = 0x80000;
constexpr uint64_t kHeapSize = 0x10000;
constexpr uint64_t kHeapData = 0x1000;
// AArch64 bare-metal mm scratch area (QEMU virt RAM starts at 0x40000000).
// The ELF image lives near 0x40080000; these fixed, 4 KiB-aligned addresses
// are plain zero-filled RAM, so the AOT code can build page tables there
// without an allocator or a linker script.
constexpr uint64_t kA64PgDir = 0x400F0000;     // level-0 table (512 x 8B)
constexpr uint64_t kA64PgL1 = 0x400F1000;      // level-1 table (1 GiB blocks)
constexpr uint64_t kA64PmmNext = 0x400F2000;   // frame bump counter
constexpr uint64_t kA64FrameBase = 0x00000000; // first allocatable frame

// ---- Per-target machine-code backend ------------------------------------
class Backend {
 public:
  explicit Backend(Emitter& e) : e_(e) {}
  virtual ~Backend() = default;

  virtual void push_addr(uint64_t addr) = 0;   // CONST: address of folded text
  virtual void push_nil() = 0;                 // NIL
  virtual void pop() = 0;                      // POP
  virtual void dup() = 0;                      // DUP
  virtual void swap() = 0;                     // SWAP
  virtual void write(uint32_t fd, bool newline, uint64_t newline_addr,
                     size_t len, const std::string& text) = 0;  // CALL print/…
  virtual void exit(int stack_slots) = 0;      // RETURN / HALT
  // `panic(...)`: emit a nonzero-status exit after the diagnostic report.
  // Bare-metal backends spin instead; default keeps status 0 for compat.
  virtual void panic_exit() { exit(0); }
  virtual void add() = 0;                      // ADD
  virtual void sub() = 0;                      // SUB
  virtual void init_stack(uint64_t) {}         // bare-metal: sp is undefined
  // ---- osdev: architecture bootstrap / shutdown hooks -------------------
  // `std::osdev::boot()` and `std::osdev::halt()` lower to these. Defaults
  // are no-ops on hosted targets; each bare-metal backend emits the real
  // per-architecture prologue (interrupt disable, controller ready, halt).
  virtual void osdev_boot() {}
  virtual void osdev_halt() {}
  // ---- osdev/<arch> components ------------------------------------------
  // `false` = this backend has not implemented the hook yet, so the
  // Translator reports an honest `unsupported` instead of emitting wrong
  // machine code. Implemented by the two bare-metal backends.
  virtual bool osdev_uart_init() { return false; }
  virtual bool osdev_uart_putc() { return false; }
  virtual bool osdev_pmm_alloc() { return false; }
  virtual bool osdev_vmm_map() { return false; }
  virtual bool osdev_mmu_init() { return false; }
  virtual bool osdev_exceptions_init() { return false; }
  virtual bool osdev_panic(const std::string&) { return false; }
  // Runtime physical-address MMIO and the architecture's display surface.
  // `fb_put` is VGA text on x86 and a PL011 terminal character on ARM.
  virtual bool osdev_mmio_write() { return false; }
  virtual bool osdev_mmio_read() { return false; }
  virtual bool osdev_fb_init() { return false; }
  virtual bool osdev_fb_put() { return false; }
  // Address of the statically built exception table in the image, supplied
  // by emit_elf / emit_kernel once rodata layout is fixed.
  virtual void set_osdev_table(uint64_t /*addr*/) {}
  // Phase 5 C-ABI object backend hooks. Defaults keep every existing
  // backend's behaviour unchanged.
  virtual void push_num(int64_t v) { push_addr(static_cast<uint64_t>(v)); }
  virtual void call_extern(const std::string&, int) {}

  // ---- Phase 6: linked-kernel subset (functions, locals, control flow) ----
  // Defaults make every pre-Phase-6 backend behave exactly as before.
  virtual bool kernel() const { return false; }
  virtual void prologue(int /*params*/, int /*slots*/) {}
  virtual void ret(int /*stack_slots*/) { exit(0); }
  virtual void load_local(int /*slot*/) {}
  virtual void store_local(int /*slot*/) {}
  virtual void arith(int /*op*/) {}
  virtual void unary(int /*op*/) {}
  // Both return the offset of the rel32 immediate inside .text for patching.
  virtual size_t jump(bool /*conditional*/, bool /*if_true*/) { return 0; }
  virtual size_t call_internal(int /*argc*/ = 0) { return 0; }
  virtual void patch(size_t /*imm_off*/, size_t /*target_off*/) {}
  virtual void patch_absolute(size_t /*imm_off*/, uint64_t /*addr*/) {}

  // ---- Phase 8: L1 aggregates / globals (kernel mode only) --------------
  // `false` means "not implemented on this backend", so the Translator
  // reports an honest `unsupported` rather than emitting wrong machine code.
  virtual bool set_heap(uint64_t /*base*/) { return false; }
  virtual bool make_aggregate(int /*n*/, int /*tag*/) { return false; }
  virtual bool index_get() { return false; }
  virtual bool index_set() { return false; }
  virtual bool field_get(int /*idx*/) { return false; }
  virtual bool field_set(int /*idx*/) { return false; }
  virtual bool global_get(int /*slot*/) { return false; }
  virtual bool global_set(int /*slot*/) { return false; }
  virtual bool pow_int() { return false; }
  virtual bool cast_noop(int /*kind*/) { return false; }
  virtual bool unwrap_value() { return false; }
  // ---- Phase 9: managed-pointer opcodes (VM PtrVal semantics) ----------
  virtual bool addr_local(int /*slot*/) { return false; }
  virtual bool addr_global(int /*slot*/) { return false; }
  virtual bool load_ptr() { return false; }
  virtual bool store_ptr() { return false; }
  virtual bool addr_field(int /*idx*/) { return false; }
  // ---- Phase 10: range / iterator / enum / assert / Long ops -----------
  // Returns the rel32 immediate offset of the exhaustion jump (patched
  // against the target pc by emit_kernel), or 0 when unsupported.
  virtual size_t iter_next() { return 0; }
  virtual bool iter_new() { return false; }
  virtual bool assert_value() { return false; }
  // Emits a one-shot lazy initializer: if the flag is unset, call the thunk
  // (returned rel32 immediate for fn_offsets patching), cache the result in
  // the global slot and set the flag; then push the global value.
  virtual size_t lazy_get(int /*slot*/) { return 0; }
  // ---- Phase 12: the last opcode layer (L1/L2 runtime services) -------
  // Every default reports "not implemented on this backend" so the
  // Translator fails honestly instead of emitting wrong machine code.
  virtual bool slice_value(int /*flags*/) { return false; }
  virtual bool make_enum(int /*n*/, int /*tag*/) { return false; }
  virtual bool enum_tag() { return false; }
  virtual bool enum_get(int /*idx*/) { return false; }
  virtual bool call_value(int /*argc*/, int /*captures*/) { return false; }
  virtual bool new_class(int /*capacity*/) { return false; }
  virtual size_t call_method(int /*argc*/) { return 0; }
  virtual size_t raise_error() { return 0; }
  virtual bool error_kind() { return false; }
  virtual bool error_code() { return false; }
  virtual bool error_field(const std::string& /*name*/) { return false; }
  virtual size_t push_fn_address() { return 0; }
  virtual bool type_is(bool /*answer*/) { return false; }
  virtual bool safe_cast(bool /*keep*/) { return false; }
  virtual size_t make_closure(int /*argc*/) { return 0; }
  size_t pc() const { return e_.out.size(); }

 protected:
  Emitter& e_;
};

// --- AMD64 ---------------------------------------------------------------
class Amd64Backend : public Backend {
 public:
  explicit Amd64Backend(Emitter& e) : Backend(e) {}
  void push_addr(uint64_t a) override {
    e_.bytes({0x48, 0xB8}); e_.u64(a); e_.u8(0x50);          // movabs rax, a; push rax
  }
  void push_nil() override {
    e_.bytes({0x48, 0x31, 0xC0, 0x50});                       // xor rax,rax; push rax
  }
  void pop() override { e_.bytes({0x48, 0x83, 0xC4, 0x08}); } // add rsp,8
  void dup() override { e_.bytes({0x58, 0x50, 0x50}); }       // pop rax; push rax; push rax
  void swap() override { e_.bytes({0x58, 0x5B, 0x50, 0x53}); } // pop rax; pop rbx; push rax; push rbx
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
              const std::string&) override {
    e_.u8(0x5E);                                               // pop rsi
    mov_edx(len); mov_edi(fd); mov_eax(1); e_.bytes({0x0F, 0x05});
    e_.u8(0x50);                                               // push rax (result)
    if (nl) {
      e_.bytes({0x48, 0xBE}); e_.u64(nl_addr);                  // movabs rsi, nl
      mov_edx(1); mov_edi(fd); mov_eax(1); e_.bytes({0x0F, 0x05});
      e_.u8(0x50);
    }
  }
  void exit(int) override {
    mov_eax(60); e_.bytes({0x48, 0x31, 0xFF, 0x0F, 0x05});
  }
  void panic_exit() override {
    e_.u8(0xB8); e_.u32(60);            // mov eax, SYS_exit
    e_.u8(0xBF); e_.u32(1);             // mov edi, 1
    e_.bytes({0x0F, 0x05});             // syscall
  }
  void add() override { binary(0x48, 0x01, 0xD8); }
  void sub() override { binary(0x48, 0x29, 0xD8); }

 protected:
  void mov_eax(uint32_t v) { e_.u8(0xB8); e_.u32(v); }
  void mov_edi(uint32_t v) { e_.bytes({0x48, 0xC7, 0xC7}); e_.u32(v); }
  void mov_edx(uint32_t v) { e_.bytes({0x48, 0xC7, 0xC2}); e_.u32(v); }
  void binary(uint8_t rex, uint8_t op, uint8_t modrm) {
    e_.bytes({0x5B, 0x58, rex, op, modrm, 0x50});
  }
};

// --- AMD32 (i386, int 0x80) ----------------------------------------------
class Amd32Backend : public Backend {
 public:
  explicit Amd32Backend(Emitter& e) : Backend(e) {}
  void push_addr(uint64_t a) override {
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(a)); e_.u8(0x50); // mov eax,a; push eax
  }
  void push_nil() override { e_.bytes({0x31, 0xC0, 0x50}); }     // xor eax,eax; push eax
  void pop() override { e_.bytes({0x83, 0xC4, 0x04}); }          // add esp,4
  void dup() override { e_.bytes({0x58, 0x50, 0x50}); }
  void swap() override { e_.bytes({0x58, 0x5B, 0x50, 0x53}); }
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
              const std::string&) override {
    e_.u8(0x59);                                                 // pop ecx
    mov_ebx(fd); mov_edx(len); mov_eax(4); syscall();
    e_.u8(0x50);
    if (nl) {
      e_.u8(0xB9); e_.u32(static_cast<uint32_t>(nl_addr));       // mov ecx, nl
      mov_ebx(fd); mov_edx(1); mov_eax(4); syscall();
      e_.u8(0x50);
    }
  }
  void exit(int) override { e_.bytes({0x31, 0xDB}); mov_eax(1); syscall(); }
  void panic_exit() override {
    mov_eax(1); e_.u8(0xBB); e_.u32(1); syscall();  // exit(1)
  }
  void add() override { binary(0x01, 0xD8); }
  void sub() override { binary(0x29, 0xD8); }

 protected:
  void syscall() { e_.bytes({0xCD, 0x80}); }
  void mov_eax(uint32_t v) { e_.u8(0xB8); e_.u32(v); }
  void mov_ebx(uint32_t v) { e_.u8(0xBB); e_.u32(v); }
  void mov_edx(uint32_t v) { e_.u8(0xBA); e_.u32(v); }
  void binary(uint8_t op, uint8_t modrm) {
    e_.bytes({0x5B, 0x58, op, modrm, 0x50});
  }
};

// --- AArch64 -------------------------------------------------------------
class Arm64Backend : public Backend {
 public:
  explicit Arm64Backend(Emitter& e) : Backend(e) {}
  void push_addr(uint64_t a) override {
    mov_imm(0, a); push_x0();
  }
  void push_nil() override { mov_imm(0, 0); push_x0(); }
  void pop() override { e_.u32(0x910043FF); }   // add sp, sp, #16
  void dup() override {
    pop_x0(); push_x0(); push_x0();
  }
  void swap() override {
    pop_x0();                         // x0 = top (a)
    e_.u32(0xF84107E1);              // ldr x1, [sp], #16  -> x1 = b
    push_x0();                        // push a
    e_.u32(0xF81F0FE1);              // str x1, [sp, #-16]! -> push b
  }
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
              const std::string&) override {
    e_.u32(0xF84107E1);              // ldr x1, [sp], #16  (buf)
    mov_imm(0, fd);                  // x0 = fd
    mov_imm(2, len);                 // x2 = len
    mov_imm(8, 64);                  // x8 = SYS_write
    svc(); push_x0();
    if (nl) {
      mov_imm(1, nl_addr);           // x1 = "\n"
      mov_imm(0, fd); mov_imm(2, 1); mov_imm(8, 64); svc(); push_x0();
    }
  }
  void exit(int) override { mov_imm(0, 0); mov_imm(8, 93); svc(); }
  void panic_exit() override { mov_imm(0, 1); mov_imm(8, 93); svc(); }
  void add() override { binary(0x8B010000); }
  void sub() override { binary(0xCB010000); }

 protected:
  void svc() { e_.u32(0xD4000001); }
  // 16-byte slots keep sp 16-byte aligned at every svc, as required on real
  // AArch64 hardware (QEMU tolerates the 8-byte variant; hardware SIGBUSes).
  void push_x0() { e_.u32(0xF81F0FE0); }        // str x0, [sp, #-16]!
  void pop_x0() { e_.u32(0xF84107E0); }         // ldr x0, [sp], #16
  // movz/movk sequence loading an arbitrary 64-bit immediate into xN.
  void mov_imm(int rd, uint64_t v) {
    bool first = true;
    for (int shift = 0; shift < 64; shift += 16) {
      uint16_t part = static_cast<uint16_t>((v >> shift) & 0xFFFF);
      if (!first && part == 0) continue;
      uint32_t base = first ? 0xD2800000u : 0xF2800000u;  // movz / movk
      e_.u32(base | (static_cast<uint32_t>(shift / 16) << 21) |
             (static_cast<uint32_t>(part) << 5) | static_cast<uint32_t>(rd));
      first = false;
    }
    if (first) e_.u32(0xD2800000u | static_cast<uint32_t>(rd));
  }
  void binary(uint32_t insn) {
    e_.u32(0xF84107E1);              // ldr x1, [sp], #16
    e_.u32(0xF84107E0);              // ldr x0, [sp], #8
    e_.u32(insn);                    // add/sub x0, x0, x1
    push_x0();
  }
};

// --- ARM32 (AArch32 EABI, svc #0) -----------------------------------------
class Arm32Backend : public Backend {
 public:
  explicit Arm32Backend(Emitter& e) : Backend(e) {}
  void push_addr(uint64_t a) override { mov_imm(0, a); push_r0(); }
  void push_nil() override { mov_imm(0, 0); push_r0(); }
  void pop() override { e_.u32(0xE28DD004); }   // add sp, sp, #4
  void dup() override { pop_r0(); push_r0(); push_r0(); }
  void swap() override {
    pop_r0();
    e_.u32(0xE49D1004);              // ldr r1, [sp], #4
    push_r0();
    e_.u32(0xE52D1004);              // str r1, [sp, #-4]!
  }
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
              const std::string&) override {
    e_.u32(0xE49D1004);              // ldr r0, [sp], #4 (buf)
    e_.u32(0xE1A01000);              // mov r1, r0
    mov_imm(0, fd); mov_imm(2, len); mov_imm(7, 4);
    svc(); push_r0();
    if (nl) {
      mov_imm(1, nl_addr);
      mov_imm(0, fd); mov_imm(2, 1); mov_imm(7, 4); svc(); push_r0();
    }
  }
  void exit(int) override { mov_imm(0, 0); mov_imm(7, 1); svc(); }
  void panic_exit() override { mov_imm(0, 1); mov_imm(7, 1); svc(); }
  void add() override { binary(0xE0800001); }
  void sub() override { binary(0xE0400001); }

 protected:
  void svc() { e_.u32(0xEF000000); }
  void push_r0() { e_.u32(0xE52D0004); }        // str r0, [sp, #-4]!
  void pop_r0() { e_.u32(0xE49D0004); }         // ldr r0, [sp], #4
  // movw + movt loading any 32-bit immediate into rN.
  void mov_imm(int rd, uint64_t v) {
    uint32_t x = static_cast<uint32_t>(v);
    uint32_t lo = x & 0xFFFF, hi = (x >> 16) & 0xFFFF;
    uint32_t r = static_cast<uint32_t>(rd) << 12;
    e_.u32(0xE3000000u | ((lo >> 12) << 16) | r | (lo & 0xFFF)); // movw
    if (hi) e_.u32(0xE3400000u | ((hi >> 12) << 16) | r | (hi & 0xFFF)); // movt
  }
  void binary(uint32_t insn) {
    e_.u32(0xE49D1004);              // ldr r1, [sp], #4
    e_.u32(0xE49D0004);              // ldr r0, [sp], #4
    e_.u32(insn);
    push_r0();
  }
};

// --- Bare-metal AArch64 (QEMU virt, PL011 UART) ---------------------------
// No kernel, no syscalls, no libc: characters go straight to the memory-
// mapped UART. The folded string text is expanded at compile time into one
// movz + one strb per character, so the kernel needs no loop, no strlen and
// no runtime integer formatting.
class BareArm64Backend : public Arm64Backend {
 public:
  explicit BareArm64Backend(Emitter& e) : Arm64Backend(e) {}
  void write(uint32_t, bool nl, uint64_t, size_t,
             const std::string& text) override {
    pop();                         // consume the CONST address slot
    mov_imm(2, 0x09000000);        // PL011 UARTDR on the QEMU virt machine
    for (unsigned char ch : text) emit_char(ch);
    if (nl) emit_char('\n');
    push_nil();                    // CALL still pushes one result
  }
  void exit(int) override {
    e_.u32(0xD503205F);            // wfe
    e_.u32(0x14000000);            // b . (never returns)
  }
  void panic_exit() override { exit(0); }  // halt, never a Linux svc
  void init_stack(uint64_t addr) override {
    // QEMU starts EL1 code with an undefined sp. Park it in plain RAM
    // above the image. movz/movk with Rd=31 is xzr, so move via x3.
    mov_imm(3, addr);
    e_.u32(0x9100007F);            // mov sp, x3
  }
  void osdev_boot() override {
    // DAIF masked before any driver work, then the architecture components
    // every AArch64 OS must bring up: PL011 UART + VBAR_EL1 vector table.
    e_.u32(0xD50341DF);            // msr DAIFSet, #0x3
    osdev_uart_init();
    osdev_exceptions_init();
  }
  void osdev_halt() override {
    e_.u32(0xD503205F);            // wfe
    e_.u32(0x14000000);            // b .
  }
  void set_osdev_table(uint64_t addr) override { vbar_addr_ = addr; }
  bool osdev_uart_init() override {
    // PL011 (QEMU virt): disable, clear interrupts, 115200 baud, 8N1 with
    // FIFO, then UARTEN|TXE. str w3,[x2,#off] writes real MMIO registers.
    mov_imm(2, 0x09000000);
    str_w3_off(0x30, 0);           // UARTCR = 0
    str_w3_off(0x44, 0x7FF);      // UARTICR: clear all interrupts
    str_w3_off(0x24, 13);         // UARTIBRD = 13
    str_w3_off(0x28, 0);          // UARTFBRD = 0
    str_w3_off(0x2C, 0x70);       // UARTLCR_H: WLEN8 + FEN
    str_w3_off(0x30, 0x301);      // UARTCR: UARTEN | TXE
    return true;
  }
  bool osdev_uart_putc() override {
    pop_x0();                      // x0 = runtime char
    mov_imm(2, 0x09000000);
    e_.u32(0x39000040);            // strb w0, [x2]
    return true;
  }
  bool osdev_exceptions_init() override {
    if (!vbar_addr_) return false;
    mov_imm(4, vbar_addr_);
    e_.u32(0xD518C004);            // msr vbar_el1, x4
    return true;
  }
  bool osdev_panic(const std::string& text) override {
    pop_x0();                      // discard Str pointer
    mov_imm(2, 0x09000000);
    for (unsigned char ch : std::string("panic: ") + text) emit_char(ch);
    emit_char('\n');
    e_.u32(0xD503205F);            // wfe
    e_.u32(0x14000000);            // b .
    return true;
  }
  bool osdev_mmio_write() override {
    pop_x0();                      // x0 = value
    e_.u32(0xF84107E1);            // ldr x1, [sp], #16 — runtime address
    e_.u32(0xF9000020);            // str x0, [x1] — real MMIO store
    return true;
  }
  bool osdev_mmio_read() override {
    pop_x0();                      // x0 = runtime address
    e_.u32(0xF9400000);            // ldr x0, [x0]
    push_x0();
    return true;
  }
  bool osdev_fb_init() override {
    // QEMU virt has no VGA: the PL011 UART (already set up by boot()) is
    // the display surface. Nothing extra to initialise.
    return true;
  }
  bool osdev_fb_put() override {
    // Args are pushed row, col, ch, attr; only `ch` reaches the terminal.
    pop_x0();                      // attr
    e_.u32(0xF84107E1);            // x1 = ch
    e_.u32(0xF84107E2);            // x2 = col
    e_.u32(0xF84107E3);            // x3 = row
    mov_imm(2, 0x09000000);        // PL011 UARTDR
    e_.u32(0x39000041);            // strb w1, [x2]
    return true;
  }
  // ---- AArch64 memory management: pmm / vmm / mmu ---------------------
  bool osdev_pmm_alloc() override {
    // frame = kA64FrameBase + (counter++ * 4096), counter in scratch RAM.
    mov_imm(0, kA64PmmNext);
    e_.u32(0xF9400001);            // ldr x1, [x0]
    e_.u32(0x91000422);            // add x2, x1, #1
    e_.u32(0xF9000002);            // str x2, [x0]
    mov_imm(3, 4096);
    e_.u32(0x9B037C21);            // mul x1, x1, x3
    mov_imm(3, kA64FrameBase);
    e_.u32(0x8B030021);            // add x1, x1, x3
    e_.u32(0xF81F0FE1);            // str x1, [sp, #-16]!
    return true;
  }
  bool osdev_vmm_map() override {
    // Runtime va -> a level-1 1 GiB block descriptor holding pa.
    // TTBR0_EL1 points at the level-0 table; its first entry points at
    // kA64PgL1, so index = (va >> 30) & 511, stride 8 bytes.
    pop_x0();                      // x0 = pa
    e_.u32(0xF84107E1);            // ldr x1, [sp], #16 — va
    e_.u32(0xD35EFC21);            // lsr x1, x1, #30
    e_.u32(0xD3402021);            // ubfx x1, x1, #0, #9 (index & 511)
    e_.u32(0x8B010021);            // add x1, x1, x1  } x8
    e_.u32(0x8B010021);            // add x1, x1, x1  } (byte offset)
    e_.u32(0x8B010021);            // add x1, x1, x1  }
    mov_imm(2, kA64PgL1);
    e_.u32(0x8B010042);            // add x2, x2, x1
    mov_imm(3, 0x401);             // AF | valid 1 GiB block descriptor
    e_.u32(0xAA030000);            // orr x0, x0, x3
    e_.u32(0xF9000040);            // str x0, [x2] — real page-table write
    return true;
  }
  bool osdev_mmu_init() override {
    // Build a real two-level identity map before switching the MMU on:
    //   L0[0] = table descriptor -> kA64PgL1
    //   L1[1] = 1 GiB block 0x40000000 -> 0x80000000 (QEMU virt kernel RAM)
    // L1[0] is whatever vmm_map wrote (identity for the low 1 GiB, where
    // the PL011 UART lives), so it is deliberately not clobbered.
    mov_imm(0, kA64PgDir);
    mov_imm(1, kA64PgL1 | 0x3);    // table descriptor
    e_.u32(0xF9000001);            // str x1, [x0] — L0[0]
    mov_imm(0, kA64PgL1 + 8);
    mov_imm(1, 0x40000401ULL);     // 1 GiB block at 0x40000000, AF|valid
    e_.u32(0xF9000001);            // str x1, [x0] — L1[1]
    mov_imm(0, kA64PgDir);
    e_.u32(0xD5182000);            // msr ttbr0_el1, x0
    // TCR: T0SZ=16 (48-bit VA, start at level 0), IRGN0/ORGN0=WB,
    // SH0=inner-shareable, TG0=4 KiB.
    mov_imm(0, 0x3510ULL);
    e_.u32(0xD5182040);            // msr tcr_el1, x0
    mov_imm(0, 0x00000000000000FFULL);  // MAIR: attr0 = Normal WB
    e_.u32(0xD518A200);            // msr mair_el1, x0
    e_.u32(0xD5381000);            // mrs x0, sctlr_el1
    mov_imm(1, 1);
    e_.u32(0xAA010000);            // orr x0, x0, x1 (SCTLR.M)
    e_.u32(0xD5181000);            // msr sctlr_el1, x0 — MMU on
    e_.u32(0xD5033FDF);            // isb
    return true;
  }

 private:
  uint64_t vbar_addr_ = 0;
  void str_w3_off(uint32_t off, uint32_t val) {
    mov_imm(3, val);
    e_.u32(0xB9000000u | ((off / 4) << 10) | (2u << 5) | 3u);
  }
  void emit_char(unsigned char ch) {
    mov_imm(3, ch);                // movz x3, #ch (or movk chain)
    e_.u32(0x39000043);            // strb w3, [x2]
  }
};

// --- Bare-metal i386 (multiboot, QEMU -kernel, COM1) ----------------------
// QEMU loads a multiboot ELF at 1 MiB in 32-bit protected mode with no OS
// beneath it. Characters go to the 16550 COM1 data register via `out dx, al`.
class BareAmd64Backend : public Amd32Backend {
 public:
  explicit BareAmd64Backend(Emitter& e) : Amd32Backend(e) {}
  void write(uint32_t, bool nl, uint64_t, size_t,
             const std::string& text) override {
    pop();                         // consume the CONST address slot
    e_.u8(0xBA); e_.u32(0x3F8);   // mov edx, COM1
    for (unsigned char ch : text) emit_char(ch);
    if (nl) emit_char('\n');
    push_nil();
  }
  void exit(int) override {
    e_.bytes({0xFA, 0xF4, 0xEB, 0xFE});  // cli; hlt; jmp .
  }
  void panic_exit() override { exit(0); }  // halt, never int 0x80
  void init_stack(uint64_t addr) override {
    e_.u8(0xBC);                   // mov esp, imm32
    e_.u32(static_cast<uint32_t>(addr));
  }
  void osdev_boot() override {
    // osdev boot = per-architecture startup prologue + the OS components
    // every target must bring up before drivers run.
    e_.u8(0xFA);                   // cli — mask interrupts before drivers
    osdev_uart_init();
    osdev_exceptions_init();
  }
  void osdev_halt() override {
    e_.bytes({0xFA, 0xF4, 0xEB, 0xFE});   // cli; hlt; jmp .
  }
  void set_osdev_table(uint64_t addr) override { idtr_addr_ = addr; }
  bool osdev_uart_init() override {
    // 16550 COM1: DLAB on, divisor 1 (115200 baud), 8N1, FIFO enable,
    // interrupts off. Each out writes a real I/O port.
    out_port(0x3F8 + 3, 0x80);
    out_port(0x3F8 + 0, 0x01);
    out_port(0x3F8 + 1, 0x00);
    out_port(0x3F8 + 3, 0x03);
    out_port(0x3F8 + 2, 0xC7);
    out_port(0x3F8 + 1, 0x00);
    return true;
  }
  bool osdev_uart_putc() override {
    e_.u8(0x58);                   // pop eax — runtime char from the stack
    e_.u8(0xBA); e_.u32(0x3F8);   // mov edx, COM1
    e_.u8(0xEE);                   // out dx, al
    return true;
  }
  bool osdev_exceptions_init() override {
    if (!idtr_addr_) return false;
    // lidt [idtr] — real IDT register load; the 6-byte descriptor and the
    // 256 gates live in the image's rodata, built by emit_elf/emit_kernel.
    e_.bytes({0x0F, 0x01, 0x1D});  // lidt [disp32] (0F 01 /3, mod=00 rm=101)
    e_.u32(static_cast<uint32_t>(idtr_addr_));
    // 8259 PIC: ICW1..ICW4 remap IRQ0-7 to vectors 0x20..0x27 and
    // IRQ8-15 to 0x28..0x2F, then mask everything until a driver is ready.
    out_port(0x20, 0x11); out_port(0xA0, 0x11);
    out_port(0x21, 0x20); out_port(0xA1, 0x28);
    out_port(0x21, 0x04); out_port(0xA1, 0x02);
    out_port(0x21, 0x01); out_port(0xA1, 0x01);
    out_port(0x21, 0xFF); out_port(0xA1, 0xFF);
    return true;
  }
  bool osdev_mmio_write() override {
    e_.u8(0x58);                   // pop eax — value
    e_.u8(0x5A);                   // pop edx — runtime address
    e_.bytes({0x89, 0x02});        // mov [edx], eax — real MMIO store
    return true;
  }
  bool osdev_mmio_read() override {
    e_.u8(0x58);                   // pop eax — runtime address
    e_.bytes({0x8B, 0x00});        // mov eax, [eax]
    e_.u8(0x50);                   // push eax
    return true;
  }
  bool osdev_fb_init() override {
    // VGA text mode: clear 80x25 cells to " " on light-grey/black.
    e_.u8(0xFC);                   // cld
    e_.u8(0xBF); e_.u32(0xB8000);  // mov edi, 0xB8000
    e_.u8(0xB9); e_.u32(2000);     // mov ecx, 2000 (dwords)
    e_.u8(0xB8); e_.u32(0x07200720); // mov eax, 0x07200720
    e_.bytes({0xF3, 0xAB});        // rep stosd
    return true;
  }
  bool osdev_fb_put() override {
    // Args pushed row, col, ch, attr. Compute the VGA cell at runtime and
    // store the (attribute<<8)|character word — no compile-time addresses.
    e_.u8(0x58);                   // pop eax — attr
    e_.u8(0x5A);                   // pop edx — ch
    e_.u8(0x5B);                   // pop ebx — col
    e_.u8(0x59);                   // pop ecx — row
    e_.bytes({0xC1, 0xE0, 0x08});  // shl eax, 8
    e_.bytes({0x09, 0xD0});        // or eax, edx
    e_.bytes({0x6B, 0xC9, 0x50});  // imul ecx, ecx, 80
    e_.bytes({0x01, 0xD9});        // add ecx, ebx
    e_.bytes({0xD1, 0xE1});        // shl ecx, 1
    e_.bytes({0x81, 0xC1, 0x00, 0xB8, 0x0B, 0x00}); // add ecx, 0xB8000
    e_.bytes({0x66, 0x89, 0x01});  // mov [ecx], ax
    return true;
  }
  bool osdev_panic(const std::string& text) override {
    e_.u8(0x58);                   // pop eax — discard Str pointer
    e_.u8(0xBA); e_.u32(0x3F8);
    for (unsigned char ch : std::string("panic: ") + text) {
      e_.u8(0xB0); e_.u8(ch); e_.u8(0xEE);
    }
    e_.u8(0xB0); e_.u8('\n'); e_.u8(0xEE);
    e_.bytes({0xFA, 0xF4, 0xEB, 0xFE});
    return true;
  }

 private:
  uint64_t idtr_addr_ = 0;
  void out_port(uint32_t port, uint8_t val) {
    e_.u8(0xBA); e_.u32(port);     // mov edx, port
    e_.u8(0xB0); e_.u8(val);       // mov al, val
    e_.u8(0xEE);                   // out dx, al
  }
  void emit_char(unsigned char ch) {
    e_.u8(0xB0); e_.u8(ch);       // mov al, #ch
    e_.u8(0xEE);                  // out dx, al
  }
};

// --- Phase 6: linked-kernel subset ---------------------------------------
// These two backends keep the pre-Phase-6 emitters (syscall / COM1 writes,
// arithmetic helpers) but add a real stack frame, local slots, internal calls
// and rel32 jumps, so the AOT subset can express functions and loops.
// `patch` is called once the final code layout is known.
class KernelAmd64Backend : public Amd64Backend {
 public:
  explicit KernelAmd64Backend(Emitter& e) : Amd64Backend(e) {}
  bool kernel() const override { return true; }

  void prologue(int params, int slots) override {
    params_ = params;
    e_.u8(0x55);                       // push rbp
    e_.bytes({0x48, 0x89, 0xE5});     // mov rbp, rsp
    int own = slots - params;
    if (own > 0) { e_.bytes({0x48, 0x83, 0xEC});
                   e_.u8(static_cast<uint8_t>(own * 8)); }
  }
  void ret(int) override {
    e_.u8(0x58);                       // pop rax — the Larkin return value
    e_.bytes({0x48, 0x89, 0xEC, 0x5D, 0xC3});  // mov rsp,rbp; pop rbp; ret
  }
  void load_local(int slot) override { load(slot); }
  void store_local(int slot) override { store(slot); }
  void arith(int op) override {
    e_.bytes({0x5B, 0x58});           // pop rbx; pop rax
    switch (op) {
      case 26: e_.bytes({0x48, 0x01, 0xD8}); break;             // add
      case 27: e_.bytes({0x48, 0x29, 0xD8}); break;             // sub
      case 28: e_.bytes({0x48, 0x0F, 0xAF, 0xC3}); break;       // imul
      case 29: e_.bytes({0x48, 0x99, 0x48, 0xF7, 0xFB}); break;// cqo; idiv
      case 30: e_.bytes({0x48, 0x99, 0x48, 0xF7, 0xFB,
                         0x48, 0x89, 0xD0}); break;             // remainder
      case 35: case 36: case 37: case 38: case 39: case 40:
        e_.bytes({0x48, 0x39, 0xD8, 0x0F});                     // cmp rax,rbx
        e_.u8(cc_byte(op)); e_.u8(0xC0);                         // setcc al
        e_.bytes({0x48, 0x0F, 0xB6, 0xC0});                     // movzx rax,al
        break;
      case 41: e_.bytes({0x48, 0x21, 0xD8}); break;
      case 42: e_.bytes({0x48, 0x09, 0xD8}); break;
      case 43: e_.bytes({0x48, 0x31, 0xD8}); break;
      case 44: e_.bytes({0x48, 0x89, 0xD9, 0x48, 0xD3, 0xE0}); break;
      case 45: e_.bytes({0x48, 0x89, 0xD9, 0x48, 0xD3, 0xE8}); break;
      default: bad_ = "arithmetic opcode " + std::to_string(op);
    }
    e_.u8(0x50);                      // push rax
  }
  void unary(int op) override {
    e_.u8(0x58);                      // pop rax
    if (op == 32) e_.bytes({0x48, 0xF7, 0xD8});            // neg rax
    else if (op == 33) e_.bytes({0x48, 0x85, 0xC0, 0x0F,
                                  0x94, 0xC0, 0x48, 0x0F,
                                  0xB6, 0xC0});              // sete al
    else if (op == 34) e_.bytes({0x48, 0xF7, 0xD0});      // not rax
    else bad_ = "unary opcode " + std::to_string(op);
    e_.u8(0x50);                      // push rax
  }
  size_t jump(bool conditional, bool if_true) override {
    if (conditional) {
      e_.bytes({0x58, 0x48, 0x85, 0xC0});       // pop rax; test rax,rax
      e_.u8(0x0F); e_.u8(if_true ? 0x85 : 0x84);
    } else e_.u8(0xE9);
    size_t imm = e_.out.size(); e_.u32(0);
    return imm;
  }
  size_t call_internal(int argc) override {
    e_.u8(0xE8); size_t imm = e_.out.size(); e_.u32(0);
    if (argc > 0) { e_.bytes({0x48, 0x83, 0xC4});
                    e_.u8(static_cast<uint8_t>(argc * 8)); }  // drop args
    e_.u8(0x50);                     // push rax (call result)
    return imm;
  }
  void patch(size_t imm, size_t target) override {
    uint32_t rel = static_cast<uint32_t>(
        static_cast<int64_t>(target) - static_cast<int64_t>(imm + 4));
    for (int i = 0; i < 4; ++i) e_.out[imm + i] =
        static_cast<uint8_t>(rel >> (8 * i));
  }
  // ---- Phase 8: L1 aggregates and globals -------------------------------
  bool set_heap(uint64_t base) override { heap_ = base; return true; }
  bool make_aggregate(int n, int tag) override {
    if (n < 0 || n > 256) return false;
    // Phase 10: every heap block carries a header at element_base-8:
    // meta = (len << 8) | tag. ITER_NEW / SLICE read it; INDEX / FIELD_*
    // keep using the returned element base, so existing semantics are intact.
    int slots = n + 1;
    e_.bytes({0x48, 0xB8}); e_.u64(heap_);             // movabs rax, &bump
    e_.bytes({0x48, 0x8B, 0x18});                      // mov rbx,[rax]
    e_.bytes({0x48, 0x81, 0xC3}); e_.u32(slots * 8);   // add rbx, slots*8
    e_.bytes({0x48, 0x89, 0x18});                      // mov [rax],rbx
    e_.bytes({0x48, 0x81, 0xEB}); e_.u32(slots * 8);   // sub rbx, slots*8
    e_.bytes({0x48, 0xBA}); e_.u64(heap_ + kHeapData); // movabs rdx, data
    e_.bytes({0x48, 0x8D, 0x04, 0x1A});                // lea rax,[rdx+rbx]
    e_.bytes({0x48, 0xC7, 0x00});
    e_.u32(static_cast<uint32_t>((n << 8) | tag));      // mov qword [rax],meta
    e_.bytes({0x48, 0x83, 0xC0, 0x08});                // add rax,8 -> base
    for (int k = n - 1; k >= 0; --k) {
      e_.u8(0x5A);                                     // pop rdx
      e_.bytes({0x48, 0x89, 0x90}); e_.u32(k * 8);    // mov [rax+k*8],rdx
    }
    e_.u8(0x50);                                       // push rax
    return true;
  }
  bool index_get() override {
    e_.bytes({0x59, 0x58});                            // pop rcx; pop rax
    e_.bytes({0x48, 0x8D, 0x04, 0xC8});                // lea rax,[rax+rcx*8]
    e_.bytes({0x48, 0x8B, 0x00, 0x50});                // mov rax,[rax]; push
    return true;
  }
  bool index_set() override {
    e_.bytes({0x5A, 0x59, 0x58});                      // pop rdx; rcx; rax
    e_.bytes({0x48, 0x8D, 0x04, 0xC8});                // lea rax,[rax+rcx*8]
    e_.bytes({0x48, 0x89, 0x10});                      // mov [rax],rdx
    return true;
  }
  bool field_get(int idx) override {
    e_.u8(0x58);                                       // pop rax
    e_.bytes({0x48, 0x8B, 0x80}); e_.u32(idx * 8);     // mov rax,[rax+idx*8]
    e_.u8(0x50);
    return true;
  }
  bool field_set(int idx) override {
    e_.bytes({0x5A, 0x58});                            // pop rdx; pop rax
    e_.bytes({0x48, 0x89, 0x90}); e_.u32(idx * 8);     // mov [rax+idx*8],rdx
    return true;
  }
  bool global_get(int slot) override {
    e_.bytes({0x48, 0xB8}); e_.u64(heap_ + (slot + 1) * 8);
    e_.bytes({0x48, 0x8B, 0x00, 0x50});                // mov rax,[rax]; push
    return true;
  }
  bool global_set(int slot) override {
    e_.u8(0x5A);                                       // pop rdx
    e_.bytes({0x48, 0xB8}); e_.u64(heap_ + (slot + 1) * 8);
    e_.bytes({0x48, 0x89, 0x10});                      // mov [rax],rdx
    return true;
  }

  bool pow_int() override {
    e_.bytes({0x59, 0x58});                             // pop rcx; pop rax
    e_.bytes({0x48, 0x85, 0xC9, 0x79, 0x02, 0x0F, 0x0B});  // jns +2; ud2
    e_.bytes({0x48, 0xC7, 0xC2, 0x01, 0x00, 0x00, 0x00});   // mov rdx,1
    e_.bytes({0x48, 0x85, 0xC9, 0x74, 0x09,             // test/jz
              0x48, 0x0F, 0xAF, 0xD0,                   // imul rdx,rax
              0x48, 0xFF, 0xC9,                         // dec rcx
              0xEB, 0xF2});                              // jmp loop
    e_.bytes({0x48, 0x89, 0xD0, 0x50});                 // mov rax,rdx; push
    return true;
  }
  bool cast_noop(int kind) override {
    // Kinds whose VM semantics are an identity on kernel integers:
    // char_int(3), int_int(4), subtype(6), long_long(9), newtype(12).
    // int_long(8) / long_int(7) are identities inside the AOT 64-bit domain.
    return kind == 3 || kind == 4 || kind == 6 || kind == 7 ||
           kind == 8 || kind == 9 || kind == 12;
  }
  bool unwrap_value() override {
    e_.bytes({0x58, 0x48, 0x85, 0xC0, 0x75, 0x02,
              0x0F, 0x0B, 0x50});   // pop; test; jnz +2; ud2; push
    return true;
  }

  bool addr_local(int slot) override {
    e_.bytes({0x48, 0x8D, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
    e_.u8(0x50);
    return true;
  }
  bool addr_global(int slot) override {
    e_.bytes({0x48, 0xB8}); e_.u64(heap_ + (slot + 1) * 8);
    e_.u8(0x50);
    return true;
  }
  bool load_ptr() override {
    e_.u8(0x58);
    e_.bytes({0x48, 0x8B, 0x00, 0x50});
    return true;
  }
  bool store_ptr() override {
    e_.bytes({0x5A, 0x58, 0x48, 0x89, 0x10});
    return true;
  }
  bool addr_field(int idx) override {
    e_.u8(0x58);
    e_.bytes({0x48, 0x81, 0xC0}); e_.u32(static_cast<uint32_t>(idx * 8));
    e_.u8(0x50);
    return true;
  }

  bool iter_new() override {
    // Iterator block: header + [idx, seq, limit, kind].
    // The sequence header (seq-8) tells us whether it is a range (tag 50)
    // or an aggregate (tag 8/12/14); its len is the default limit.
    e_.u8(0x58);                                        // pop rax -> seq base
    e_.bytes({0x48, 0x8B, 0x58, 0xF8});                // mov rbx,[rax-8] meta
    e_.bytes({0x48, 0x89, 0xD9, 0x80, 0xE1, 0xFF});   // mov rcx,rbx; and cl,0xff
    e_.bytes({0x48, 0xC1, 0xEB, 0x08});                // shr rbx,8 -> len
    e_.bytes({0x49, 0xB8}); e_.u64(heap_);             // movabs r8,&bump
    e_.bytes({0x4D, 0x8B, 0x08});                      // mov r9,[r8]
    e_.bytes({0x49, 0x81, 0xC1}); e_.u32(5 * 8);       // add r9,40
    e_.bytes({0x4D, 0x89, 0x08});                      // mov [r8],r9
    e_.bytes({0x49, 0x81, 0xE9}); e_.u32(5 * 8);       // sub r9,40
    e_.bytes({0x49, 0xBA}); e_.u64(heap_ + kHeapData); // movabs r10,data
    e_.bytes({0x4F, 0x8D, 0x04, 0x0A});                // lea r8,[r10+r9]
    e_.bytes({0x49, 0xC7, 0x00}); e_.u32((4 << 8) | 48);
    e_.bytes({0x49, 0xC7, 0x40, 0x08, 0, 0, 0, 0});   // [r8+8] idx = 0
    e_.bytes({0x49, 0x89, 0x40, 0x10});                // [r8+16] seq
    e_.bytes({0x49, 0x89, 0x58, 0x18});                // [r8+24] limit=len
    e_.bytes({0x49, 0xC7, 0x40, 0x20, 0, 0, 0, 0});   // [r8+32] kind=0
    e_.bytes({0x80, 0xF9, 0x32});                      // cmp cl,50 (range)
    size_t jne = e_.out.size(); e_.u8(0x75); e_.u8(0); // jne agg
    e_.bytes({0x49, 0xC7, 0x40, 0x20, 1, 0, 0, 0});   // kind=1
    e_.bytes({0x48, 0x8B, 0x10});                      // mov rdx,[rax] start
    e_.bytes({0x49, 0x89, 0x50, 0x08});                // idx=start
    e_.bytes({0x48, 0x8B, 0x50, 0x08});                // mov rdx,[rax+8] end
    e_.bytes({0x49, 0x89, 0x50, 0x18});                // limit=end
    e_.out[jne + 1] = static_cast<uint8_t>(e_.out.size() - (jne + 2));
    e_.bytes({0x49, 0x8D, 0x40, 0x08});                // lea rax,[r8+8]
    e_.u8(0x50);                                       // push rax
    return true;
  }
  size_t iter_next() override {
    // VM keeps the iterator on the stack; on exhaustion it is popped and
    // control jumps to the target pc (patched by emit_kernel).
    e_.bytes({0x48, 0x8B, 0x04, 0x24});   // mov rax,[rsp] iter base
    e_.bytes({0x48, 0x8B, 0x08});         // mov rcx,[rax] idx
    e_.bytes({0x48, 0x8B, 0x58, 0x10});   // mov rbx,[rax+16] limit
    e_.bytes({0x48, 0x39, 0xD9});         // cmp rcx,rbx
    size_t jge = e_.out.size(); e_.u8(0x0F); e_.u8(0x8D); e_.u32(0);
    e_.bytes({0x48, 0x8B, 0x50, 0x08});   // mov rdx,[rax+8] seq
    e_.bytes({0x4C, 0x8B, 0x40, 0x18});   // mov r8,[rax+24] kind
    e_.bytes({0x4D, 0x85, 0xC0});         // test r8,r8
    size_t jz = e_.out.size(); e_.u8(0x74); e_.u8(0);  // jz array
    e_.bytes({0x49, 0x89, 0xC8});         // mov r8,rcx (range value = idx)
    size_t j1 = e_.out.size(); e_.u8(0xEB); e_.u8(0);
    e_.out[jz + 1] = static_cast<uint8_t>(e_.out.size() - (jz + 2));
    e_.bytes({0x4C, 0x8D, 0x04, 0xCA});  // lea r8,[rdx+rcx*8]
    e_.bytes({0x4D, 0x8B, 0x00});         // mov r8,[r8]
    e_.out[j1 + 1] = static_cast<uint8_t>(e_.out.size() - (j1 + 2));
    e_.bytes({0x48, 0xFF, 0x00});         // inc qword [rax] idx++
    e_.u8(0x41); e_.u8(0x50);             // push r8
    size_t j2 = e_.out.size(); e_.u8(0xEB); e_.u8(0);
    size_t exhausted = e_.out.size();
    // Patch the earlier jge (rel32) to here.
    uint32_t rel = static_cast<uint32_t>(exhausted - (jge + 6));
    for (int i = 0; i < 4; ++i) e_.out[jge + 2 + i] =
        static_cast<uint8_t>(rel >> (8 * i));
    e_.bytes({0x48, 0x83, 0xC4, 0x08});  // add rsp,8 (pop iterator)
    e_.u8(0xE9); size_t imm = e_.out.size(); e_.u32(0);  // patched to target
    e_.out[j2 + 1] = static_cast<uint8_t>(e_.out.size() - (j2 + 2));
    return imm;
  }
  size_t lazy_get(int slot) override {
    uint64_t flag = heap_ + 0x800 + static_cast<uint64_t>(slot) * 8;
    uint64_t gslot = heap_ + (static_cast<uint64_t>(slot) + 1) * 8;
    e_.bytes({0x48, 0xB8}); e_.u64(flag);          // movabs rax, flag
    e_.bytes({0x48, 0x8B, 0x18});                  // mov rbx,[rax]
    e_.bytes({0x48, 0x85, 0xDB});                  // test rbx,rbx
    size_t jnz = e_.out.size(); e_.u8(0x0F); e_.u8(0x85); e_.u32(0);
    e_.u8(0xE8); size_t imm = e_.out.size(); e_.u32(0);  // call thunk
    e_.u8(0x50);                                    // push rax
    e_.u8(0x5A);                                    // pop rdx
    e_.bytes({0x48, 0xB9}); e_.u64(gslot);         // movabs rcx,gslot
    e_.bytes({0x48, 0x89, 0x11});                  // mov [rcx],rdx
    e_.bytes({0x48, 0xB8}); e_.u64(flag);
    e_.bytes({0x48, 0xC7, 0x00, 0x01, 0, 0, 0});  // mov qword[rax],1
    patch(jnz + 2, e_.out.size());
    e_.bytes({0x48, 0xB8}); e_.u64(gslot);
    e_.bytes({0x48, 0x8B, 0x00, 0x50});           // push qword[gslot]
    return imm;
  }

  bool assert_value() override {
    // AOT has no bilingual runtime trap: a failed assertion halts the image
    // with a nonzero exit, matching the VM's "enforce" mode observable effect.
    e_.u8(0x58);                          // pop rax
    e_.bytes({0x48, 0x85, 0xC0});         // test rax,rax
    size_t jnz = e_.out.size(); e_.u8(0x0F); e_.u8(0x85); e_.u32(0);
    e_.bytes({0xB8, 0x3C, 0, 0, 0, 0xBF, 0x01, 0, 0, 0, 0x0F, 0x05});
    size_t done = e_.out.size();
    uint32_t rel = static_cast<uint32_t>(done - (jnz + 6));
    for (int i = 0; i < 4; ++i) e_.out[jnz + 2 + i] =
        static_cast<uint8_t>(rel >> (8 * i));
    return true;
  }

  // ---- Phase 12: the last opcode layer ---------------------------------
  bool slice_value(int flags) override {
    // Runtime copy loop. Stack (top-first): [end], [start], obj.
    if (flags & 2) e_.bytes({0x41, 0x59});              // pop r9  (end)
    if (flags & 1) e_.bytes({0x41, 0x58});              // pop r8  (start)
    e_.u8(0x58);                                        // pop rax (obj base)
    e_.bytes({0x49, 0x89, 0xC7});                      // mov r15,rax (save obj)
    e_.bytes({0x48, 0x8B, 0x58, 0xF8});                // mov rbx,[rax-8] meta
    e_.bytes({0x48, 0xC1, 0xEB, 0x08});                // shr rbx,8 -> len
    if (!(flags & 2)) e_.bytes({0x49, 0x89, 0xD9});    // mov r9,rbx
    if (!(flags & 1)) e_.bytes({0x4D, 0x31, 0xC0});    // xor r8,r8
    e_.bytes({0x4D, 0x89, 0xCD, 0x4D, 0x29, 0xC5});   // mov r13,r9; sub r13,r8
    // Allocate a fixed 64-slot block (heap is zero-filled, 64 KiB).
    e_.bytes({0x48, 0xBA}); e_.u64(heap_);             // movabs rdx,&bump
    e_.bytes({0x48, 0x8B, 0x32});                      // mov rsi,[rdx]
    e_.bytes({0x48, 0x81, 0xC6}); e_.u32(64 * 8);      // add rsi,512
    e_.bytes({0x48, 0x89, 0x32});                      // mov [rdx],rsi
    e_.bytes({0x48, 0x81, 0xEE}); e_.u32(64 * 8);      // sub rsi,512
    e_.bytes({0x48, 0xBA}); e_.u64(heap_ + kHeapData); // movabs rdx,data
    e_.bytes({0x48, 0x8D, 0x3C, 0x32});                // lea rdi,[rdx+rsi] = header
    // meta = (count<<8)|8
    e_.bytes({0x4C, 0x89, 0xE8, 0x48, 0xC1, 0xE0, 0x08,
              0x48, 0x83, 0xC8, 0x08, 0x48, 0x89, 0x07});
    e_.bytes({0x48, 0x83, 0xC7, 0x08});                // add rdi,8 -> dst base
    e_.bytes({0x4D, 0x31, 0xD2});                      // xor r10,r10 (k)
    size_t loop = e_.out.size();
    e_.bytes({0x4D, 0x39, 0xEA});                      // cmp r10,r13
    e_.u8(0x0F); e_.u8(0x8D); size_t done_j = e_.out.size(); e_.u32(0);
    // rax = obj + (start + k) * 8
    e_.bytes({0x4C, 0x89, 0xC0});                      // mov rax,r8
    e_.bytes({0x4C, 0x01, 0xD0});                      // add rax,r10
    e_.bytes({0x48, 0xC1, 0xE0, 0x03});                // shl rax,3
    e_.bytes({0x4C, 0x01, 0xF8});                      // add rax,r15
    e_.bytes({0x48, 0x8B, 0x00});                      // mov rax,[rax]
    // rbx = dst + k*8
    e_.bytes({0x4C, 0x89, 0xD3});                      // mov rbx,r10
    e_.bytes({0x48, 0xC1, 0xE3, 0x03});                // shl rbx,3
    e_.bytes({0x48, 0x01, 0xFB});                      // add rbx,rdi
    e_.bytes({0x48, 0x89, 0x03});                      // mov [rbx],rax
    e_.bytes({0x49, 0xFF, 0xC2});                      // inc r10
    e_.u8(0xE9); e_.u32(static_cast<uint32_t>(
        static_cast<int64_t>(loop) - static_cast<int64_t>(e_.out.size() + 4)));
    patch(done_j, e_.out.size());
    e_.u8(0x57);                                        // push rdi (new base)
    return true;
  }
  bool make_enum(int n, int tag) override {
    // Like make_aggregate but the header carries the variant tag in bits 24+.
    if (n < 0 || n > 64) return false;
    size_t slots = n + 1;
    e_.bytes({0x48, 0xB8}); e_.u64(heap_);
    e_.bytes({0x48, 0x8B, 0x18});
    e_.bytes({0x48, 0x81, 0xC3}); e_.u32(slots * 8);
    e_.bytes({0x48, 0x89, 0x18});
    e_.bytes({0x48, 0x81, 0xEB}); e_.u32(slots * 8);
    e_.bytes({0x48, 0xBA}); e_.u64(heap_ + kHeapData);
    e_.bytes({0x48, 0x8D, 0x04, 0x1A});                // lea rax,header
    // meta = (tag<<24)|(n<<8)|17
    uint64_t meta = (static_cast<uint64_t>(static_cast<uint8_t>(tag)) << 24) |
                    (static_cast<uint64_t>(n) << 8) | 17;
    e_.bytes({0x48, 0xB9}); e_.u64(meta);              // movabs rcx,meta
    e_.bytes({0x48, 0x89, 0x08});                      // mov [rax],rcx
    e_.bytes({0x48, 0x83, 0xC0, 0x08});                // add rax,8
    for (int k = n - 1; k >= 0; --k) {
      e_.u8(0x5A); e_.bytes({0x48, 0x89, 0x90}); e_.u32(k * 8);
    }
    e_.u8(0x50);
    return true;
  }
  bool enum_tag() override {
    e_.u8(0x58);                                        // pop rax (base)
    e_.bytes({0x48, 0x8B, 0x58, 0xF8});                // mov rbx,[rax-8]
    e_.bytes({0x48, 0xC1, 0xEB, 0x18});                // shr rbx,24 -> vtag
    e_.bytes({0x48, 0x89, 0xD8, 0x50});                // mov rax,rbx; push
    return true;
  }
  bool enum_get(int idx) override { return field_get(idx); }
  bool call_value(int argc, int captures) override {
    // Indirect call; the callable is argc slots below the top.
    e_.bytes({0x48, 0x8B, 0x84, 0x24});
    e_.u32(argc * 8);                                  // mov rax,[rsp+argc*8]
    if (captures == 0) {
      e_.bytes({0xFF, 0xD0});                          // call rax
      e_.bytes({0x48, 0x83, 0xC4});
      e_.u8(static_cast<uint8_t>((argc + 1) * 8));
      e_.u8(0x50);
      return true;
    }
    // Closure: bake captured values into the argument block.
    e_.bytes({0x4C, 0x8B, 0x18});                      // mov r11,[rax] = fn addr
    e_.bytes({0x48, 0x83, 0xEC});
    e_.u8(static_cast<uint8_t>(captures * 8));         // sub rsp,cap*8
    for (int k = 0; k < argc; ++k) {
      e_.bytes({0x4C, 0x8B, 0xBC, 0x24}); e_.u32((captures + k) * 8);
      e_.bytes({0x4C, 0x89, 0xBC, 0x24}); e_.u32(k * 8);
    }
    for (int j = 0; j < captures; ++j) {
      e_.bytes({0x4C, 0x8B, 0xB8}); e_.u32((j + 1) * 8);
      e_.bytes({0x4C, 0x89, 0xBC, 0x24}); e_.u32((argc + j) * 8);
    }
    e_.bytes({0x41, 0xFF, 0xD3});                      // call r11
    e_.bytes({0x48, 0x83, 0xC4});
    e_.u8(static_cast<uint8_t>((argc + captures) * 8));
    e_.u8(0x50);
    return true;
  }
  bool new_class(int capacity) override {
    if (capacity < 0 || capacity > 64) return false;
    size_t slots = capacity + 1;
    e_.bytes({0x48, 0xB8}); e_.u64(heap_);
    e_.bytes({0x48, 0x8B, 0x18});
    e_.bytes({0x48, 0x81, 0xC3}); e_.u32(slots * 8);
    e_.bytes({0x48, 0x89, 0x18});
    e_.bytes({0x48, 0x81, 0xEB}); e_.u32(slots * 8);
    e_.bytes({0x48, 0xBA}); e_.u64(heap_ + kHeapData);
    e_.bytes({0x48, 0x8D, 0x04, 0x1A});
    e_.bytes({0x48, 0xB9});
    e_.u64((static_cast<uint64_t>(capacity) << 8) | 59);
    e_.bytes({0x48, 0x89, 0x08});
    e_.bytes({0x48, 0x83, 0xC0, 0x08});
    e_.bytes({0x48, 0x31, 0xC9});
    for (int k = 0; k < capacity; ++k) {
      e_.bytes({0x48, 0x89, 0x88}); e_.u32(k * 8);     // mov [rax+k*8],rcx (nil)
    }
    e_.u8(0x50);
    return true;
  }
  size_t call_method(int argc) override { return call_internal(argc + 1); }
  size_t raise_error() override { return jump(false, false); }
  bool error_kind() override { return field_get(0); }
  bool error_code() override { return field_get(1); }
  bool error_field(const std::string& name) override {
    if (name == "kind") return field_get(0);
    if (name == "code") return field_get(1);
    if (name == "message") return field_get(2);
    return false;
  }
  bool type_is(bool answer) override {
    e_.bytes({0x48, 0xB8}); e_.u64(answer ? 1 : 0);
    e_.u8(0x50);
    return true;
  }
  bool safe_cast(bool keep) override {
    if (!keep) { e_.bytes({0x48, 0x83, 0xC4, 0x08});
                 e_.bytes({0x48, 0x31, 0xC0, 0x50}); }
    return true;
  }
  size_t make_closure(int argc) override {
    // Closure block: header + [fn address, captures...]. The fn address is
    // patched by emit_kernel through the returned rel32 immediate slot.
    size_t slots = argc + 2;
    e_.bytes({0x48, 0xB8}); e_.u64(heap_);
    e_.bytes({0x48, 0x8B, 0x18});
    e_.bytes({0x48, 0x81, 0xC3}); e_.u32(slots * 8);
    e_.bytes({0x48, 0x89, 0x18});
    e_.bytes({0x48, 0x81, 0xEB}); e_.u32(slots * 8);
    e_.bytes({0x48, 0xBA}); e_.u64(heap_ + kHeapData);
    e_.bytes({0x48, 0x8D, 0x04, 0x1A});
    e_.bytes({0x48, 0xB9}); e_.u64((static_cast<uint64_t>(argc + 1) << 8) | 81);
    e_.bytes({0x48, 0x89, 0x08});
    e_.bytes({0x48, 0x83, 0xC0, 0x08});                // rax = base
    // Leave a zero qword for the function address; patch fills it with the
    // absolute address of the lifted function.
    e_.bytes({0x48, 0xB9}); e_.u64(0);
    size_t imm = e_.out.size() - 8;
    e_.bytes({0x48, 0x89, 0x08});
    for (int k = argc - 1; k >= 0; --k) {
      e_.u8(0x5A);
      e_.bytes({0x48, 0x89, 0x90}); e_.u32((k + 1) * 8);
    }
    e_.u8(0x50);
    return imm;
  }

  size_t push_fn_address() override {
    e_.bytes({0x48, 0xB8}); e_.u64(0);            // movabs rax, patched addr
    size_t imm = e_.out.size() - 8;
    e_.u8(0x50);
    return imm;
  }
  void patch_absolute(size_t off, uint64_t addr) override {
    for (int i = 0; i < 8; ++i) e_.out[off + i] =
        static_cast<uint8_t>(addr >> (8 * i));
  }

  const std::string& bad() const { return bad_; }

 public:
  static uint8_t cc_byte_public(int op) { return cc_byte(op); }

 protected:
  static uint8_t cc_byte(int op) {
    switch (op) { case 35: return 0x94; case 36: return 0x95;
                  case 37: return 0x9C; case 38: return 0x9E;
                  case 39: return 0x9F; default: return 0x9D; }
  }
  int params_ = 0;
  uint64_t heap_ = 0;
  std::string bad_;
  int64_t disp(int slot) const {
    if (slot < params_) return 16 + 8 * (params_ - 1 - slot);
    return -8 * (slot - params_ + 1);
  }
  void load(int slot) {
    e_.bytes({0x48, 0x8B, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
    e_.u8(0x50);
  }
  void store(int slot) {
    e_.u8(0x58);
    e_.bytes({0x48, 0x89, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
  }
};

// The bare-metal i386 twin: identical structure, 32-bit registers and 4-byte
// slots, COM1 output inherited from BareAmd64Backend.
class KernelBareAmd64Backend : public BareAmd64Backend {
 public:
  explicit KernelBareAmd64Backend(Emitter& e) : BareAmd64Backend(e) {}
  bool kernel() const override { return true; }

  void prologue(int params, int slots) override {
    params_ = params;
    e_.u8(0x55);                       // push ebp
    e_.bytes({0x89, 0xE5});           // mov ebp, esp
    int own = slots - params;
    if (own > 0) { e_.bytes({0x83, 0xEC});
                   e_.u8(static_cast<uint8_t>(own * 4)); }
  }
  void ret(int) override {
    e_.u8(0x58);                       // pop eax
    e_.bytes({0x89, 0xEC, 0x5D, 0xC3}); // mov esp,ebp; pop ebp; ret
  }
  void load_local(int slot) override {
    e_.bytes({0x8B, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
    e_.u8(0x50);
  }
  void store_local(int slot) override {
    e_.u8(0x58);
    e_.bytes({0x89, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
  }
  void arith(int op) override {
    e_.bytes({0x5B, 0x58});           // pop ebx; pop eax
    switch (op) {
      case 26: e_.bytes({0x01, 0xD8}); break;
      case 27: e_.bytes({0x29, 0xD8}); break;
      case 28: e_.bytes({0x0F, 0xAF, 0xC3}); break;
      case 29: e_.bytes({0x99, 0xF7, 0xFB}); break;
      case 30: e_.bytes({0x99, 0xF7, 0xFB, 0x89, 0xD0}); break;
      case 35: case 36: case 37: case 38: case 39: case 40:
        e_.bytes({0x39, 0xD8, 0x0F});
        e_.u8(KernelAmd64Backend::cc_byte_public(op)); e_.u8(0xC0);
        e_.bytes({0x0F, 0xB6, 0xC0});
        break;
      case 41: e_.bytes({0x21, 0xD8}); break;
      case 42: e_.bytes({0x09, 0xD8}); break;
      case 43: e_.bytes({0x31, 0xD8}); break;
      case 44: e_.bytes({0x89, 0xD9, 0xD3, 0xE0}); break;
      case 45: e_.bytes({0x89, 0xD9, 0xD3, 0xE8}); break;
      default: bad_ = "arithmetic opcode " + std::to_string(op);
    }
    e_.u8(0x50);
  }
  void unary(int op) override {
    e_.u8(0x58);                      // pop eax
    if (op == 32) e_.bytes({0xF7, 0xD8});                  // neg eax
    else if (op == 33) e_.bytes({0x85, 0xC0, 0x0F, 0x94,
                                  0xC0, 0x0F, 0xB6, 0xC0});
    else if (op == 34) e_.bytes({0xF7, 0xD0});            // not eax
    else bad_ = "unary opcode " + std::to_string(op);
    e_.u8(0x50);
  }
  size_t jump(bool conditional, bool if_true) override {
    if (conditional) {
      e_.bytes({0x58, 0x85, 0xC0});
      e_.u8(0x0F); e_.u8(if_true ? 0x85 : 0x84);
    } else e_.u8(0xE9);
    size_t imm = e_.out.size(); e_.u32(0);
    return imm;
  }
  size_t call_internal(int argc) override {
    e_.u8(0xE8); size_t imm = e_.out.size(); e_.u32(0);
    if (argc > 0) { e_.bytes({0x83, 0xC4});
                    e_.u8(static_cast<uint8_t>(argc * 4)); }  // drop args
    e_.u8(0x50);
    return imm;
  }
  void patch(size_t imm, size_t target) override {
    uint32_t rel = static_cast<uint32_t>(
        static_cast<int64_t>(target) - static_cast<int64_t>(imm + 4));
    for (int i = 0; i < 4; ++i) e_.out[imm + i] =
        static_cast<uint8_t>(rel >> (8 * i));
  }
  // ---- osdev/<arch> mm components (pmm / vmm / mmu) --------------------
  // Metadata lives in the R/W zero-filled heap region, far enough from the
  // bump allocator (kHeapData = 0x1000) that a small kernel never collides.
  // pmm_next: next free 4 KiB physical frame; pgdir: a 1024-entry page
  // directory using 4 MiB pages (CR4.PSE), identity-mapping 0..4 GiB.
  bool osdev_pmm_alloc() override {
    uint32_t next = static_cast<uint32_t>(heap_ + 0xF000);
    e_.u8(0xA1); e_.u32(next);        // mov eax, [pmm_next]
    e_.bytes({0x89, 0xC3});           // mov ebx, eax
    e_.bytes({0x81, 0xC3}); e_.u32(4096);   // add ebx, 4096
    e_.u8(0xA3); e_.u32(next);        // mov [pmm_next], ebx
    e_.u8(0x50);                      // push eax — the allocated frame
    return true;
  }
  bool osdev_vmm_map() override {
    uint32_t pgdir = static_cast<uint32_t>(heap_ + 0xF400);
    e_.u8(0x58);                      // pop eax — pa (second argument)
    e_.u8(0x5A);                      // pop edx — va (first argument)
    e_.bytes({0x89, 0xD3});           // mov ebx, edx
    e_.bytes({0xC1, 0xEB, 0x16});     // shr ebx, 22  -> PDE index
    e_.bytes({0xC1, 0xE3, 0x02});     // shl ebx, 2   -> byte offset
    e_.bytes({0x81, 0xC3}); e_.u32(pgdir);  // add ebx, pgdir
    e_.bytes({0x0D, 0x83, 0x00, 0x00, 0x00}); // or eax, 0x83 (P|RW|PS)
    e_.bytes({0x89, 0x03});           // mov [ebx], eax — real PDE write
    return true;
  }
  bool osdev_mmu_init() override {
    uint32_t pgdir = static_cast<uint32_t>(heap_ + 0xF400);
    e_.u8(0xB8); e_.u32(pgdir);
    e_.bytes({0x0F, 0x22, 0xD8});     // mov cr3, eax
    e_.bytes({0x0F, 0x20, 0xE0});     // mov eax, cr4
    e_.bytes({0x0D, 0x10, 0x00, 0x00, 0x00}); // or eax, CR4.PSE
    e_.bytes({0x0F, 0x22, 0xE0});     // mov cr4, eax
    e_.bytes({0x0F, 0x20, 0xC0});     // mov eax, cr0
    e_.bytes({0x0D, 0x00, 0x00, 0x00, 0x80}); // or eax, CR0.PG
    e_.bytes({0x0F, 0x22, 0xC0});     // mov cr0, eax — paging on
    e_.bytes({0xEB, 0x00});           // jmp . — flush the prefetch queue
    return true;
  }

  // ---- Phase 8: L1 aggregates and globals (32-bit twin) -----------------
  bool set_heap(uint64_t base) override { heap_ = base; return true; }
  bool make_aggregate(int n, int tag) override {
    if (n < 0 || n > 256) return false;
    int slots = n + 1;                                  // header + payload
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_));  // mov eax,&bump
    e_.bytes({0x8B, 0x18});                             // mov ebx,[eax]
    e_.bytes({0x81, 0xC3}); e_.u32(slots * 4);          // add ebx, slots*4
    e_.bytes({0x89, 0x18});                             // mov [eax],ebx
    e_.bytes({0x81, 0xEB}); e_.u32(slots * 4);          // sub ebx, slots*4
    e_.u8(0xBA); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x8D, 0x04, 0x1A});                       // lea eax,[edx+ebx]
    e_.bytes({0xC7, 0x00}); e_.u32(static_cast<uint32_t>((n << 8) | tag));
    e_.bytes({0x83, 0xC0, 0x04});                       // add eax,4 -> base
    for (int k = n - 1; k >= 0; --k) {
      e_.u8(0x5A);                                      // pop edx
      e_.bytes({0x89, 0x90}); e_.u32(k * 4);           // mov [eax+k*4],edx
    }
    e_.u8(0x50);
    return true;
  }
  bool index_get() override {
    e_.bytes({0x59, 0x58});
    e_.bytes({0x8D, 0x04, 0x88});                       // lea eax,[eax+ecx*4]
    e_.bytes({0x8B, 0x00, 0x50});
    return true;
  }
  bool index_set() override {
    e_.bytes({0x5A, 0x59, 0x58});
    e_.bytes({0x8D, 0x04, 0x88});
    e_.bytes({0x89, 0x10});
    return true;
  }
  bool field_get(int idx) override {
    e_.u8(0x58);
    e_.bytes({0x8B, 0x80}); e_.u32(idx * 4);
    e_.u8(0x50);
    return true;
  }
  bool field_set(int idx) override {
    e_.bytes({0x5A, 0x58});
    e_.bytes({0x89, 0x90}); e_.u32(idx * 4);
    return true;
  }
  bool global_get(int slot) override {
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_ + (slot + 1) * 4));
    e_.bytes({0x8B, 0x00, 0x50});
    return true;
  }
  bool global_set(int slot) override {
    e_.u8(0x5A);
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_ + (slot + 1) * 4));
    e_.bytes({0x89, 0x10});
    return true;
  }

  bool pow_int() override {
    e_.bytes({0x59, 0x58});
    e_.bytes({0x85, 0xC9, 0x79, 0x02, 0x0F, 0x0B});
    e_.bytes({0xBA, 0x01, 0x00, 0x00, 0x00});
    e_.bytes({0x85, 0xC9, 0x74, 0x06,
              0x0F, 0xAF, 0xD0,
              0x49,
              0xEB, 0xF6});
    e_.bytes({0x89, 0xD0, 0x50});
    return true;
  }
  bool cast_noop(int kind) override {
    // int_long(8) / long_int(7) are identities inside the AOT 64-bit domain.
    return kind == 3 || kind == 4 || kind == 6 || kind == 7 ||
           kind == 8 || kind == 9 || kind == 12;
  }
  bool unwrap_value() override {
    e_.bytes({0x58, 0x85, 0xC0, 0x75, 0x02, 0x0F, 0x0B, 0x50});
    return true;
  }

  bool addr_local(int slot) override {
    e_.bytes({0x8D, 0x85}); e_.u32(static_cast<uint32_t>(disp(slot)));
    e_.u8(0x50);
    return true;
  }
  bool addr_global(int slot) override {
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_ + (slot + 1) * 4));
    e_.u8(0x50);
    return true;
  }
  bool load_ptr() override {
    e_.u8(0x58);
    e_.bytes({0x8B, 0x00, 0x50});
    return true;
  }
  bool store_ptr() override {
    e_.bytes({0x5A, 0x58, 0x89, 0x10});
    return true;
  }
  bool addr_field(int idx) override {
    e_.u8(0x58);
    e_.bytes({0x81, 0xC0}); e_.u32(static_cast<uint32_t>(idx * 4));
    e_.u8(0x50);
    return true;
  }

  bool iter_new() override {
    e_.u8(0x58);                                        // pop eax -> seq base
    e_.bytes({0x8B, 0x58, 0xFC});                      // mov ebx,[eax-4] meta
    e_.bytes({0x89, 0xD9, 0x80, 0xE1, 0xFF});         // mov ecx,ebx; and cl,0xff
    e_.bytes({0xC1, 0xEB, 0x08});                      // shr ebx,8 -> len
    e_.u8(0xBE); e_.u32(static_cast<uint32_t>(heap_)); // mov esi,&bump
    e_.bytes({0x8B, 0x3E});                            // mov edi,[esi]
    e_.bytes({0x81, 0xC7}); e_.u32(5 * 4);             // add edi,20
    e_.bytes({0x89, 0x3E});                            // mov [esi],edi
    e_.bytes({0x81, 0xEF}); e_.u32(5 * 4);             // sub edi,20
    e_.u8(0xBA); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x8D, 0x34, 0x3A});                      // lea esi,[edx+edi]
    e_.bytes({0xC7, 0x06}); e_.u32((4 << 8) | 48);     // header
    e_.bytes({0xC7, 0x46, 0x04, 0, 0, 0, 0});         // idx=0
    e_.bytes({0x89, 0x46, 0x08});                      // seq
    e_.bytes({0x89, 0x5E, 0x0C});                      // limit=len
    e_.bytes({0xC7, 0x46, 0x10, 0, 0, 0, 0});         // kind=0
    e_.bytes({0x80, 0xF9, 0x32});                      // cmp cl,50
    size_t jne = e_.out.size(); e_.u8(0x75); e_.u8(0);
    e_.bytes({0xC7, 0x46, 0x10, 1, 0, 0, 0});         // kind=1
    e_.bytes({0x8B, 0x10});                            // mov edx,[eax] start
    e_.bytes({0x89, 0x56, 0x04});                      // idx=start
    e_.bytes({0x8B, 0x50, 0x04});                      // mov edx,[eax+4] end
    e_.bytes({0x89, 0x56, 0x0C});                      // limit=end
    e_.out[jne + 1] = static_cast<uint8_t>(e_.out.size() - (jne + 2));
    e_.bytes({0x8D, 0x46, 0x04});                      // lea eax,[esi+4]
    e_.u8(0x50);
    return true;
  }
  size_t iter_next() override {
    e_.bytes({0x8B, 0x04, 0x24});         // mov eax,[esp]
    e_.bytes({0x8B, 0x08});               // mov ecx,[eax] idx
    e_.bytes({0x8B, 0x58, 0x08});         // mov ebx,[eax+8] limit
    e_.bytes({0x39, 0xD9});               // cmp ecx,ebx
    size_t jge = e_.out.size(); e_.u8(0x0F); e_.u8(0x8D); e_.u32(0);
    e_.bytes({0x8B, 0x50, 0x04});         // mov edx,[eax+4] seq
    e_.bytes({0x8B, 0x70, 0x0C});         // mov esi,[eax+12] kind
    e_.bytes({0x85, 0xF6});               // test esi,esi
    size_t jz = e_.out.size(); e_.u8(0x74); e_.u8(0);
    e_.bytes({0x89, 0xCE});               // mov esi,ecx
    size_t j1 = e_.out.size(); e_.u8(0xEB); e_.u8(0);
    e_.out[jz + 1] = static_cast<uint8_t>(e_.out.size() - (jz + 2));
    e_.bytes({0x8D, 0x34, 0x8A});         // lea esi,[edx+ecx*4]
    e_.bytes({0x8B, 0x36});               // mov esi,[esi]
    e_.out[j1 + 1] = static_cast<uint8_t>(e_.out.size() - (j1 + 2));
    e_.bytes({0xFF, 0x00});               // inc dword [eax]
    e_.u8(0x56);                          // push esi
    size_t j2 = e_.out.size(); e_.u8(0xEB); e_.u8(0);
    size_t exhausted = e_.out.size();
    uint32_t rel = static_cast<uint32_t>(exhausted - (jge + 6));
    for (int i = 0; i < 4; ++i) e_.out[jge + 2 + i] =
        static_cast<uint8_t>(rel >> (8 * i));
    e_.bytes({0x83, 0xC4, 0x04});         // add esp,4
    e_.u8(0xE9); size_t imm = e_.out.size(); e_.u32(0);
    e_.out[j2 + 1] = static_cast<uint8_t>(e_.out.size() - (j2 + 2));
    return imm;
  }
  size_t lazy_get(int slot) override {
    uint32_t flag = static_cast<uint32_t>(heap_ + 0x800 + slot * 4);
    uint32_t gslot = static_cast<uint32_t>(heap_ + (slot + 1) * 4);
    e_.u8(0xB8); e_.u32(flag);                     // mov eax,flag
    e_.bytes({0x8B, 0x18});                        // mov ebx,[eax]
    e_.bytes({0x85, 0xDB});                        // test ebx,ebx
    size_t jnz = e_.out.size(); e_.u8(0x0F); e_.u8(0x85); e_.u32(0);
    e_.u8(0xE8); size_t imm = e_.out.size(); e_.u32(0);
    e_.u8(0x50);                                   // push eax
    e_.u8(0x5A);                                   // pop edx
    e_.u8(0xB9); e_.u32(gslot);                    // mov ecx,gslot
    e_.bytes({0x89, 0x11});                        // mov [ecx],edx
    e_.u8(0xB8); e_.u32(flag);
    e_.bytes({0xC7, 0x00, 0x01, 0, 0, 0});        // mov dword[eax],1
    patch(jnz + 2, e_.out.size());
    e_.u8(0xB8); e_.u32(gslot);
    e_.bytes({0x8B, 0x00, 0x50});                  // push dword[gslot]
    return imm;
  }

  bool assert_value() override {
    e_.u8(0x58);
    e_.bytes({0x85, 0xC0});
    size_t jnz = e_.out.size(); e_.u8(0x0F); e_.u8(0x85); e_.u32(0);
    // COM1 polling is inherited from the bare backend; a failed assert
    // halts the image instead (cli;hlt;jmp .).
    e_.bytes({0xFA, 0xF4, 0xEB, 0xFE});
    size_t done = e_.out.size();
    uint32_t rel = static_cast<uint32_t>(done - (jnz + 6));
    for (int i = 0; i < 4; ++i) e_.out[jnz + 2 + i] =
        static_cast<uint8_t>(rel >> (8 * i));
    return true;
  }

  // ---- Phase 12: the last opcode layer (32-bit twin) -------------------
  static constexpr uint32_t kScratch = 0x900;     // heap scratch for SLICE
  bool slice_value(int flags) override {
    if (flags & 2) e_.u8(0x5E);                   // pop esi (end)
    if (flags & 1) e_.u8(0x5F);                   // pop edi (start)
    e_.u8(0x58);                                  // pop eax (obj base)
    e_.u8(0xA3); e_.u32(static_cast<uint32_t>(heap_ + kScratch));
    e_.bytes({0x8B, 0x40, 0xFC});                // mov eax,[eax-4] meta
    e_.bytes({0xC1, 0xE8, 0x08});                // shr eax,8 -> len
    if (!(flags & 2)) e_.bytes({0x89, 0xC6});   // mov esi,eax
    if (!(flags & 1)) e_.bytes({0x31, 0xFF});   // xor edi,edi
    e_.bytes({0x89, 0xF1, 0x29, 0xF9});         // mov ecx,esi; sub ecx,edi
    e_.bytes({0x8B, 0x15}); e_.u32(static_cast<uint32_t>(heap_));
    e_.bytes({0x81, 0xC2}); e_.u32(256);        // add edx,64*4
    e_.bytes({0x89, 0x15}); e_.u32(static_cast<uint32_t>(heap_));
    e_.bytes({0x81, 0xEA}); e_.u32(256);        // edx = old bump
    e_.bytes({0x81, 0xC2}); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x89, 0xD0});                     // eax = header
    e_.bytes({0x89, 0xCB, 0xC1, 0xE3, 0x08, 0x83, 0xCB, 0x08});
    e_.bytes({0x89, 0x18});                     // mov [eax],ebx = meta
    e_.bytes({0x83, 0xC0, 0x04});               // add eax,4 -> dst base
    e_.bytes({0x31, 0xDB});                     // xor ebx,ebx (k)
    size_t loop = e_.out.size();
    e_.bytes({0x39, 0xCB});                     // cmp ebx,ecx
    e_.u8(0x0F); e_.u8(0x8D); size_t done_j = e_.out.size(); e_.u32(0);
    e_.bytes({0x8B, 0x15}); e_.u32(static_cast<uint32_t>(heap_ + kScratch));
    e_.bytes({0x8D, 0x14, 0xBA});               // lea edx,[edx+edi*4]
    e_.bytes({0x8D, 0x14, 0x9A});               // lea edx,[edx+ebx*4]
    e_.bytes({0x8B, 0x12});                     // mov edx,[edx]
    e_.bytes({0x8D, 0x34, 0x98});               // lea esi,[eax+ebx*4]
    e_.bytes({0x89, 0x16});                     // mov [esi],edx
    e_.u8(0x43);                                // inc ebx
    e_.u8(0xE9); e_.u32(static_cast<uint32_t>(
        static_cast<int64_t>(loop) - static_cast<int64_t>(e_.out.size() + 4)));
    patch(done_j, e_.out.size());
    e_.u8(0x50);                                // push eax
    return true;
  }
  bool make_enum(int n, int tag) override {
    if (n < 0 || n > 64) return false;
    size_t slots = n + 1;
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_));
    e_.bytes({0x8B, 0x18});
    e_.bytes({0x81, 0xC3}); e_.u32(slots * 4);
    e_.bytes({0x89, 0x18});
    e_.bytes({0x81, 0xEB}); e_.u32(slots * 4);
    e_.u8(0xBA); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x8D, 0x04, 0x1A});               // lea eax,header
    uint32_t meta = (static_cast<uint32_t>(static_cast<uint8_t>(tag)) << 24) |
                    (static_cast<uint32_t>(n) << 8) | 17;
    e_.u8(0xB9); e_.u32(meta);
    e_.bytes({0x89, 0x08});
    e_.bytes({0x83, 0xC0, 0x04});
    for (int k = n - 1; k >= 0; --k) {
      e_.u8(0x5A); e_.bytes({0x89, 0x90}); e_.u32(k * 4);
    }
    e_.u8(0x50);
    return true;
  }
  bool enum_tag() override {
    e_.u8(0x58);
    e_.bytes({0x8B, 0x58, 0xFC});               // mov ebx,[eax-4]
    e_.bytes({0xC1, 0xEB, 0x18});               // shr ebx,24
    e_.bytes({0x89, 0xD8, 0x50});
    return true;
  }
  bool enum_get(int idx) override { return field_get(idx); }
  bool call_value(int argc, int captures) override {
    e_.bytes({0x8B, 0x84, 0x24}); e_.u32(argc * 4);  // mov eax,[esp+argc*4]
    if (captures == 0) {
      e_.bytes({0xFF, 0xD0});                   // call eax
      e_.bytes({0x83, 0xC4}); e_.u8(static_cast<uint8_t>((argc + 1) * 4));
      e_.u8(0x50);
      return true;
    }
    e_.bytes({0x8B, 0x30});                    // mov esi,[eax] = fn addr
    e_.bytes({0x83, 0xEC}); e_.u8(static_cast<uint8_t>(captures * 4));
    for (int k = 0; k < argc; ++k) {
      e_.bytes({0x8B, 0xBC, 0x24}); e_.u32((captures + k) * 4);
      e_.bytes({0x89, 0xBC, 0x24}); e_.u32(k * 4);
    }
    for (int j = 0; j < captures; ++j) {
      e_.bytes({0x8B, 0xB8}); e_.u32((j + 1) * 4);
      e_.bytes({0x89, 0xBC, 0x24}); e_.u32((argc + j) * 4);
    }
    e_.bytes({0xFF, 0xD6});                    // call esi
    e_.bytes({0x83, 0xC4}); e_.u8(static_cast<uint8_t>((argc + captures) * 4));
    e_.u8(0x50);
    return true;
  }
  bool new_class(int capacity) override {
    if (capacity < 0 || capacity > 64) return false;
    size_t slots = capacity + 1;
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_));
    e_.bytes({0x8B, 0x18});
    e_.bytes({0x81, 0xC3}); e_.u32(slots * 4);
    e_.bytes({0x89, 0x18});
    e_.bytes({0x81, 0xEB}); e_.u32(slots * 4);
    e_.u8(0xBA); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x8D, 0x04, 0x1A});
    e_.u8(0xB9); e_.u32((static_cast<uint32_t>(capacity) << 8) | 59);
    e_.bytes({0x89, 0x08});
    e_.bytes({0x83, 0xC0, 0x04});
    e_.bytes({0x31, 0xC9});
    for (int k = 0; k < capacity; ++k) {
      e_.bytes({0x89, 0x88}); e_.u32(k * 4);
    }
    e_.u8(0x50);
    return true;
  }
  size_t call_method(int argc) override { return call_internal(argc + 1); }
  size_t raise_error() override { return jump(false, false); }
  bool error_kind() override { return field_get(0); }
  bool error_code() override { return field_get(1); }
  bool error_field(const std::string& name) override {
    if (name == "kind") return field_get(0);
    if (name == "code") return field_get(1);
    if (name == "message") return field_get(2);
    return false;
  }
  bool type_is(bool answer) override {
    e_.u8(0xB8); e_.u32(answer ? 1 : 0); e_.u8(0x50);
    return true;
  }
  bool safe_cast(bool keep) override {
    if (!keep) { e_.bytes({0x83, 0xC4, 0x04, 0x31, 0xC0, 0x50}); }
    return true;
  }
  size_t make_closure(int argc) override {
    size_t slots = argc + 2;
    e_.u8(0xB8); e_.u32(static_cast<uint32_t>(heap_));
    e_.bytes({0x8B, 0x18});
    e_.bytes({0x81, 0xC3}); e_.u32(slots * 4);
    e_.bytes({0x89, 0x18});
    e_.bytes({0x81, 0xEB}); e_.u32(slots * 4);
    e_.u8(0xBA); e_.u32(static_cast<uint32_t>(heap_ + kHeapData));
    e_.bytes({0x8D, 0x04, 0x1A});
    e_.u8(0xB9); e_.u32((static_cast<uint32_t>(argc + 1) << 8) | 81);
    e_.bytes({0x89, 0x08});
    e_.bytes({0x83, 0xC0, 0x04});
    e_.u8(0xB9); e_.u32(0);                     // fn address slot (patched)
    size_t imm = e_.out.size() - 4;
    e_.bytes({0x89, 0x08});
    for (int k = argc - 1; k >= 0; --k) {
      e_.u8(0x5A); e_.bytes({0x89, 0x90}); e_.u32((k + 1) * 4);
    }
    e_.u8(0x50);
    return imm;
  }

  size_t push_fn_address() override {
    e_.u8(0xB8); e_.u32(0);                        // mov eax, patched addr
    size_t imm = e_.out.size() - 4;
    e_.u8(0x50);
    return imm;
  }
  void patch_absolute(size_t off, uint64_t addr) override {
    for (int i = 0; i < 4; ++i) e_.out[off + i] =
        static_cast<uint8_t>(addr >> (8 * i));
  }

  const std::string& bad() const { return bad_; }

 private:
  int params_ = 0;
  uint64_t heap_ = 0;
  std::string bad_;
  int64_t disp(int slot) const {
    if (slot < params_) return 8 + 4 * (params_ - 1 - slot);
    return -4 * (slot - params_ + 1);
  }
};

struct ConstEntry;   // defined in the JSON helpers section below

// --- Phase 5: relocatable x86-64 object for C/C++ interop -----------------
// The system linker resolves `.rodata` references and `extern "C" fn`
// symbols; this backend only records where those relocations belong.
struct Reloc {
  size_t offset = 0;      // offset inside .text
  std::string sym;        // ".rodata" section symbol, or an extern C name
  uint32_t type = 0;      // R_X86_64_64 / R_X86_64_PLT32
  int64_t addend = 0;
};

class ObjBackend : public Amd64Backend {
 public:
  explicit ObjBackend(Emitter& e, std::vector<Reloc>& relocs,
                      const std::vector<ConstEntry>& consts,
                      uint64_t newline_offset)
      : Amd64Backend(e), relocs_(relocs), consts_(consts),
        newline_offset_(newline_offset), bad_() {}

  const std::string& bad() const { return bad_; }

  void push_addr(uint64_t a) override {
    e_.bytes({0x48, 0xB8});
    size_t imm = e_.out.size();
    e_.u64(a);
    e_.u8(0x50);                                  // movabs rax, a; push rax
    size_t off = rodata_offset(a);
    if (off == static_cast<size_t>(-1)) { bad_ = "unresolved rodata address"; return; }
    relocs_.push_back({imm, ".rodata", 1 /* R_X86_64_64 */,
                       static_cast<int64_t>(off)});
  }
  void push_num(int64_t v) override {
    e_.bytes({0x48, 0xB8}); e_.u64(static_cast<uint64_t>(v)); e_.u8(0x50);
  }
  void call_extern(const std::string& name, int argc) override {
    // SysV AMD64: rdi, rsi, rdx, rcx for the first four integer arguments.
    static const uint8_t kArgRegs[] = {0x5F, 0x5E, 0x5A, 0x59};
    if (argc > 4) { bad_ = "extern call with more than 4 arguments"; return; }
    // The virtual stack holds [arg1, ..., argN]; the top is argN, which goes
    // into reg[N-1]. Pop in reverse register order.
    for (int i = argc - 1; i >= 0; --i) e_.u8(kArgRegs[i]);
    // On entry rsp == 8 (mod 16) because of the call's return address. The
    // argument pops restore that state; align to 0 before the nested call.
    e_.bytes({0x48, 0x83, 0xEC, 0x08});           // sub rsp, 8
    e_.u8(0xE8);
    size_t imm = e_.out.size();
    e_.u32(0);                                     // call rel32
    relocs_.push_back({imm, name, 4 /* R_X86_64_PLT32 */, -4});
    e_.bytes({0x48, 0x83, 0xC4, 0x08});           // add rsp, 8
    e_.u8(0x50);                                   // push rax (result)
    externs_.push_back(name);
  }
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
             const std::string&) override {
    e_.u8(0x5E);                                   // pop rsi
    mov_edx(len); mov_edi(fd); mov_eax(1); e_.bytes({0x0F, 0x05});
    e_.u8(0x50);
    if (nl) {
      e_.bytes({0x48, 0xBE});
      size_t imm = e_.out.size();
      e_.u64(nl_addr);
      relocs_.push_back({imm, ".rodata", 1,
                         static_cast<int64_t>(newline_offset_)});
      mov_edx(1); mov_edi(fd); mov_eax(1); e_.bytes({0x0F, 0x05});
      e_.u8(0x50);
    }
  }
  void exit(int stack_slots) override {
    // The VM stack is the real machine stack; clean up any remaining slots
    // before returning to the C caller.
    if (stack_slots > 0) {
      e_.bytes({0x48, 0x83, 0xC4});
      e_.u8(static_cast<uint8_t>(stack_slots * 8));
    }
    e_.u8(0xC3);                                     // ret
  }

  const std::vector<std::string>& externs() const { return externs_; }

 private:
  // In emit_obj the ConstEntry addresses *are* .rodata offsets, so the
  // relocation addend is simply the emitted immediate.
  size_t rodata_offset(uint64_t addr) const {
    (void)consts_;
    return static_cast<size_t>(addr);
  }
  std::vector<Reloc>& relocs_;
  const std::vector<ConstEntry>& consts_;
  uint64_t newline_offset_;
  std::string bad_;
  std::vector<std::string> externs_;
};

// ---- JSON helpers -------------------------------------------------------
const Json* json_get(const Json& j, const std::string& key) {
  for (const auto& kv : j.obj)
    if (kv.first == key) return &kv.second;
  return nullptr;
}
std::string json_str(const Json& j, const std::string& key) {
  const Json* v = json_get(j, key);
  return (v && v->kind == Json::Kind::Str) ? v->s : std::string();
}
const std::vector<Json>* json_arr(const Json& j, const std::string& key) {
  const Json* v = json_get(j, key);
  return (v && v->kind == Json::Kind::Array) ? &v->arr : nullptr;
}

struct ConstEntry {
  std::string tag;
  std::string text;
  uint64_t addr = 0;
  size_t rodata_off = 0;   // Phase 5: offset inside .rodata for ET_REL
};

std::string fold_const(const Json& c) {
  std::string tag = json_str(c, "t");
  const Json* v = json_get(c, "v");
  if (!v) return "";
  // Integer literals may be carried as RawNumber (arbitrary-precision text
  // from the lexer) even when their tag is "int".
  if (v->kind == Json::Kind::RawNumber) return v->s;
  if ((tag == "str" || tag == "long" || tag == "fn") && v->kind == Json::Kind::Str) return v->s;
  if (tag == "int" && v->kind == Json::Kind::Int) return std::to_string(v->i);
  if (tag == "bool" && v->kind == Json::Kind::Bool) return v->b ? "true" : "false";
  if (tag == "char" && v->kind == Json::Kind::Int) {
    uint32_t cp = static_cast<uint32_t>(v->i);
    std::string s;
    if (cp < 0x80) s += static_cast<char>(cp);
    else if (cp < 0x800) {
      s += static_cast<char>(0xC0 | (cp >> 6));
      s += static_cast<char>(0x80 | (cp & 0x3F));
    } else if (cp < 0x10000) {
      s += static_cast<char>(0xE0 | (cp >> 12));
      s += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      s += static_cast<char>(0x80 | (cp & 0x3F));
    } else {
      s += static_cast<char>(0xF0 | (cp >> 18));
      s += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
      s += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      s += static_cast<char>(0x80 | (cp & 0x3F));
    }
    return s;
  }
  if (tag == "float" && v->kind == Json::Kind::Float) {
    char buf[64];
    std::snprintf(buf, sizeof(buf), "%g", v->f);
    return buf;
  }
  return "";
}

enum class Slot { Str, Num, Nil, Fn, Other };
struct StackSlot {
  Slot kind;
  size_t len = 0;        // compiled length of a string constant
  std::string text;      // folded text (bare-metal backend expands it)
};

struct KernelPatch {
  size_t imm = 0;        // rel32 immediate offset inside .text
  std::string fn;        // owning function (for pc lookup, or call target)
  int pc = -1;           // target instruction index for jumps
  bool is_call = false;
  bool absolute = false;
};

struct Translator {
  const Json& fn;
  Backend& be;
  std::vector<ConstEntry>& consts;
  uint64_t newline_addr;
  std::string unsupported;
  std::string arch_name;              // target name for _osdev_arch
  std::vector<StackSlot> stack;
  bool allow_extern = false;
  bool allow_kernel = false;
  std::vector<KernelPatch>* patches = nullptr;
  std::vector<size_t> pc_offsets;
  std::map<std::string, int> globals_;   // GLOBAL_* name -> heap slot
  int handler_pc_ = -1;                  // first exception handler pc
  int field_capacity_ = 4;               // for NEW_CLASS layout
  std::vector<StackSlot> locals_;        // compile-time slot categories
  std::string last_class_;               // for static method dispatch
  std::string panic_report;              // Rust-style R0006 text baked in rodata
  uint64_t panic_addr = 0;               // address of panic_report

  Translator(const Json& f, Backend& b, std::vector<ConstEntry>& c, uint64_t nl)
      : fn(f), be(b), consts(c), newline_addr(nl) {
    const auto* hs = json_arr(f, "handlers");
    if (hs) for (const Json& h : *hs)
      if (h.kind == Json::Kind::Array && h.arr.size() >= 3 && h.arr[2].kind == Json::Kind::Int) {
        if (handler_pc_ < 0 || h.arr[2].i < handler_pc_)
          handler_pc_ = static_cast<int>(h.arr[2].i);
      }
  }

  void fail(const std::string& reason) {
    if (unsupported.empty()) unsupported = reason;
  }
  StackSlot pop_slot() {
    if (stack.empty()) return {Slot::Other, 0, ""};
    StackSlot s = stack.back();
    stack.pop_back();
    return s;
  }

  static std::string desc_key(const Json& j) {
    if (j.kind == Json::Kind::Str) return j.s;
    if (j.kind == Json::Kind::Array) {
      std::string out;
      for (const Json& x : j.arr) {
        if (!out.empty()) out += ":";
        out += desc_key(x);
      }
      return out;
    }
    if (j.kind == Json::Kind::Int) return std::to_string(j.i);
    return "";
  }
  // Stack-slot type is compile-time known in AOT: TYPE_IS / SAFE_CAST
  // are resolved statically here, exactly like a monomorphising compiler.
  bool desc_matches(const std::string& d, int agg_tag,
                    bool num, bool str, bool nil) {
    if (d.empty()) return false;
    size_t colon = d.find(':');
    std::string head = colon == std::string::npos ? d : d.substr(0, colon);
    if (head == "any") return true;
    if (head == "int") return num;
    if (head == "str") return str;
    if (head == "bool" || head == "float") return false;
    if (head == "nil") return nil;
    if (head == "optional") {
      if (nil) return true;
      return desc_matches(colon == std::string::npos ? "any" : d.substr(colon + 1),
                          agg_tag, num, str, false);
    }
    if (head == "array") return agg_tag == 8;
    if (head == "tuple") return agg_tag == 12;
    if (head == "struct") return agg_tag == 14;
    if (head == "enum") return agg_tag == 17;
    if (head == "class") return agg_tag == 59;
    if (head == "error") return agg_tag == 55;
    return false;
  }
  void slot_flags(bool& num, bool& str, bool& nil, int& agg) {
    num = str = nil = false; agg = 0;
    if (stack.empty()) { num = true; return; }
    switch (stack.back().kind) {
      case Slot::Nil: nil = true; break;
      case Slot::Str: str = true; break;
      case Slot::Num: num = true; break;
      default: agg = static_cast<int>(stack.back().len); break;
    }
  }

  void run() {
    const auto* code_arr = json_arr(fn, "code");
    const auto* consts_arr = json_arr(fn, "consts");
    if (!code_arr || !consts_arr) { fail("malformed function"); return; }
    if (const Json* nl = json_get(fn, "locals"))
      if (nl->kind == Json::Kind::Int && nl->i >= 0)
        locals_.assign(static_cast<size_t>(nl->i),
                       StackSlot{Slot::Num, 0, ""});
    // NEW_CLASS has no field count operand in the bytecode; derive the
    // required capacity from every field access in this function.
    for (const Json& iv : *code_arr) {
      if (iv.kind != Json::Kind::Array || iv.arr.size() < 2) continue;
      int o = static_cast<int>(iv.arr[0].i);
      if ((o == 15 || o == 16 || o == 78 || o == 19) &&
          iv.arr[1].kind == Json::Kind::Int)
        field_capacity_ = std::max(field_capacity_,
                                   static_cast<int>(iv.arr[1].i) + 1);
    }
    for (const Json& iv : *code_arr) {
      pc_offsets.push_back(be.pc());
      if (iv.kind != Json::Kind::Array || iv.arr.empty()) {
        fail("malformed instruction");
        continue;
      }
      int op = static_cast<int>(iv.arr[0].i);
      std::string arg1;
      if (iv.arr.size() > 1 && iv.arr[1].kind == Json::Kind::Str)
        arg1 = iv.arr[1].s;
      int64_t num1 = iv.arr.size() > 1 ? iv.arr[1].i : 0;

      switch (op) {
        case 1: {  // CONST
          if (num1 < 0 || static_cast<size_t>(num1) >= consts.size()) {
            fail("bad const index"); break;
          }
          const ConstEntry& c = consts[num1];
          if (c.tag == "fn") {
            if (!allow_kernel || !patches) { fail("first-class function"); break; }
            size_t imm = be.push_fn_address();
            if (imm == 0) { fail("first-class function"); break; }
            patches->push_back({imm, c.text, -1, true, true});
            stack.push_back({Slot::Num, 0, ""});
            break;
          }
          if (c.tag == "int" && (allow_extern || allow_kernel)) {
            // Object backend: a C ABI integer is an immediate value, not the
            // address of its folded text (which is what the syscall-only
            // executable backends use).
            be.push_num(static_cast<int64_t>(std::strtoll(c.text.c_str(), nullptr, 10)));
          } else {
            be.push_addr(c.addr);
          }
          stack.push_back({Slot::Str, c.text.size(), c.text});
          break;
        }
        case 2:  // NIL
          be.push_nil(); stack.push_back({Slot::Nil, 0, ""}); break;
        case 3:  // POP
          be.pop(); pop_slot(); break;
        case 4:  // DUP
          be.dup();
          stack.push_back(stack.empty() ? StackSlot{Slot::Other, 0, ""} : stack.back());
          break;
        case 5:  // SWAP
          be.swap();
          if (stack.size() >= 2)
            std::swap(stack[stack.size() - 1], stack[stack.size() - 2]);
          break;
        case 20: {  // CALL
          if (arg1 == "builtin::print" || arg1 == "builtin::println" ||
              arg1 == "builtin::eprintln") {
            StackSlot s = pop_slot();
            if (s.kind != Slot::Str) { fail("printing a non-constant value"); break; }
            uint32_t fd = arg1 == "builtin::eprintln" ? 2 : 1;
            bool nl = arg1 == "builtin::println";
            be.write(fd, nl, newline_addr, s.len, s.text);
            stack.push_back({Slot::Num, 0, ""});
          } else if (arg1 == "builtin::panic") {
            // Builtin panic(Wrongmessage: Any) -> Void: raise runtime error
            // R0006. The full bilingual coloured diagnostic is baked into
            // rodata by emit_elf/emit_kernel and written to fd 2 (or the
            // serial console) before a nonzero exit / halt.
            StackSlot msg = pop_slot();
            std::string report = panic_report;
            if (report.empty())
              report = "error[R0006]: Panic: " +
                       (msg.kind == Slot::Str ? msg.text : "<Any>") + "\n";
            be.push_addr(panic_addr);
            be.write(2, false, newline_addr, report.size(), report);
            be.panic_exit();
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_mmio_write") {
            pop_slot(); pop_slot();       // val, addr (runtime)
            if (!be.osdev_mmio_write()) {
              fail("osdev mmio_write on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_mmio_read") {
            pop_slot();                   // addr (runtime)
            if (!be.osdev_mmio_read()) {
              fail("osdev mmio_read on this target"); break;
            }
            stack.push_back({Slot::Num, 0, ""});
          } else if (arg1 == "builtin::_osdev_fb_init") {
            if (!be.osdev_fb_init()) {
              fail("osdev fb_init on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_fb_put") {
            pop_slot(); pop_slot(); pop_slot(); pop_slot();
            if (!be.osdev_fb_put()) {
              fail("osdev fb_put on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_boot") {
            // `osdev::boot()`: each bare-metal backend emits its own
            // prologue; hosted targets keep the no-op default.
            be.osdev_boot();
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_halt") {
            be.osdev_halt();
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_arch") {
            // Compile-time constant: the architecture name lives in rodata
            // alongside the unit's other folded strings.
            bool found = false;
            for (const auto& c : consts)
              if (c.tag == "str" && c.text == arch_name) {
                be.push_addr(c.addr);
                stack.push_back({Slot::Str, c.text.size(), c.text});
                found = true;
                break;
              }
            if (!found) fail("osdev arch constant missing");
          } else if (arg1 == "builtin::_osdev_uart_init" ||
                     arg1 == "builtin::_osdev_mmu_init" ||
                     arg1 == "builtin::_osdev_exceptions_init") {
            bool ok = arg1 == "builtin::_osdev_uart_init"
                          ? be.osdev_uart_init()
                          : (arg1 == "builtin::_osdev_mmu_init"
                                 ? be.osdev_mmu_init()
                                 : be.osdev_exceptions_init());
            if (!ok) { fail("osdev component " + arg1 + " on this target");
                       break; }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_uart_putc") {
            pop_slot();              // runtime character
            if (!be.osdev_uart_putc()) {
              fail("osdev uart_putc on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_pmm_alloc") {
            if (!be.osdev_pmm_alloc()) {
              fail("osdev pmm_alloc on this target"); break;
            }
            stack.push_back({Slot::Num, 0, ""});
          } else if (arg1 == "builtin::_osdev_vmm_map") {
            pop_slot(); pop_slot();  // va, pa
            if (!be.osdev_vmm_map()) {
              fail("osdev vmm_map on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::_osdev_panic") {
            StackSlot msg = pop_slot();
            if (!be.osdev_panic(msg.text)) {
              fail("osdev panic on this target"); break;
            }
            stack.push_back({Slot::Nil, 0, ""});
          } else if (arg1 == "builtin::CustomError" && allow_kernel) {
            // ErrorVal is a heap block with tag 55 and payload
            // [kind, code, message], matching OP_ERROR_KIND/CODE/FIELD.
            int argc = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
            if (argc != 3 || !be.make_aggregate(3, 55)) {
              fail("call " + arg1); break;
            }
            for (int k = 0; k < 3; ++k) pop_slot();
            stack.push_back({Slot::Other, static_cast<size_t>(55), ""});
          } else if (arg1.rfind("extern::", 0) == 0 && allow_extern) {
            int argc = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
            if (static_cast<size_t>(argc) > stack.size()) {
              fail("stack underflow in extern call"); break;
            }
            if (static_cast<size_t>(argc) != stack.size()) {
              fail("extern call with a non-empty stack"); break;
            }
            for (int k = 0; k < argc; ++k) pop_slot();
            be.call_extern(arg1.substr(8), argc);
            stack.push_back({Slot::Num, 0, ""});
          } else if (allow_kernel && patches) {
            int argc = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
            size_t imm = be.call_internal(argc);
            patches->push_back({imm, arg1, -1, true});
            stack.push_back({Slot::Num, 0, ""});
          } else fail("call " + arg1);
          break;
        }
        case 22:  // RETURN
        case 0:   // HALT
          if (allow_kernel) be.ret(static_cast<int>(stack.size()));
          else be.exit(static_cast<int>(stack.size()));
          break;
        case 6:   // LOAD_LOCAL
          if (allow_kernel) {
            be.load_local(static_cast<int>(num1));
            StackSlot v = (num1 >= 0 &&
                           static_cast<size_t>(num1) < locals_.size())
                          ? locals_[static_cast<size_t>(num1)]
                          : StackSlot{Slot::Num, 0, ""};
            stack.push_back(v);
          }
          else fail("opcode 6");
          break;
        case 7:   // STORE_LOCAL
          if (allow_kernel) {
            be.store_local(static_cast<int>(num1));
            StackSlot v = pop_slot();
            if (num1 >= 0 && static_cast<size_t>(num1) < locals_.size())
              locals_[static_cast<size_t>(num1)] = v;
          }
          else fail("opcode 7");
          break;
        case 23: case 24: case 25: {  // JUMP / JUMP_IF_FALSE / JUMP_IF_TRUE
          if (!allow_kernel || !patches) { fail("jump opcode"); break; }
          size_t imm = be.jump(op != 23, op == 25);
          patches->push_back({imm, "", static_cast<int>(num1), false});
          if (op != 23) pop_slot();
          break;
        }
        case 26: case 27: case 28: case 29: case 30:
        case 35: case 36: case 37: case 38: case 39: case 40:
        case 41: case 42: case 43: case 44: case 45: {
          if (stack.size() < 2) { fail("stack underflow"); break; }
          pop_slot(); pop_slot();
          if (allow_kernel) be.arith(op);
          else if (op == 26) be.add();
          else if (op == 27) be.sub();
          else fail("arithmetic opcode " + std::to_string(op));
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 32: case 33: case 34: {  // NEG / NOT / BITNOT (kernel mode)
          if (!allow_kernel) { fail("opcode " + std::to_string(op)); break; }
          be.unary(op);
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        // ---- Phase 8: L1 aggregates / globals (kernel mode only) --------
        case 8: case 12: case 14: {  // MAKE_ARRAY / MAKE_TUPLE / MAKE_STRUCT
          if (!allow_kernel) { fail("opcode " + std::to_string(op)); break; }
          int n = op == 14 ? (iv.arr.size() > 2
                              ? static_cast<int>(iv.arr[2].i) : 0)
                           : static_cast<int>(num1);
          if (!be.make_aggregate(n, op)) { fail("aggregate opcode "
                                            + std::to_string(op)); break; }
          for (int k = 0; k < n; ++k) pop_slot();
          stack.push_back({Slot::Other, static_cast<size_t>(op), ""}); // tag
          break;
        }
        case 9: {  // INDEX (runtime index)
          if (!allow_kernel || !be.index_get()) {
            fail("opcode 9"); break;
          }
          pop_slot(); pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 13: case 15: {  // TUPLE_GET / FIELD_GET (constant index)
          int idx = static_cast<int>(num1);
          if (!allow_kernel || !be.field_get(idx)) {
            fail("opcode " + std::to_string(op)); break;
          }
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 10: {  // INDEX_SET
          if (!allow_kernel || !be.index_set()) { fail("opcode 10"); break; }
          pop_slot(); pop_slot(); pop_slot();
          break;
        }
        case 16: {  // FIELD_SET
          int idx = static_cast<int>(num1);
          if (!allow_kernel || !be.field_set(idx)) { fail("opcode 16"); break; }
          pop_slot(); pop_slot();
          break;
        }
        case 51: {  // JUMP_IF_NOT_NIL: VM jumps when the value IS nil (0)
          if (!allow_kernel || !patches) { fail("jump opcode"); break; }
          size_t imm = be.jump(true, false);
          patches->push_back({imm, "", static_cast<int>(num1), false});
          pop_slot();
          break;
        }
        case 52: case 53: {  // GLOBAL_GET / GLOBAL_SET
          if (!allow_kernel) { fail("opcode " + std::to_string(op)); break; }
          auto it = globals_.find(arg1);
          if (it == globals_.end())
            it = globals_.emplace(arg1, static_cast<int>(globals_.size())).first;
          bool ok = op == 52 ? be.global_get(it->second)
                             : be.global_set(it->second);
          if (!ok) { fail("global opcode " + std::to_string(op)); break; }
          if (op == 52) stack.push_back({Slot::Num, 0, ""});
          else pop_slot();
          break;
        }
        // ---- Phase 8 follow-up: integer power, no-op casts, unwrap ------
        case 31: {  // POW (Int ** Int, mod 2^64)
          if (!allow_kernel || !be.pow_int()) { fail("opcode 31"); break; }
          pop_slot(); pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 46: {  // CAST (only kinds with no runtime representation)
          int kind = static_cast<int>(num1);
          if (!allow_kernel || !be.cast_noop(kind)) {
            fail("cast kind " + std::to_string(kind)); break;
          }
          break;  // value stays on the stack, exactly as the VM does
        }
        case 47: {  // UNWRAP (nil -> trap rather than a bilingual R0001)
          if (!allow_kernel || !be.unwrap_value()) { fail("opcode 47"); break; }
          break;
        }
        // ---- Phase 10: Long arithmetic (L2) ---------------------------
        // The AOT kernel is a fixed-width 64-bit machine; Long ops reuse the
        // integer pipelines. See docs/*/version/v0.3.1.md §18 for the honest
        // boundary (no arbitrary precision beyond signed 64-bit).
        case 61: case 62: case 63: case 64: case 65:
        case 68: case 69: case 70: case 71: case 72: {
          static const int kMap[] = {26, 27, 28, 29, 30, 41, 42, 43, 44, 45};
          int idx = op <= 65 ? op - 61 : op - 68 + 5;
          if (!allow_kernel) { fail("long arithmetic"); break; }
          be.arith(kMap[idx]);
          pop_slot(); pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 66: {  // LPOW
          if (!allow_kernel || !be.pow_int()) { fail("opcode 66"); break; }
          pop_slot(); pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 67: {  // LNEG
          if (!allow_kernel) { fail("opcode 67"); break; }
          be.unary(32);
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 73: {  // LBITNOT
          if (!allow_kernel) { fail("opcode 73"); break; }
          be.unary(34);
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        // ---- Phase 10: range, iterators, assertions --------------------
        case 54: {  // LAZY_GET (name, thunk)
          if (!allow_kernel || !patches) { fail("opcode 54"); break; }
          auto it = globals_.find(arg1);
          if (it == globals_.end())
            it = globals_.emplace(arg1, static_cast<int>(globals_.size())).first;
          std::string thunk = iv.arr.size() > 2 &&
              iv.arr[2].kind == Json::Kind::Str ? iv.arr[2].s : "";
          if (thunk.empty()) { fail("lazy thunk"); break; }
          size_t imm = be.lazy_get(it->second);
          if (imm == 0) { fail("opcode 54"); break; }
          patches->push_back({imm, thunk, -1, true});
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 50: {  // MAKE_RANGE: [start, end], tag 50
          if (!allow_kernel || !be.make_aggregate(2, 50)) {
            fail("opcode 50"); break;
          }
          pop_slot(); pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 48: {  // ITER_NEW
          if (!allow_kernel || !be.iter_new()) { fail("opcode 48"); break; }
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 49: {  // ITER_NEXT (target pc in num1)
          if (!allow_kernel || !patches) { fail("opcode 49"); break; }
          size_t imm = be.iter_next();
          if (imm == 0) { fail("opcode 49"); break; }
          patches->push_back({imm, "", static_cast<int>(num1), false});
          break;
        }
        case 82: {  // ASSERT
          if (!allow_kernel || !be.assert_value()) { fail("opcode 82"); break; }
          pop_slot();
          break;
        }
        // ---- Phase 9: managed pointers (L2, kernel mode only) ----------
        case 74: {  // ADDR_LOCAL
          if (!allow_kernel || !be.addr_local(static_cast<int>(num1))) {
            fail("opcode 74"); break;
          }
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 75: {  // ADDR_GLOBAL
          if (!allow_kernel) { fail("opcode 75"); break; }
          auto it = globals_.find(arg1);
          if (it == globals_.end())
            it = globals_.emplace(arg1, static_cast<int>(globals_.size())).first;
          if (!be.addr_global(it->second)) { fail("opcode 75"); break; }
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 76: {  // LOAD_PTR
          if (!allow_kernel || !be.load_ptr()) { fail("opcode 76"); break; }
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 77: {  // STORE_PTR
          if (!allow_kernel || !be.store_ptr()) { fail("opcode 77"); break; }
          pop_slot(); pop_slot();
          break;
        }
        case 78: {  // ADDR_FIELD
          if (!allow_kernel || !be.addr_field(static_cast<int>(num1))) {
            fail("opcode 78"); break;
          }
          pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        // ---- Phase 12: the last 14 opcodes -----------------------------
        case 11: {  // SLICE (flags: 1=start, 2=end)
          if (!allow_kernel || !be.slice_value(static_cast<int>(num1))) {
            fail("opcode 11"); break;
          }
          pop_slot();  // obj
          if (num1 & 1) pop_slot();
          if (num1 & 2) pop_slot();
          stack.push_back({Slot::Other, 0, ""});
          break;
        }
        case 17: {  // MAKE_ENUM (name, tag, argc)
          int argc = iv.arr.size() > 3 ? static_cast<int>(iv.arr[3].i) : 0;
          int tag = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
          if (!allow_kernel || !be.make_enum(argc, tag)) {
            fail("opcode 17"); break;
          }
          for (int k = 0; k < argc; ++k) pop_slot();
          stack.push_back({Slot::Other, static_cast<size_t>(17), ""});
          break;
        }
        case 18: {  // ENUM_TAG
          if (!allow_kernel || !be.enum_tag()) { fail("opcode 18"); break; }
          pop_slot(); stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 19: {  // ENUM_GET (u)
          if (!allow_kernel || !be.enum_get(static_cast<int>(num1))) {
            fail("opcode 19"); break;
          }
          pop_slot(); stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 21: {  // CALL_VALUE (argc)
          int argc = static_cast<int>(num1);
          int captures = 0;
          if (static_cast<size_t>(argc) + 1 <= stack.size()) {
            const StackSlot& callee_slot = stack[stack.size() - 1 - argc];
            if (callee_slot.kind == Slot::Other && callee_slot.len == 81)
              captures = callee_slot.text.size();  // capture count
          }
          if (!allow_kernel || !be.call_value(argc, captures)) {
            fail("opcode 21"); break;
          }
          pop_slot();  // callee
          for (int k = 0; k < argc; ++k) pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 59: {  // NEW_CLASS (name)
          last_class_ = arg1;
          if (!allow_kernel || !be.new_class(field_capacity_)) {
            fail("opcode 59"); break;
          }
          stack.push_back({Slot::Other, static_cast<size_t>(59), ""});
          break;
        }
        case 60: {  // CALL_METHOD (call, argc)
          int argc = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
          if (!allow_kernel || !patches) { fail("opcode 60"); break; }
          size_t imm = be.call_method(argc);
          if (imm == 0) { fail("opcode 60"); break; }
          std::string target = last_class_.empty()
              ? arg1 : last_class_ + "::" + arg1;
          patches->push_back({imm, target, -1, true});
          pop_slot();  // receiver
          for (int k = 0; k < argc; ++k) pop_slot();
          stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 55: {  // RAISE
          if (!allow_kernel || !patches) { fail("opcode 55"); break; }
          size_t imm = be.raise_error();
          if (imm == 0) { fail("opcode 55"); break; }
          if (handler_pc_ >= 0) {
            // Leave the error value on the stack and jump to the handler.
            patches->push_back({imm, "", handler_pc_, false});
          } else {
            // No handler in this function: terminate the image.
            be.patch(imm, be.pc());
          }
          stack.push_back({Slot::Num, 0, ""});   // unreachable NIL operand
          break;
        }
        case 56: {  // ERROR_KIND
          if (!allow_kernel || !be.error_kind()) { fail("opcode 56"); break; }
          pop_slot(); stack.push_back({Slot::Str, 0, ""});
          break;
        }
        case 57: {  // ERROR_CODE
          if (!allow_kernel || !be.error_code()) { fail("opcode 57"); break; }
          pop_slot(); stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 58: {  // ERROR_FIELD (name)
          if (!allow_kernel || !be.error_field(arg1)) {
            fail("opcode 58"); break;
          }
          pop_slot(); stack.push_back({Slot::Other, 0, ""});
          break;
        }
        case 79: {  // TYPE_IS (descriptor)
          bool num, str, nil; int agg;
          slot_flags(num, str, nil, agg);
          std::string d = iv.arr.size() > 1 ? desc_key(iv.arr[1]) : "";
          bool answer = desc_matches(d, agg, num, str, nil);
          if (!allow_kernel || !be.type_is(answer)) {
            fail("opcode 79"); break;
          }
          pop_slot(); stack.push_back({Slot::Num, 0, ""});
          break;
        }
        case 80: {  // SAFE_CAST (descriptor)
          bool num, str, nil; int agg;
          slot_flags(num, str, nil, agg);
          std::string d = iv.arr.size() > 1 ? desc_key(iv.arr[1]) : "";
          bool keep = desc_matches(d, agg, num, str, nil);
          if (!allow_kernel || !be.safe_cast(keep)) {
            fail("opcode 80"); break;
          }
          if (!keep) { pop_slot(); stack.push_back({Slot::Nil, 0, ""}); }
          break;
        }
        case 81: {  // MAKE_CLOSURE (call, argc)
          int argc = iv.arr.size() > 2 ? static_cast<int>(iv.arr[2].i) : 0;
          if (!allow_kernel || !patches) { fail("opcode 81"); break; }
          size_t imm = be.make_closure(argc);
          if (imm == 0) { fail("opcode 81"); break; }
          patches->push_back({imm, arg1, -1, true, true});
          for (int k = 0; k < argc; ++k) pop_slot();
          stack.push_back({Slot::Other, static_cast<size_t>(81), std::string(
              static_cast<size_t>(argc), 'c')});  // len=81, text=capture count
          break;
        }
        default: fail("opcode " + std::to_string(op)); break;
      }
    }
  }
};

void put_u16(std::vector<uint8_t>& b, size_t off, uint16_t v) {
  b[off] = static_cast<uint8_t>(v);
  b[off + 1] = static_cast<uint8_t>(v >> 8);
}
void put_u32(std::vector<uint8_t>& b, size_t off, uint32_t v) {
  for (int i = 0; i < 4; ++i) b[off + i] = static_cast<uint8_t>(v >> (8 * i));
}
void put_u64(std::vector<uint8_t>& b, size_t off, uint64_t v) {
  for (int i = 0; i < 8; ++i) b[off + i] = static_cast<uint8_t>(v >> (8 * i));
}

std::vector<uint8_t> build_elf_header(const TargetInfo& t, uint64_t entry,
                                   size_t total, size_t code_offset,
                                   uint64_t memsz = 0, bool writable = false) {
  if (memsz == 0) memsz = total;
  std::vector<uint8_t> h(t.hdrsize, 0);
  h[0] = 0x7F; h[1] = 'E'; h[2] = 'L'; h[3] = 'F';
  h[4] = t.is64 ? 2 : 1; h[5] = 1; h[6] = 1;
  put_u16(h, 16, ET_EXEC);
  put_u16(h, 18, t.machine);
  put_u32(h, 20, 1);
  if (t.is64) {
    put_u64(h, 24, entry); put_u64(h, 32, t.ehsize);
    put_u64(h, 40, 0); put_u32(h, 48, t.flags);
  } else {
    put_u32(h, 24, static_cast<uint32_t>(entry));
    put_u32(h, 28, static_cast<uint32_t>(t.ehsize));
    put_u32(h, 32, 0); put_u32(h, 36, t.flags);
  }
  put_u16(h, t.is64 ? 52 : 40, static_cast<uint16_t>(t.ehsize));
  put_u16(h, t.is64 ? 54 : 42, static_cast<uint16_t>(t.phentsize));
  put_u16(h, t.is64 ? 56 : 44, 1);   // e_phnum
  // program header
  size_t p = t.ehsize;
  put_u32(h, p + 0, PT_LOAD);
  if (t.is64) {
    put_u32(h, p + 4, PF_R | PF_X | (writable ? PF_W : 0));
    put_u64(h, p + 8, 0); put_u64(h, p + 16, t.vaddr);
    put_u64(h, p + 24, t.vaddr); put_u64(h, p + 32, total);
    put_u64(h, p + 40, memsz); put_u64(h, p + 48, 0x1000);
  } else {
    put_u32(h, p + 4, 0);
    put_u32(h, p + 8, static_cast<uint32_t>(t.vaddr));
    put_u32(h, p + 12, static_cast<uint32_t>(t.vaddr));
    put_u32(h, p + 16, static_cast<uint32_t>(total));
    put_u32(h, p + 20, static_cast<uint32_t>(memsz));
    put_u32(h, p + 24, PF_R | PF_X | (writable ? PF_W : 0));
    put_u32(h, p + 28, 0x1000);
  }
  (void)code_offset;
  return h;
}

}  // namespace

// ---- osdev: architecture bootstrap constants -----------------------------
static bool uses_osdev_arch(const Json& fn) {
  const auto* arr = json_arr(fn, "code");
  if (!arr) return false;
  for (const Json& ins : *arr) {
    if (ins.kind != Json::Kind::Array || ins.arr.size() < 2) continue;
    if (ins.arr[0].kind == Json::Kind::Int && ins.arr[0].i == 20 &&
        ins.arr[1].kind == Json::Kind::Str &&
        ins.arr[1].s == "builtin::_osdev_arch") return true;
  }
  return false;
}

static bool uses_osdev_exceptions(const Json& fn) {
  const auto* arr = json_arr(fn, "code");
  if (!arr) return false;
  for (const Json& ins : *arr) {
    if (ins.kind != Json::Kind::Array || ins.arr.size() < 2) continue;
    if (ins.arr[0].kind == Json::Kind::Int && ins.arr[0].i == 20 &&
        ins.arr[1].kind == Json::Kind::Str) {
      const std::string& n = ins.arr[1].s;
      if (n == "builtin::_osdev_boot" ||
          n == "builtin::_osdev_exceptions_init") return true;
    }
  }
  return false;
}

// Build the architecture's exception table in rodata and return its address.
// i386: a 6-byte IDTR descriptor + 256 real 0x8E gates to a halt stub.
// AArch64: the 2 KiB-aligned
// VBAR_EL1 vector table, 16 slots x 128 bytes, each starting with `b .`.
static uint64_t emit_osdev_table(const std::string& target_name,
                                 const TargetInfo* target, Emitter& rodata) {
  uint64_t addr;
  if (target_name == "bare-arm64") {
    uint64_t cur = target->vaddr + target->hdrsize + rodata.out.size();
    size_t pad = (2048 - (cur % 2048)) % 2048;
    for (size_t i = 0; i < pad; ++i) rodata.u8(0);
    addr = target->vaddr + target->hdrsize + rodata.out.size();
    for (int slot = 0; slot < 16; ++slot) {
      rodata.u32(0x14000000);            // b . (halt on any exception)
      for (int i = 1; i < 32; ++i) rodata.u32(0);
    }
  } else {
    addr = target->vaddr + target->hdrsize + rodata.out.size();
    uint64_t idt = addr + 6;
    // A real interrupt-gate stub follows the 256 gates. The whole image is
    // one R|X PT_LOAD, so this rodata tail is executable on bare metal.
    uint64_t handler = idt + 256 * 8;
    rodata.u8(0xFF); rodata.u8(0x07);   // limit: 256 gates - 1
    rodata.u32(static_cast<uint32_t>(idt));
    for (int i = 0; i < 256; ++i) {
      uint16_t lo = static_cast<uint16_t>(handler & 0xFFFF);
      uint16_t hi = static_cast<uint16_t>((handler >> 16) & 0xFFFF);
      rodata.u8(lo & 0xFF); rodata.u8(lo >> 8);        // offset 15..0
      rodata.u8(0x08); rodata.u8(0x00);               // code selector
      rodata.u8(0);                                    // zero
      rodata.u8(0x8E);                                // 32-bit int gate
      rodata.u8(hi & 0xFF); rodata.u8(hi >> 8);       // offset 31..16
    }
    rodata.u8(0xFA); rodata.u8(0xF4);   // cli; hlt
    rodata.u8(0xEB); rodata.u8(0xFE);   // jmp .
  }
  return addr;
}

// `panic(msg)` is a language builtin (R0006), not an LSP-only suggestion.
// The report text is rendered by larkin::Renderer on the host and baked into
// rodata; the machine code writes it to fd 2 (or the serial console) and
// exits with status 1 / halts. A compile-time constant message is substituted
// into the template so the emitted diagnostic is real, bilingual and coloured.
static const char* kPanicPlaceholder = "{{LARKIN_PANIC_MSG}}";

static bool uses_builtin_panic(const std::vector<Json>& functions) {
  for (const Json& f : functions) {
    const auto* code = json_arr(f, "code");
    if (!code) continue;
    for (const Json& ins : *code)
      if (ins.kind == Json::Kind::Array && ins.arr.size() > 1 &&
          ins.arr[1].kind == Json::Kind::Str &&
          ins.arr[1].s == "builtin::panic") return true;
  }
  return false;
}

static std::string panic_message_for(const std::vector<Json>& functions) {
  for (const Json& f : functions) {
    const auto* code = json_arr(f, "code");
    const auto* cs = json_arr(f, "consts");
    if (!code || !cs) continue;
    int last_const = -1;
    for (const Json& ins : *code) {
      if (ins.kind != Json::Kind::Array || ins.arr.empty()) continue;
      if (ins.arr[0].kind == Json::Kind::Int && ins.arr[0].i == 1 &&
          ins.arr.size() > 1 && ins.arr[1].kind == Json::Kind::Int)
        last_const = static_cast<int>(ins.arr[1].i);
      if (ins.arr[0].kind == Json::Kind::Int && ins.arr[0].i == 20 &&
          ins.arr.size() > 1 && ins.arr[1].kind == Json::Kind::Str &&
          ins.arr[1].s == "builtin::panic") {
        if (last_const >= 0 && static_cast<size_t>(last_const) < cs->size())
          return fold_const((*cs)[last_const]);
        return "<unknown>";
      }
    }
  }
  return "<unknown>";
}

static std::string panic_report_text(const std::string& tmpl,
                                     const std::vector<Json>& functions) {
  std::string out = tmpl;
  std::string msg = panic_message_for(functions);
  size_t pos;
  while ((pos = out.find(kPanicPlaceholder)) != std::string::npos)
    out.replace(pos, std::string(kPanicPlaceholder).size(), msg);
  return out;
}

static uint64_t inject_panic_report(std::vector<ConstEntry>& consts,
                                    Emitter& rodata,
                                    const TargetInfo* target,
                                    const std::string& report) {
  ConstEntry c;
  c.tag = "str";
  c.text = report;
  c.addr = target->vaddr + target->hdrsize + rodata.out.size();
  for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
  rodata.u8(0);
  consts.push_back(c);
  return c.addr;
}

static ConstEntry osdev_arch_const(const std::string& target_name,
                                  const TargetInfo* target, Emitter& rodata) {
  ConstEntry c;
  c.tag = "str";
  c.text = target_name;
  c.addr = target->vaddr + target->hdrsize + rodata.out.size();
  for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
  rodata.u8(0);
  return c;
}

ElfResult emit_elf(const std::vector<Json>& functions,
                   const std::string& entry_function,
                   const std::string& target_name,
                   const std::string& panic_report) {
  ElfResult result;
  const TargetInfo* target = find_target(target_name);
  if (!target) {
    result.unsupported = "unknown target " + target_name;
    return result;
  }
  const Json* entry = nullptr;
  for (const Json& f : functions) {
    std::string suffix = "::" + entry_function;
    std::string name = json_str(f, "name");
    if (name.size() >= suffix.size() &&
        name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0) {
      entry = &f; break;
    }
  }
  if (!entry) {
    result.unsupported = "no entry function " + entry_function;
    return result;
  }

  std::vector<ConstEntry> consts;
  if (const auto* cs = json_arr(*entry, "consts")) {
    for (const Json& cv : *cs) {
      ConstEntry c;
      c.tag = json_str(cv, "t");
      c.text = fold_const(cv);
      size_t nul = c.text.find('\0');
      if (nul != std::string::npos) c.text.resize(nul);
      consts.push_back(std::move(c));
    }
  }

  Emitter rodata;
  if (target_name == "bare-amd64") {
    rodata.u32(0x1BADB002);   // MULTIBOOT_MAGIC
    rodata.u32(0x00000003);   // ALIGN | MEMINFO
    rodata.u32(0xE4524FFB);   // -(magic + flags)
  }
  for (ConstEntry& c : consts) {
    c.addr = target->vaddr + target->hdrsize + rodata.out.size();
    for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
    rodata.u8(0);
  }
  if (uses_osdev_arch(*entry))
    consts.push_back(osdev_arch_const(target_name, target, rodata));
  std::string panic_text;
  uint64_t panic_addr = 0;
  if (!panic_report.empty() && uses_builtin_panic(functions)) {
    panic_text = panic_report_text(panic_report, functions);
    panic_addr = inject_panic_report(consts, rodata, target, panic_text);
  }
  uint64_t osdev_table = 0;
  if (uses_osdev_exceptions(*entry) &&
      (target_name == "bare-amd64" || target_name == "bare-arm64"))
    osdev_table = emit_osdev_table(target_name, target, rodata);
  uint64_t newline_addr = target->vaddr + target->hdrsize + rodata.out.size();
  rodata.u8('\n'); rodata.u8(0);

  size_t code_offset = target->hdrsize + rodata.out.size();
  code_offset = (code_offset + (target->is64 ? 15 : 3)) &
                ~static_cast<size_t>(target->is64 ? 15 : 3);

  Emitter code;
  std::unique_ptr<Backend> be;
  if (target_name == "amd64") be.reset(new Amd64Backend(code));
  else if (target_name == "arm64") be.reset(new Arm64Backend(code));
  else if (target_name == "arm32") be.reset(new Arm32Backend(code));
  else if (target_name == "amd32") be.reset(new Amd32Backend(code));
  else if (target_name == "bare-arm64") be.reset(new BareArm64Backend(code));
  else be.reset(new BareAmd64Backend(code));

  if (target_name == "bare-arm64" || target_name == "bare-amd64")
    be->init_stack(target->vaddr + 0x10000);
  if (osdev_table) be->set_osdev_table(osdev_table);
  Translator tr(*entry, *be, consts, newline_addr);
  tr.arch_name = target_name;
  tr.panic_report = panic_text;
  tr.panic_addr = panic_addr;
  tr.run();
  if (!tr.unsupported.empty()) {
    result.unsupported = tr.unsupported;
    return result;
  }

  size_t total = code_offset + code.out.size();
  std::vector<uint8_t> image(total, 0);
  std::vector<uint8_t> header = build_elf_header(*target,
      target->vaddr + code_offset, total, code_offset);
  std::copy(header.begin(), header.end(), image.begin());
  std::copy(rodata.out.begin(), rodata.out.end(),
            image.begin() + target->hdrsize);
  std::copy(code.out.begin(), code.out.end(), image.begin() + code_offset);

  result.bytes = std::move(image);
  result.code_size = code.out.size();
  result.rodata_size = rodata.out.size();
  return result;
}


// ---- --asm: textual backend driven by the same Translator -----------------
// GCC -S equivalent: instead of emitting machine-code bytes, every backend
// hook appends the corresponding assembler instruction. Only the hooks used
// by emit_elf's (non-kernel) Translator path are meaningful here; kernel-mode
// hooks keep their honest "not implemented" defaults.
namespace {
class AsmBackend : public Backend {
 public:
  AsmBackend(Emitter& e, std::string& out, const std::string& target,
             const std::map<uint64_t, std::string>& labels, uint64_t nl_addr)
      : Backend(e), out_(out), target_(target), labels_(labels),
        nl_addr_(nl_addr) {}

  void push_addr(uint64_t a) override {
    std::string sym = symbol(a);
    if (x86_64()) {
      line("movabs $" + sym + ", %rax");
      line("push %rax");
    } else if (x86_32()) {
      line("mov $" + sym + ", %eax");
      line("push %eax");
    } else if (aarch64()) {
      line("ldr x0, =" + sym);
      line("str x0, [sp, #-8]!");
    } else {
      line("ldr r0, =" + sym);
      line("push {r0}");
    }
  }
  void push_nil() override {
    if (x86_64()) { line("xor %rax, %rax"); line("push %rax"); }
    else if (x86_32()) { line("xor %eax, %eax"); line("push %eax"); }
    else if (aarch64()) { line("mov x0, #0"); line("str x0, [sp, #-8]!"); }
    else { line("mov r0, #0"); line("push {r0}"); }
  }
  void pop() override {
    if (x86_64()) line("add $8, %rsp");
    else if (x86_32()) line("add $4, %esp");
    else if (aarch64()) line("add sp, sp, #8");
    else line("add sp, sp, #4");
  }
  void dup() override {
    if (x86_64()) { line("pop %rax"); line("push %rax"); line("push %rax"); }
    else if (x86_32()) { line("pop %eax"); line("push %eax"); line("push %eax"); }
    else if (aarch64()) { line("ldr x0, [sp]"); line("str x0, [sp, #-8]!"); }
    else { line("ldr r0, [sp]"); line("push {r0}"); }
  }
  void swap() override {
    if (x86_64()) { line("pop %rax"); line("pop %rbx"); line("push %rax"); line("push %rbx"); }
    else if (x86_32()) { line("pop %eax"); line("pop %ebx"); line("push %eax"); line("push %ebx"); }
    else if (aarch64()) {
      line("ldr x0, [sp]"); line("ldr x1, [sp, #8]");
      line("str x1, [sp]"); line("str x0, [sp, #8]");
    } else {
      line("pop {r0}"); line("pop {r1}"); line("push {r0}"); line("push {r1}");
    }
  }
  void write(uint32_t fd, bool nl, uint64_t nl_addr, size_t len,
             const std::string&) override {
    emit_syscall_write(fd, len, "");
    if (nl) emit_syscall_write(fd, 1, " # newline");
    (void)nl_addr;
  }
  void push_num(int64_t v) override { push_addr(static_cast<uint64_t>(v)); }
  void exit(int) override {
    if (x86_64()) { line("mov $60, %eax"); line("xor %rdi, %rdi"); line("syscall"); }
    else if (x86_32()) { line("xor %ebx, %ebx"); line("mov $1, %eax"); line("int $0x80"); }
    else if (aarch64()) { line("mov x8, #93"); line("mov x0, #0"); line("svc #0"); }
    else { line("mov r7, #1"); line("mov r0, #0"); line("svc #0"); }
  }
  void add() override { binary("add"); }
  void sub() override { binary("sub"); }
  void init_stack(uint64_t addr) override {
    if (aarch64()) line("ldr x3, =" + hex(addr) + "  # initial sp");
    else if (arm32()) line("ldr sp, =" + hex(addr) + "  # initial sp");
    (void)addr;
  }
  void osdev_boot() override {
    out_ += "    # osdev::boot — architecture bootstrap prologue\n";
  }
  void osdev_halt() override {
    out_ += "    # osdev::halt — architecture halt loop\n";
  }

  size_t count() const { return count_; }
  void comment(const std::string& c) { out_ += "    # " + c + "\n"; }

 private:
  bool x86_64() const { return target_ == "amd64"; }
  bool aarch64() const { return target_ == "arm64" || target_ == "bare-arm64"; }
  bool arm32() const { return target_ == "arm32"; }
  bool x86_32() const { return target_ == "amd32" || target_ == "bare-amd64"; }
  static std::string hex(uint64_t v) {
    char buf[32]; std::snprintf(buf, sizeof(buf), "0x%llx",
                                static_cast<unsigned long long>(v));
    return buf;
  }
  std::string symbol(uint64_t a) const {
    auto it = labels_.find(a);
    if (it != labels_.end()) return it->second;
    if (a == nl_addr_) return ".Lnewline";
    return hex(a);
  }
  void line(const std::string& s) { out_ += "    " + s + "\n"; ++count_; }
  void emit_syscall_write(uint32_t fd, size_t len, const std::string& note) {
    if (x86_64()) {
      line("pop %rsi");
      line("mov $" + std::to_string(len) + ", %edx");
      line("mov $" + std::to_string(fd) + ", %edi");
      line("mov $1, %eax");
      line("syscall" + note);
      line("push %rax");
    } else if (x86_32()) {
      line("pop %ecx");
      line("mov $" + std::to_string(fd) + ", %ebx");
      line("mov $" + std::to_string(len) + ", %edx");
      line("mov $4, %eax");
      line("int $0x80" + note);
      line("push %eax");
    } else if (aarch64()) {
      (void)fd;
      line("mov x1, x0");
      line("mov x2, #" + std::to_string(len));
      line("mov x8, #64");
      line("svc #0" + note);
    } else {
      (void)fd;
      line("mov r1, r0");
      line("mov r2, #" + std::to_string(len));
      line("mov r7, #4");
      line("svc #0" + note);
    }
  }
  void binary(const std::string& op) {
    if (x86_64()) {
      line("pop %rbx"); line("pop %rax");
      line(op + " %rbx, %rax"); line("push %rax");
    } else if (x86_32()) {
      line("pop %ebx"); line("pop %eax");
      line(op + " %ebx, %eax"); line("push %eax");
    } else if (aarch64()) {
      line("ldr x0, [sp], #8"); line("ldr x1, [sp], #8");
      line(op == "add" ? "add x0, x1, x0" : "sub x0, x1, x0");
      line("str x0, [sp, #-8]!");
    } else {
      line("pop {r0}"); line("pop {r1}");
      line(op == "add" ? "add r0, r1, r0" : "sub r0, r1, r0");
      line("push {r0}");
    }
  }
  std::string& out_;
  std::string target_;
  const std::map<uint64_t, std::string>& labels_;
  uint64_t nl_addr_;
  size_t count_ = 0;
};
}  // namespace

AsmResult emit_asm(const std::vector<Json>& functions,
                   const std::string& entry_function,
                   const std::string& target_name) {
  AsmResult result;
  const TargetInfo* target = find_target(target_name);
  if (!target) { result.unsupported = "unknown target " + target_name; return result; }
  const Json* entry = nullptr;
  for (const Json& f : functions) {
    std::string suffix = "::" + entry_function;
    std::string name = json_str(f, "name");
    if (name.size() >= suffix.size() &&
        name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0) {
      entry = &f; break;
    }
  }
  if (!entry) { result.unsupported = "no entry function " + entry_function; return result; }

  std::vector<ConstEntry> consts;
  if (const auto* cs = json_arr(*entry, "consts")) {
    for (const Json& cv : *cs) {
      ConstEntry c;
      c.tag = json_str(cv, "t");
      c.text = fold_const(cv);
      size_t nul = c.text.find('\0');
      if (nul != std::string::npos) c.text.resize(nul);
      consts.push_back(std::move(c));
    }
  }
  Emitter rodata;
  if (target_name == "bare-amd64") {
    rodata.u32(0x1BADB002); rodata.u32(0x00000003); rodata.u32(0xE4524FFB);
  }
  std::map<uint64_t, std::string> labels;
  for (size_t i = 0; i < consts.size(); ++i) {
    ConstEntry& c = consts[i];
    c.addr = target->vaddr + target->hdrsize + rodata.out.size();
    labels[c.addr] = ".LC" + std::to_string(i);
    for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
    rodata.u8(0);
  }
  if (uses_osdev_arch(*entry)) {
    ConstEntry c = osdev_arch_const(target_name, target, rodata);
    labels[c.addr] = ".LC" + std::to_string(consts.size());
    consts.push_back(std::move(c));
  }
  uint64_t newline_addr = target->vaddr + target->hdrsize + rodata.out.size();

  std::string body;
  Emitter dummy;
  AsmBackend be(dummy, body, target_name, labels, newline_addr);
  if (target_name == "bare-arm64" || target_name == "bare-amd64")
    be.init_stack(target->vaddr + 0x10000);
  Translator tr(*entry, be, consts, newline_addr);
  tr.arch_name = target_name;
  tr.run();
  if (!tr.unsupported.empty()) { result.unsupported = tr.unsupported; return result; }

  std::string out;
  out += "# Larkin AOT assembly (--asm), target " + target_name + "\n";
  out += "# generated from compiled unit; " + std::to_string(be.count()) +
         " assembler instructions\n";
  out += "    .text\n    .globl larkin_main\nlarkin_main:\n";
  out += body;
  out += "    .section .rodata\n";
  for (size_t i = 0; i < consts.size(); ++i) {
    std::string q;
    for (unsigned char ch : consts[i].text) {
      char buf[8]; std::snprintf(buf, sizeof(buf), "\\x%02x", ch);
      q += buf;
    }
    out += ".LC" + std::to_string(i) + ": .asciz \"" + q + "\"\n";
  }
  out += ".Lnewline: .asciz \"\\n\"\n";
  result.text = std::move(out);
  result.instructions = be.count();
  return result;
}

// ---- Phase 5: ELF64 ET_REL writer ----------------------------------------
namespace {
struct ObjSection {
  std::string name;
  uint32_t type = 1;          // SHT_PROGBITS
  uint64_t flags = 0;
  std::vector<uint8_t> data;
  uint32_t link = 0;
  uint32_t info = 0;
  uint64_t align = 1;
  uint64_t entsize = 0;
  uint64_t offset = 0;
  uint32_t name_off = 0;
};
void obj_u32(std::vector<uint8_t>& v, uint32_t x) {
  for (int i = 0; i < 4; ++i) v.push_back(static_cast<uint8_t>(x >> (8 * i)));
}
void obj_u64(std::vector<uint8_t>& v, uint64_t x) {
  for (int i = 0; i < 8; ++i) v.push_back(static_cast<uint8_t>(x >> (8 * i)));
}
void obj_u16(std::vector<uint8_t>& v, uint16_t x) {
  v.push_back(static_cast<uint8_t>(x));
  v.push_back(static_cast<uint8_t>(x >> 8));
}
uint32_t strtab_add(std::vector<uint8_t>& tab, const std::string& s) {
  uint32_t off = static_cast<uint32_t>(tab.size());
  for (char ch : s) tab.push_back(static_cast<uint8_t>(ch));
  tab.push_back(0);
  return off;
}
void sym64(std::vector<uint8_t>& v, uint32_t name, uint8_t info,
           uint16_t shndx, uint64_t value, uint64_t size) {
  obj_u32(v, name); v.push_back(info); v.push_back(0);
  obj_u16(v, shndx); obj_u64(v, value); obj_u64(v, size);
}
}  // namespace

ElfResult emit_obj(const std::vector<Json>& functions,
                   const std::string& entry_function) {
  ElfResult result;
  const Json* entry = nullptr;
  for (const Json& f : functions) {
    std::string suffix = "::" + entry_function;
    std::string name = json_str(f, "name");
    if (name.size() >= suffix.size() &&
        name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0) {
      entry = &f; break;
    }
  }
  if (!entry) { result.unsupported = "no entry function " + entry_function;
                return result; }

  std::vector<ConstEntry> consts;
  if (const auto* cs = json_arr(*entry, "consts")) {
    for (const Json& cv : *cs) {
      ConstEntry c;
      c.tag = json_str(cv, "t");
      c.text = fold_const(cv);
      size_t nul = c.text.find('\0');
      if (nul != std::string::npos) c.text.resize(nul);
      consts.push_back(std::move(c));
    }
  }
  Emitter rodata;
  for (ConstEntry& c : consts) {
    c.rodata_off = rodata.out.size();
    c.addr = c.rodata_off;        // ET_REL: an offset, relocated at link time
    for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
    rodata.u8(0);
  }
  uint64_t newline_offset = rodata.out.size();
  rodata.u8('\n'); rodata.u8(0);

  Emitter code;
  std::vector<Reloc> relocs;
  ObjBackend be(code, relocs, consts, newline_offset);
  Translator tr(*entry, be, consts, newline_offset);
  tr.allow_extern = true;
  tr.run();
  if (!tr.unsupported.empty()) { result.unsupported = tr.unsupported; return result; }
  if (!be.bad().empty()) { result.unsupported = be.bad(); return result; }

  // Unique extern symbols, in first-use order.
  std::vector<std::string> externs;
  for (const std::string& n : be.externs())
    if (std::find(externs.begin(), externs.end(), n) == externs.end())
      externs.push_back(n);

  // Symbol table: 0 null, 1 .text section, 2 .rodata section,
  // 3 larkin_main (first global), 4+ undefined extern C symbols.
  std::vector<uint8_t> strtab(1, 0);
  std::vector<uint8_t> symtab;
  sym64(symtab, 0, 0, 0, 0, 0);                       // STN_UNDEF
  sym64(symtab, 0, (0 << 4) | 3 /* STT_SECTION */, 1, 0, 0);  // .text
  sym64(symtab, 0, (0 << 4) | 3, 2, 0, 0);           // .rodata
  uint32_t main_name = strtab_add(strtab, "larkin_main");
  sym64(symtab, main_name, (1 << 4) | 2 /* STT_FUNC */, 1, 0,
        code.out.size());
  std::map<std::string, uint32_t> sym_index;
  for (const std::string& n : externs) {
    sym_index[n] = static_cast<uint32_t>(symtab.size() / 24);
    uint32_t off = strtab_add(strtab, n);
    sym64(symtab, off, (1 << 4) | 0 /* STT_NOTYPE */, 0, 0, 0);  // SHN_UNDEF
  }

  std::vector<uint8_t> rela;
  for (const Reloc& r : relocs) {
    uint32_t si = 2;   // .rodata section symbol
    if (r.sym != ".rodata") {
      auto it = sym_index.find(r.sym);
      if (it == sym_index.end()) { result.unsupported = "unknown extern " + r.sym;
                                   return result; }
      si = it->second;
    }
    obj_u64(rela, r.offset);
    obj_u64(rela, (static_cast<uint64_t>(si) << 32) | r.type);
    obj_u64(rela, static_cast<uint64_t>(r.addend));
  }

  std::vector<ObjSection> secs;
  ObjSection null_sec; null_sec.name = ""; null_sec.type = 0; secs.push_back(null_sec);
  ObjSection text; text.name = ".text"; text.type = 1;
  text.flags = 0x2 | 0x4; text.align = 16; text.data = code.out; secs.push_back(text);
  ObjSection rod; rod.name = ".rodata"; rod.type = 1;
  rod.flags = 0x2; rod.align = 8; rod.data = rodata.out; secs.push_back(rod);
  ObjSection rel; rel.name = ".rela.text"; rel.type = 4; rel.align = 8;
  rel.link = 4; rel.info = 1; rel.entsize = 24; rel.data = rela; secs.push_back(rel);
  ObjSection sym; sym.name = ".symtab"; sym.type = 2; sym.align = 8;
  sym.link = 5; sym.info = 3; sym.entsize = 24; sym.data = symtab; secs.push_back(sym);
  ObjSection str; str.name = ".strtab"; str.type = 3; str.align = 1;
  str.data = strtab; secs.push_back(str);
  ObjSection shstr; shstr.name = ".shstrtab"; shstr.type = 3; shstr.align = 1;
  std::vector<uint8_t> names(1, 0);
  for (size_t i = 1; i < secs.size(); ++i)
    secs[i].name_off = strtab_add(names, secs[i].name);
  shstr.name_off = strtab_add(names, ".shstrtab");
  shstr.data = names;
  size_t shstrndx = secs.size();
  secs.push_back(shstr);

  // Lay out: ELF header, section contents, section header table.
  size_t off = 64;
  for (ObjSection& sc : secs) {
    off = (off + sc.align - 1) & ~(sc.align - 1);
    sc.offset = off;
    off += sc.data.size();
  }
  off = (off + 7) & ~static_cast<size_t>(7);
  size_t shoff = off;
  size_t total = shoff + secs.size() * 64;
  std::vector<uint8_t> image(total, 0);
  image[0] = 0x7F; image[1] = 'E'; image[2] = 'L'; image[3] = 'F';
  image[4] = 2; image[5] = 1; image[6] = 1;
  put_u16(image, 16, 1);        // ET_REL
  put_u16(image, 18, 62);       // EM_X86_64
  put_u32(image, 20, 1);
  put_u64(image, 40, shoff);
  put_u16(image, 52, 64);       // e_ehsize
  put_u16(image, 58, 64);       // e_shentsize
  put_u16(image, 60, static_cast<uint16_t>(secs.size()));
  put_u16(image, 62, static_cast<uint16_t>(shstrndx));
  for (ObjSection& sc : secs)
    if (!sc.data.empty())
      std::copy(sc.data.begin(), sc.data.end(), image.begin() + sc.offset);
  for (size_t i = 0; i < secs.size(); ++i) {
    const ObjSection& sc = secs[i];
    size_t p = shoff + i * 64;
    put_u32(image, p + 0, sc.name_off);
    put_u32(image, p + 4, sc.type);
    put_u64(image, p + 8, sc.flags);
    put_u64(image, p + 24, sc.offset);
    put_u64(image, p + 32, sc.data.size());
    put_u32(image, p + 40, sc.link);
    put_u32(image, p + 44, sc.info);
    put_u64(image, p + 48, sc.align);
    put_u64(image, p + 56, sc.entsize);
  }
  result.bytes = std::move(image);
  result.code_size = code.out.size();
  result.rodata_size = rodata.out.size();
  return result;
}

// ---- Phase 6: multi-function linked kernel emitter ------------------------
ElfResult emit_kernel(const std::vector<Json>& functions,
                      const std::string& entry_function,
                      const std::string& target_name,
                      const std::string& panic_report) {
  ElfResult result;
  bool bare = target_name == "bare-amd64";
  if (target_name != "amd64" && !bare) {
    result.unsupported = "kernel target " + target_name + " not supported";
    return result;
  }
  const TargetInfo* target = find_target(target_name);
  if (!target) { result.unsupported = "unknown target " + target_name;
                 return result; }

  // Order functions so the entry is first (startup falls through / calls it).
  std::vector<const Json*> ordered;
  std::string suffix = "::" + entry_function;
  for (const Json& f : functions) {
    std::string name = json_str(f, "name");
    if (name.size() >= suffix.size() &&
        name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0) {
      ordered.push_back(&f); break;
    }
  }
  if (ordered.empty()) {
    result.unsupported = "no entry function " + entry_function;
    return result;
  }
  for (const Json& f : functions)
    if (&f != ordered[0]) ordered.push_back(&f);

  // All constants live in one .rodata; each ConstEntry remembers its address.
  std::vector<std::vector<ConstEntry>> consts_by_fn;
  Emitter rodata;
  if (bare) {
    rodata.u32(0x1BADB002); rodata.u32(0x00000003);
    rodata.u32(0xE4524FFB);   // multiboot magic / flags / checksum
  }
  for (const Json* f : ordered) {
    std::vector<ConstEntry> cs;
    if (const auto* arr = json_arr(*f, "consts")) {
      for (const Json& cv : *arr) {
        ConstEntry c;
        c.tag = json_str(cv, "t");
        c.text = fold_const(cv);
        size_t nul = c.text.find('\0');
        if (nul != std::string::npos) c.text.resize(nul);
        c.addr = target->vaddr + target->hdrsize + rodata.out.size();
        for (char ch : c.text) rodata.u8(static_cast<uint8_t>(ch));
        rodata.u8(0);
        cs.push_back(std::move(c));
      }
    }
    if (uses_osdev_arch(*f))
      cs.push_back(osdev_arch_const(target_name, target, rodata));
    consts_by_fn.push_back(std::move(cs));
  }
  uint64_t osdev_table = 0;
  if (bare)
    for (const Json* f : ordered)
      if (uses_osdev_exceptions(*f)) {
        osdev_table = emit_osdev_table(target_name, target, rodata);
        break;
      }
  std::string panic_text;
  uint64_t panic_addr = 0;
  if (!panic_report.empty() && uses_builtin_panic(functions)) {
    panic_text = panic_report_text(panic_report, functions);
    if (consts_by_fn.empty()) {
      std::vector<ConstEntry> dummy;
      panic_addr = inject_panic_report(dummy, rodata, target, panic_text);
    } else {
      panic_addr = inject_panic_report(consts_by_fn[0], rodata, target,
                                       panic_text);
    }
    // Every function shares the same report address.
    for (size_t i = 1; i < consts_by_fn.size(); ++i) {
      ConstEntry c; c.tag = "str"; c.text = panic_text; c.addr = panic_addr;
      consts_by_fn[i].push_back(c);
    }
  }
  uint64_t newline_addr = target->vaddr + target->hdrsize + rodata.out.size();
  rodata.u8('\n'); rodata.u8(0);

  size_t code_offset = target->hdrsize + rodata.out.size();
  code_offset = (code_offset + (target->is64 ? 15 : 3)) &
                ~static_cast<size_t>(target->is64 ? 15 : 3);

  Emitter code;
  std::unique_ptr<KernelAmd64Backend> a64;
  std::unique_ptr<KernelBareAmd64Backend> b32;
  Backend* be = nullptr;
  if (bare) { b32.reset(new KernelBareAmd64Backend(code)); be = b32.get(); }
  else { a64.reset(new KernelAmd64Backend(code)); be = a64.get(); }
  be->set_heap(target->vaddr + kHeapOffset);
  if (osdev_table) be->set_osdev_table(osdev_table);

  // Startup stub: set up the stack on bare metal, then call the entry and
  // exit (syscall) or halt (cli;hlt;jmp .). `call` is patched after layout.
  if (bare) be->init_stack(target->vaddr + 0x10000);
  size_t startup_call = be->call_internal(0);
  if (bare) code.bytes({0xFA, 0xF4, 0xEB, 0xFE});
  else code.bytes({0xB8, 0x3C, 0x00, 0x00, 0x00, 0x48, 0x31, 0xFF,
                   0x0F, 0x05});

  std::map<std::string, size_t> fn_offsets;
  std::map<std::string, std::vector<size_t>> pc_offsets;
  std::vector<KernelPatch> patches;
  for (size_t i = 0; i < ordered.size(); ++i) {
    const Json& f = *ordered[i];
    std::string name = json_str(f, "name");
    fn_offsets[name] = code.out.size();
    int params = 0, locals = 0;
    const Json* p = json_get(f, "params");
    const Json* l = json_get(f, "locals");
    if (p && p->kind == Json::Kind::Int) params = static_cast<int>(p->i);
    if (l && l->kind == Json::Kind::Int) locals = static_cast<int>(l->i);
    be->prologue(params, locals);
    Translator tr(f, *be, consts_by_fn[i], newline_addr);
    tr.arch_name = target_name;
    tr.panic_report = panic_text;
    tr.panic_addr = panic_addr;
    tr.allow_kernel = true;
    tr.patches = &patches;
    tr.run();
    if (!tr.unsupported.empty()) {
      result.unsupported = name + ": " + tr.unsupported; return result;
    }
    // Tag the jump patches emitted by this function for pc lookup.
    for (size_t k = 0; k < patches.size(); ++k)
      if (!patches[k].is_call && patches[k].fn.empty())
        patches[k].fn = name;
    pc_offsets[name] = tr.pc_offsets;
  }
  const std::string& bad = bare ? b32->bad() : a64->bad();
  if (!bad.empty()) { result.unsupported = bad; return result; }

  // Patch all rel32 immediates now that the code layout is fixed.
  be->patch(startup_call, fn_offsets[json_str(*ordered[0], "name")]);
  for (const KernelPatch& pt : patches) {
    size_t dest = 0;
    if (pt.is_call) {
      auto it = fn_offsets.find(pt.fn);
      if (it == fn_offsets.end()) {
        // OP_CALL_METHOD carries only the short method name. Resolve it to
        // the monomorphised class method in this unit (static dispatch).
        std::string matched;
        for (const auto& kv : fn_offsets) {
          const std::string& key = kv.first;
          if (key.size() > pt.fn.size() &&
              key.compare(key.size() - pt.fn.size(), pt.fn.size(), pt.fn) == 0 &&
              key.compare(key.size() - pt.fn.size() - 2, 2, "::") == 0) {
            matched = key; break;
          }
        }
        if (!matched.empty()) it = fn_offsets.find(matched);
      }
      if (it == fn_offsets.end()) {
        result.unsupported = "call to unknown function " + pt.fn;
        return result;
      }
      dest = it->second;
    } else {
      auto it = pc_offsets.find(pt.fn);
      if (it == pc_offsets.end() || pt.pc < 0 ||
          static_cast<size_t>(pt.pc) >= it->second.size()) {
        result.unsupported = "jump to bad pc in " + pt.fn;
        return result;
      }
      dest = it->second[pt.pc];
    }
    if (pt.absolute) {
      be->patch_absolute(pt.imm, target->vaddr + code_offset + dest);
    } else {
      be->patch(pt.imm, dest);
    }
  }

  size_t total = code_offset + code.out.size();
  std::vector<uint8_t> image(total, 0);
  std::vector<uint8_t> header = build_elf_header(*target,
      target->vaddr + code_offset, total, code_offset,
      kHeapOffset + kHeapSize, true);
  std::copy(header.begin(), header.end(), image.begin());
  std::copy(rodata.out.begin(), rodata.out.end(),
            image.begin() + target->hdrsize);
  std::copy(code.out.begin(), code.out.end(), image.begin() + code_offset);
  result.bytes = std::move(image);
  result.code_size = code.out.size();
  result.rodata_size = rodata.out.size();
  return result;
}

bool write_file_bytes(const std::string& path,
                      const std::vector<uint8_t>& bytes) {
  std::FILE* f = std::fopen(path.c_str(), "wb");
  if (!f) return false;
  size_t n = std::fwrite(bytes.data(), 1, bytes.size(), f);
  std::fclose(f);
  return n == bytes.size();
}

bool write_file_text(const std::string& path, const std::string& text) {
  std::FILE* f = std::fopen(path.c_str(), "wb");
  if (!f) return false;
  size_t n = std::fwrite(text.data(), 1, text.size(), f);
  std::fclose(f);
  return n == text.size();
}

}  // namespace larkin

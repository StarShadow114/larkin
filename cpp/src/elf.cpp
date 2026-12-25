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
#include <memory>
#include <string>
#include <vector>

namespace larkin {

namespace {

// ---- ELF constants -------------------------------------------------------
constexpr uint16_t ET_EXEC = 2;
constexpr uint32_t PF_R = 4, PF_X = 1;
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
  virtual void exit() = 0;                     // RETURN / HALT
  virtual void add() = 0;                      // ADD
  virtual void sub() = 0;                      // SUB
  virtual void init_stack(uint64_t) {}         // bare-metal: sp is undefined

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
  void exit() override {
    mov_eax(60); e_.bytes({0x48, 0x31, 0xFF, 0x0F, 0x05});
  }
  void add() override { binary(0x48, 0x01, 0xD8); }
  void sub() override { binary(0x48, 0x29, 0xD8); }

 private:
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
  void exit() override { e_.bytes({0x31, 0xDB}); mov_eax(1); syscall(); }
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
  void exit() override { mov_imm(0, 0); mov_imm(8, 93); svc(); }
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
  void exit() override { mov_imm(0, 0); mov_imm(7, 1); svc(); }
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
  void exit() override {
    e_.u32(0xD503205F);            // wfe
    e_.u32(0x14000000);            // b . (never returns)
  }
  void init_stack(uint64_t addr) override {
    // QEMU starts EL1 code with an undefined sp. Park it in plain RAM
    // above the image. movz/movk with Rd=31 is xzr, so move via x3.
    mov_imm(3, addr);
    e_.u32(0x9100007F);            // mov sp, x3
  }

 private:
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
  void exit() override {
    e_.bytes({0xFA, 0xF4, 0xEB, 0xFE});  // cli; hlt; jmp .
  }
  void init_stack(uint64_t addr) override {
    e_.u8(0xBC);                   // mov esp, imm32
    e_.u32(static_cast<uint32_t>(addr));
  }

 private:
  void emit_char(unsigned char ch) {
    e_.u8(0xB0); e_.u8(ch);       // mov al, #ch
    e_.u8(0xEE);                  // out dx, al
  }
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
};

std::string fold_const(const Json& c) {
  std::string tag = json_str(c, "t");
  const Json* v = json_get(c, "v");
  if (!v) return "";
  if ((tag == "str" || tag == "long") && v->kind == Json::Kind::Str) return v->s;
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

struct Translator {
  const Json& fn;
  Backend& be;
  std::vector<ConstEntry>& consts;
  uint64_t newline_addr;
  std::string unsupported;
  std::vector<StackSlot> stack;

  Translator(const Json& f, Backend& b, std::vector<ConstEntry>& c, uint64_t nl)
      : fn(f), be(b), consts(c), newline_addr(nl) {}

  void fail(const std::string& reason) {
    if (unsupported.empty()) unsupported = reason;
  }
  StackSlot pop_slot() {
    if (stack.empty()) return {Slot::Other, 0, ""};
    StackSlot s = stack.back();
    stack.pop_back();
    return s;
  }

  void run() {
    const auto* code_arr = json_arr(fn, "code");
    const auto* consts_arr = json_arr(fn, "consts");
    if (!code_arr || !consts_arr) { fail("malformed function"); return; }
    for (const Json& iv : *code_arr) {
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
          if (c.tag == "fn") { fail("first-class function"); break; }
          be.push_addr(c.addr);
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
          } else fail("call " + arg1);
          break;
        }
        case 22:  // RETURN
        case 0:   // HALT
          be.exit(); break;
        case 26: case 27: case 28: case 29: case 30: case 31:
        case 35: case 36: case 37: case 38: case 39: case 40:
        case 41: case 42: case 43: case 44: case 45: {
          if (stack.size() < 2) { fail("stack underflow"); break; }
          pop_slot(); pop_slot();
          if (op == 26) be.add();
          else if (op == 27) be.sub();
          else fail("arithmetic opcode " + std::to_string(op));
          stack.push_back({Slot::Num, 0, ""});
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
                                   size_t total, size_t code_offset) {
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
    put_u32(h, p + 4, PF_R | PF_X);
    put_u64(h, p + 8, 0); put_u64(h, p + 16, t.vaddr);
    put_u64(h, p + 24, t.vaddr); put_u64(h, p + 32, total);
    put_u64(h, p + 40, total); put_u64(h, p + 48, 0x1000);
  } else {
    put_u32(h, p + 4, 0);
    put_u32(h, p + 8, static_cast<uint32_t>(t.vaddr));
    put_u32(h, p + 12, static_cast<uint32_t>(t.vaddr));
    put_u32(h, p + 16, static_cast<uint32_t>(total));
    put_u32(h, p + 20, static_cast<uint32_t>(total));
    put_u32(h, p + 24, PF_R | PF_X);
    put_u32(h, p + 28, 0x1000);
  }
  (void)code_offset;
  return h;
}

}  // namespace

ElfResult emit_elf(const std::vector<Json>& functions,
                   const std::string& entry_function,
                   const std::string& target_name) {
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
  Translator tr(*entry, *be, consts, newline_addr);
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

bool write_file_bytes(const std::string& path,
                      const std::vector<uint8_t>& bytes) {
  std::FILE* f = std::fopen(path.c_str(), "wb");
  if (!f) return false;
  size_t n = std::fwrite(bytes.data(), 1, bytes.size(), f);
  std::fclose(f);
  return n == bytes.size();
}

}  // namespace larkin

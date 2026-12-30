// Phase 3 — x86-64 ELF64 AOT backend for the C++ compiler line.
#ifndef LARKIN_ELF_HPP
#define LARKIN_ELF_HPP

#include <cstdint>
#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

struct ElfResult {
  std::vector<uint8_t> bytes;
  std::string unsupported;
  size_t code_size = 0;
  size_t rodata_size = 0;
};

// Translate the Function JSON produced by compile_unit() into a freestanding
// ELF executable. Linux targets: amd64, arm64, arm32, amd32. Bare-metal
// targets (Phase 4): bare-arm64 (QEMU virt, PL011) and bare-amd64 (multiboot,
// COM1). No linker, assembler or libc is used: ELF headers, program header
// and machine code are emitted byte by byte.
ElfResult emit_elf(const std::vector<Json>& functions,
                   const std::string& entry_function = "main",
                   const std::string& target = "amd64",
                   const std::string& panic_report = "");

// Phase 5 — emit an ELF64 ET_REL relocatable object for x86-64 (SysV ABI).
// Unlike emit_elf this is meant to be linked with the system C toolchain:
// the object exports `larkin_main`, refers to string constants through
// R_X86_64_64 relocations against .rodata, and to `extern "C" fn`
// declarations through R_X86_64_PLT32 relocations. That gives the C/C++
// interop path a real linker while every other target stays zero-dependency.
ElfResult emit_obj(const std::vector<Json>& functions,
                   const std::string& entry_function = "main");

// Phase 6 — multi-function linked kernel subset. Unlike emit_elf (one
// function, compile-time folded constants) this links every compiled Larkin
// function into one image with a real stack frame, local slots, internal
// `call rel32`, conditional/unconditional `jmp rel32` and arithmetic /
// comparison opcodes. Targets: "amd64" (Linux syscall) and "bare-amd64"
// (multiboot, COM1). Other targets report `unsupported` rather than faking it.
ElfResult emit_kernel(const std::vector<Json>& functions,
                      const std::string& entry_function = "main",
                      const std::string& target = "amd64",
                      const std::string& panic_report = "");

// --asm (GCC -S style): render the AOT code path as target assembly text.
// The same Translator drives a textual backend, so the listing is derived
// from the compiled unit rather than post-processed from ELF bytes.
struct AsmResult {
  std::string text;
  std::string unsupported;
  size_t instructions = 0;
};
AsmResult emit_asm(const std::vector<Json>& functions,
                   const std::string& entry_function = "main",
                   const std::string& target = "amd64");

bool write_file_bytes(const std::string& path, const std::vector<uint8_t>& bytes);
bool write_file_text(const std::string& path, const std::string& text);

}  // namespace larkin
#endif  // LARKIN_ELF_HPP

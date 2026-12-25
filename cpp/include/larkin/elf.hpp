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
                   const std::string& target = "amd64");

bool write_file_bytes(const std::string& path, const std::vector<uint8_t>& bytes);

}  // namespace larkin
#endif  // LARKIN_ELF_HPP

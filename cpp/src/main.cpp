// larkin-cpp — 0.3.1-Snapshot1-Phase5 command line entry point.
// Subcommands: --version, dump-tokens, dump-ast, check, dump-unit,
// emit-elf, emit-elf-targets, emit-obj, emit-kernel.
#include <cstdio>
#include <string>
#include <vector>

#include "larkin/checker.hpp"
#include "larkin/codegen.hpp"
#include "larkin/core.hpp"
#include "larkin/elf.hpp"
#include "larkin/lexer.hpp"
#include "larkin/parser.hpp"

#ifndef LARKIN_CPP_VERSION
#define LARKIN_CPP_VERSION "0.3.1-Snapshot1-Phase7"
#endif

namespace {

using larkin::DiagnosticBag;
using larkin::Json;
using larkin::Token;

std::string pad(const std::string& s, int width) {
  std::string out = s;
  while (static_cast<int>(out.size()) < width) out += ' ';
  return out;
}

std::string stem(const std::string& path) {
  size_t slash = path.find_last_of('/');
  std::string base = slash == std::string::npos ? path : path.substr(slash + 1);
  size_t dot = base.find_last_of('.');
  return dot == std::string::npos ? base : base.substr(0, dot);
}

struct Frontend {
  bool ok = false;
  std::vector<Token> tokens;
  larkin::ParseResult parse;
  std::string path;
  std::string module_path;
};

Frontend load(const std::string& path) {
  Frontend f;
  f.path = path;
  f.module_path = stem(path);
  bool read_ok = false;
  std::string source = larkin::read_file(path, read_ok);
  if (!read_ok) {
    std::fprintf(stderr, "error: cannot read %s\n", path.c_str());
    return f;
  }
  DiagnosticBag bag;
  f.tokens = larkin::tokenize(source, path, bag);
  if (bag.has_errors()) {
    Json j = Json::object();
    j.add("error", Json::string("lexical diagnostics"));
    std::printf("%s\n", j.dump(2).c_str());
    return f;
  }
  f.parse = larkin::parse_source(f.tokens, path, f.module_path);
  if (!f.parse.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(f.parse.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return f;
  }
  if (!f.parse.diagnostics.empty()) {
    Json j = Json::object();
    j.add("error", Json::string("parse diagnostics"));
    std::printf("%s\n", j.dump(2).c_str());
    return f;
  }
  f.ok = true;
  return f;
}

int cmd_dump_tokens(const std::string& path, bool as_json) {
  bool ok = false;
  std::string source = larkin::read_file(path, ok);
  if (!ok) {
    std::fprintf(stderr, "error: cannot read %s\n", path.c_str());
    return 1;
  }
  DiagnosticBag bag;
  std::vector<Token> tokens = larkin::tokenize(source, path, bag);
  if (as_json) {
    std::printf("%s\n", larkin::tokens_to_json(tokens, bag).dump(2).c_str());
    return 0;
  }
  if (bag.has_errors()) {
    for (const auto& d : bag.items)
      std::fprintf(stderr, "%s at %d:%d\n", d.code.c_str(),
                   d.span.start_line, d.span.start_col);
    return 1;
  }
  std::printf("%s %s %s TEXT\n", pad("KIND", 12).c_str(),
              pad("SPAN", 16).c_str(), pad("VALUE", 24).c_str());
  for (const Token& tok : tokens) {
    if (tok.kind == "NEWLINE") continue;
    std::string loc = std::to_string(tok.span.start_line) + ":" +
                      std::to_string(tok.span.start_col);
    std::printf("%s %s %s %s\n", pad(tok.kind, 12).c_str(),
                pad(loc, 16).c_str(),
                pad(larkin::py_repr(tok.value), 24).c_str(),
                tok.text.c_str());
  }
  return 0;
}

int cmd_dump_ast(const std::string& path) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  std::printf("%s\n", larkin::dump_ast_json(f.parse.module).c_str());
  return 0;
}

int cmd_check(const std::string& path) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  Json j = Json::object();
  j.add("module", Json::string(f.module_path));
  j.add("checked", Json::boolean(c.unsupported.empty()));
  j.add("annotations", Json::integer(static_cast<int64_t>(c.annotations.size())));
  j.add("globals", Json::integer(static_cast<int64_t>(c.globals.size())));
  if (!c.unsupported.empty())
    j.add("unsupported", Json::string(c.unsupported));
  std::printf("%s\n", j.dump(2).c_str());
  return c.unsupported.empty() ? 0 : 2;
}

int cmd_dump_unit(const std::string& path) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  larkin::UnitResult u = larkin::compile_unit(f.parse.module, f.module_path, c);
  if (!u.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(u.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  Json arr = Json::array();
  for (auto& fn : u.functions) arr.push(std::move(fn));
  Json j = Json::object();
  j.add("functions", std::move(arr));
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

int cmd_emit_elf(const std::string& path, const std::string& out_path,
                 const std::string& target) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  larkin::UnitResult u = larkin::compile_unit(f.parse.module, f.module_path, c);
  if (!u.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(u.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  larkin::ElfResult e = larkin::emit_elf(u.functions, "main", target);
  if (!e.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(e.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  std::string out_file = out_path.empty() ? f.module_path + ".elf" : out_path;
  if (!larkin::write_file_bytes(out_file, e.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  Json j = Json::object();
  j.add("output", Json::string(out_file));
  j.add("target", Json::string(target));
  j.add("format", Json::string(
      target == "arm32" || target == "amd32" || target == "bare-amd64"
          ? "ELF32 ET_EXEC" : "ELF64 ET_EXEC"));
  j.add("bytes", Json::integer(static_cast<int64_t>(e.bytes.size())));
  j.add("code_bytes", Json::integer(static_cast<int64_t>(e.code_size)));
  j.add("rodata_bytes", Json::integer(static_cast<int64_t>(e.rodata_size)));
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

int cmd_emit_obj(const std::string& path, const std::string& out_path) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  larkin::UnitResult u = larkin::compile_unit(f.parse.module, f.module_path, c);
  if (!u.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(u.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  larkin::ElfResult e = larkin::emit_obj(u.functions, "main");
  if (!e.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(e.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  std::string out_file = out_path.empty() ? f.module_path + ".o" : out_path;
  if (!larkin::write_file_bytes(out_file, e.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  Json j = Json::object();
  j.add("output", Json::string(out_file));
  j.add("format", Json::string("ELF64 ET_REL / EM_X86_64"));
  j.add("exported", Json::string("larkin_main"));
  j.add("bytes", Json::integer(static_cast<int64_t>(e.bytes.size())));
  j.add("code_bytes", Json::integer(static_cast<int64_t>(e.code_size)));
  j.add("rodata_bytes", Json::integer(static_cast<int64_t>(e.rodata_size)));
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

int cmd_emit_kernel(const std::string& path, const std::string& out_path,
                    const std::string& target) {
  Frontend f = load(path);
  if (!f.ok) return f.parse.unsupported.empty() ? 1 : 2;
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  larkin::UnitResult u = larkin::compile_unit(f.parse.module, f.module_path, c);
  if (!u.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(u.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  larkin::ElfResult e = larkin::emit_kernel(u.functions, "main", target);
  if (!e.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(e.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  std::string out_file = out_path.empty()
      ? f.module_path + (target == "bare-amd64" ? "-bare.elf" : "-kernel.elf")
      : out_path;
  if (!larkin::write_file_bytes(out_file, e.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  Json j = Json::object();
  j.add("output", Json::string(out_file));
  j.add("target", Json::string(target));
  j.add("functions", Json::integer(static_cast<int64_t>(u.functions.size())));
  j.add("format", Json::string(target == "bare-amd64"
                                   ? "ELF32 ET_EXEC multiboot"
                                   : "ELF64 ET_EXEC"));
  j.add("bytes", Json::integer(static_cast<int64_t>(e.bytes.size())));
  j.add("code_bytes", Json::integer(static_cast<int64_t>(e.code_size)));
  j.add("rodata_bytes", Json::integer(static_cast<int64_t>(e.rodata_size)));
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

void usage() {
  std::fprintf(stderr,
      "larkin-cpp %s — C++ compiler line (Phase 7)\n"
      "usage: larkin-cpp --version\n"
      "       larkin-cpp dump-tokens [--json] FILE\n"
      "       larkin-cpp dump-ast FILE\n"
      "       larkin-cpp check FILE\n"
      "       larkin-cpp dump-unit FILE\n"
      "       larkin-cpp emit-elf FILE [-o OUT] [--target amd64|arm64|arm32|amd32|bare-arm64|bare-amd64]\n"
      "       larkin-cpp emit-elf-targets\n"
      "       larkin-cpp emit-obj FILE [-o OUT]\n"
      "       larkin-cpp emit-kernel FILE [-o OUT] [--target amd64|bare-amd64]\n",
      LARKIN_CPP_VERSION);
}

}  // namespace

int main(int argc, char** argv) {
  std::vector<std::string> args(argv + 1, argv + argc);
  if (args.empty()) { usage(); return 2; }
  if (args[0] == "--version" || args[0] == "-V") {
    std::printf("larkin-cpp %s\n", LARKIN_CPP_VERSION);
    return 0;
  }
  if (args[0] == "emit-elf-targets") {
    Json arr = Json::array();
    const char* names[] = {"amd64", "arm64", "arm32", "amd32",
                           "bare-arm64", "bare-amd64"};
    const char* machines[] = {"EM_X86_64", "EM_AARCH64", "EM_ARM", "EM_386",
                              "EM_AARCH64", "EM_386"};
    const char* classes[] = {"ELF64", "ELF64", "ELF32", "ELF32",
                             "ELF64", "ELF32"};
    const char* kinds[] = {"linux", "linux", "linux", "linux",
                           "bare-metal", "bare-metal"};
    const char* boots[] = {"", "", "", "",
                           "qemu-system-aarch64 -M virt -kernel",
                           "qemu-system-x86_64 -kernel"};
    for (int i = 0; i < 6; ++i) {
      Json t = Json::object();
      t.add("name", Json::string(names[i]));
      t.add("class", Json::string(classes[i]));
      t.add("machine", Json::string(machines[i]));
      t.add("kind", Json::string(kinds[i]));
      if (boots[i][0]) t.add("qemu", Json::string(boots[i]));
      arr.push(std::move(t));
    }
    Json j = Json::object();
    j.add("targets", std::move(arr));
    std::printf("%s\n", j.dump(2).c_str());
    return 0;
  }
  if (args[0] == "dump-tokens") {
    bool as_json = false;
    std::string path;
    for (size_t i = 1; i < args.size(); ++i) {
      if (args[i] == "--json") as_json = true;
      else path = args[i];
    }
    if (path.empty()) { usage(); return 2; }
    return cmd_dump_tokens(path, as_json);
  }
  if (args[0] == "emit-kernel") {
    if (args.size() < 2) { usage(); return 2; }
    std::string out, target = "amd64";
    for (size_t i = 2; i + 1 < args.size(); ++i) {
      if (args[i] == "-o") out = args[i + 1];
      if (args[i] == "--target") target = args[i + 1];
    }
    return cmd_emit_kernel(args[1], out, target);
  }
  if (args[0] == "emit-obj") {
    if (args.size() < 2) { usage(); return 2; }
    std::string out;
    for (size_t i = 2; i + 1 < args.size(); ++i)
      if (args[i] == "-o") out = args[i + 1];
    return cmd_emit_obj(args[1], out);
  }
  if (args[0] == "dump-ast" || args[0] == "check" || args[0] == "dump-unit" ||
      args[0] == "emit-elf") {
    if (args.size() < 2) { usage(); return 2; }
    if (args[0] == "dump-ast") return cmd_dump_ast(args[1]);
    if (args[0] == "check") return cmd_check(args[1]);
    if (args[0] == "dump-unit") return cmd_dump_unit(args[1]);
    std::string out, target = "amd64";
    for (size_t i = 2; i + 1 < args.size(); ++i) {
      if (args[i] == "-o") out = args[i + 1];
      if (args[i] == "--target") target = args[i + 1];
    }
    return cmd_emit_elf(args[1], out, target);
  }
  usage();
  return 2;
}

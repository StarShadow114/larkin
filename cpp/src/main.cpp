// larkin-cpp — 0.3.1-Snapshot1-Phase8 command line entry point.
// Subcommands: --version, run, compile, build, task, dump-tokens, dump-ast,
// check, dump-unit, emit-elf, emit-elf-targets, emit-obj, emit-kernel.
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "larkin/checker.hpp"
#include "larkin/codegen.hpp"
#include "larkin/core.hpp"
#include "larkin/diag.hpp"
#include "larkin/elf.hpp"
#include "larkin/lexer.hpp"
#include "larkin/macros.hpp"
#include "larkin/parser.hpp"
#include "larkin/project.hpp"
#include "larkin/incremental.hpp"

#ifndef LARKIN_CPP_VERSION
#define LARKIN_CPP_VERSION "0.3.1-Snapshot1-Phase8"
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

struct Options {
  std::string lang = "en";
  std::string color = "auto";
  std::vector<std::string> expected;
};
Options g_opts;
std::string g_argv0;
bool g_expected_ok = false;

// Locate the bilingual message tables: explicit env var, then walking up
// from the executable and the working directory.
std::string messages_dir() {
  const char* env = std::getenv("LARKIN_MESSAGES");
  if (env && *env) return env;
  std::vector<std::string> bases;
  if (!g_argv0.empty()) {
    size_t slash = g_argv0.find_last_of('/');
    if (slash != std::string::npos) bases.push_back(g_argv0.substr(0, slash));
  }
  bases.push_back(".");
  for (const std::string& base : bases) {
    std::string dir = base;
    for (int i = 0; i < 8; ++i) {
      bool ok = false;
      larkin::read_file(dir + "/messages/en.yml", ok);
      if (ok) return dir + "/messages";
      size_t pos = dir.find_last_of('/');
      if (pos == std::string::npos || pos == 0) break;
      dir = dir.substr(0, pos);
    }
  }
  return "messages";
}

larkin::Renderer make_renderer() {
  larkin::MessageTable t;
  t.load(g_opts.lang, messages_dir());
  return larkin::Renderer(t, g_opts.color, isatty(2) != 0);
}

int report_bag(const larkin::DiagnosticBag& bag) {
  int errors = larkin::report(bag, g_opts.lang, messages_dir(), g_opts.color,
                              g_opts.expected);
  if (errors == 0 && !bag.items.empty()) g_expected_ok = true;
  return errors;
}

// Rust-style R0006 text baked into the AOT image by emit_elf/emit_kernel.
// The panic message is substituted at compile time from the constant pool.
std::string panic_report_template() {
  larkin::Renderer r = make_renderer();
  std::string text = r.render_runtime_error(
      "R0006", larkin::Span{}, {},
      {{"msg", larkin::Json::string("{{LARKIN_PANIC_MSG}}")}});
  return text + "\n";
}

struct Frontend {
  bool ok = false;
  std::vector<Token> tokens;
  larkin::ParseResult parse;
  std::string path;
  std::string module_path;
};

Frontend load(const std::string& path, bool quiet_errors = false) {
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
  larkin::MacroTable macros;
  std::string cleaned = larkin::preprocess(source, path, macros);
  f.tokens = larkin::expand_tokens(larkin::tokenize(cleaned, path, bag), macros);
  if (bag.has_errors()) {
    report_bag(bag);  // human-readable coloured diagnostics on stderr
    Json j = Json::object();
    j.add("error", Json::string("lexical diagnostics"));
    std::fprintf(quiet_errors ? stderr : stdout, "%s\n", j.dump(2).c_str());
    return f;
  }
  f.parse = larkin::parse_source(f.tokens, path, f.module_path);
  if (!f.parse.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(f.parse.unsupported));
    std::fprintf(quiet_errors ? stderr : stdout, "%s\n", j.dump(2).c_str());
    return f;
  }
  if (!f.parse.diagnostics.empty()) {
    DiagnosticBag db;
    for (const auto& d : f.parse.diagnostics) db.items.push_back(d);
    report_bag(db);  // coloured, bilingual, on stderr
    Json j = Json::object();
    j.add("error", Json::string("parse diagnostics"));
    Json arr = Json::array();
    for (const auto& d : f.parse.diagnostics)
      arr.push(Json::string(d.code + " @" + std::to_string(d.span.start_line) +
                            ":" + std::to_string(d.span.start_col)));
    j.add("diagnostics", arr);
    std::fprintf(quiet_errors ? stderr : stdout, "%s\n", j.dump(2).c_str());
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
  if (bag.has_errors()) { report_bag(bag); return 1; }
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
  if (!f.ok) return g_expected_ok ? 0 : (f.parse.unsupported.empty() ? 1 : 2);
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  Json j = Json::object();
  j.add("module", Json::string(f.module_path));
  j.add("checked", Json::boolean(c.unsupported.empty()));
  j.add("annotations", Json::integer(static_cast<int64_t>(c.annotations.size())));
  j.add("globals", Json::integer(static_cast<int64_t>(c.globals.size())));
  if (!c.unsupported.empty())
    j.add("unsupported", Json::string(c.unsupported));
  if (!c.diagnostics.empty()) {
    larkin::Renderer r = make_renderer();
    std::vector<larkin::DiagnosticFull> ds;
    bool all_expected = true;
    for (const auto& diag : c.diagnostics) {
      larkin::DiagnosticFull d = larkin::lift_one(diag);
      d.expected = std::find(g_opts.expected.begin(), g_opts.expected.end(),
                             diag.code) != g_opts.expected.end();
      if (!d.expected && r.severity(d) == "error") all_expected = false;
      if (diag.code == "W0001")
        d.notes.push_back(larkin::DiagNote{"unused_binding_note", {}});
      ds.push_back(d);
    }
    g_expected_ok = all_expected;
    std::fprintf(stderr, "%s\n", r.render_all(ds).c_str());
    std::string foot = r.footer(ds);
    if (!foot.empty()) std::fprintf(stderr, "%s\n", foot.c_str());
  }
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
  larkin::ElfResult e = larkin::emit_elf(u.functions, "main", target, panic_report_template());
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

// `run` compiles the module through the same frontend as emit-kernel and
// executes the resulting native ELF. Standard output is exactly the program's
// own output, so it can be compared byte-for-byte with the Python VM's `run`.
// LARKIN_RUN_PREFIX lets a foreign-architecture host (e.g. an AArch64 runner)
// execute the amd64 image through qemu-x86_64.
std::string shell_quote(const std::string& s) {
  std::string out = "'";
  for (char c : s) {
    if (c == '\'') out += "'\\''";
    else out += c;
  }
  return out + "'";
}

// ---- Shared compile pipeline for run / compile / build -------------------
struct BuildOutcome {
  bool ok = false;
  larkin::ElfResult elf;
  std::string error;
  size_t functions = 0;
};

// 1:1 with larkin/build.py's per-unit pipeline (frontend → checker → codegen).
// The returned vector is the serialisable unit object used by the cache.
std::vector<Json> compile_functions(const std::string& path,
                                    std::string& error) {
  Frontend f = load(path, true);
  if (!f.ok) {
    error = f.parse.unsupported.empty() ? "frontend error" : f.parse.unsupported;
    return {};
  }
  larkin::CheckResult c = larkin::check_module(f.parse.module, f.module_path);
  if (!c.unsupported.empty()) { error = c.unsupported; return {}; }
  larkin::UnitResult u = larkin::compile_unit(f.parse.module, f.module_path, c);
  if (!u.unsupported.empty()) { error = u.unsupported; return {}; }
  return u.functions;
}

larkin::ElfResult emit_functions(const std::vector<Json>& functions,
                                 const std::string& target) {
  if (target == "amd64" || target == "bare-amd64")
    return larkin::emit_kernel(functions, "main", target,
                               panic_report_template());
  return larkin::emit_elf(functions, "main", target,
                          panic_report_template());
}

BuildOutcome compile_source(const std::string& path, const std::string& target) {
  BuildOutcome r;
  std::string error;
  std::vector<Json> fs = compile_functions(path, error);
  if (!error.empty() || fs.empty()) {
    r.error = error.empty() ? "no compiled functions" : error;
    return r;
  }
  larkin::ElfResult e = emit_functions(fs, target);
  if (!e.unsupported.empty()) { r.error = e.unsupported; return r; }
  r.ok = true;
  r.elf = std::move(e);
  r.functions = fs.size();
  return r;
}

void print_build_json(const std::string& out_file, const std::string& target,
                      const BuildOutcome& r) {
  Json j = Json::object();
  j.add("output", Json::string(out_file));
  j.add("target", Json::string(target));
  j.add("functions", Json::integer(static_cast<int64_t>(r.functions)));
  j.add("bytes", Json::integer(static_cast<int64_t>(r.elf.bytes.size())));
  std::printf("%s\n", j.dump(2).c_str());
}

// compile FILE|DIR [-o OUT] [--target T]: emit a real ELF, never execute it.
int cmd_compile(const std::string& path, const std::string& out_path,
                const std::string& target, bool asm_mode) {
  std::string src = path;
  if (larkin::is_dir_path(path)) {
    larkin::ProjectConfig p = larkin::load_project(path);
    if (!p.found) { std::fprintf(stderr, "error: %s\n", p.error.c_str()); return 1; }
    src = (p.root == "." ? p.entry : p.root + "/" + p.entry);
  }
  if (asm_mode) {
    std::string error;
    std::vector<Json> fs = compile_functions(src, error);
    if (!error.empty() || fs.empty()) {
      std::fprintf(stderr, "unsupported: %s\n",
                   error.empty() ? "no compiled functions" : error.c_str());
      return 2;
    }
    larkin::AsmResult a = larkin::emit_asm(fs, "main", target);
    if (!a.unsupported.empty()) {
      std::fprintf(stderr, "unsupported: %s\n", a.unsupported.c_str());
      return 2;
    }
    std::string out_file = out_path.empty()
        ? (src.substr(0, src.find_last_of('.')) + ".s") : out_path;
    if (!larkin::write_file_text(out_file, a.text)) {
      std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
      return 1;
    }
    Json j = Json::object();
    j.add("output", Json::string(out_file));
    j.add("target", Json::string(target));
    j.add("functions", Json::integer(static_cast<int64_t>(fs.size())));
    j.add("instructions", Json::integer(static_cast<int64_t>(a.instructions)));
    std::printf("%s\n", j.dump(2).c_str());
    return 0;
  }
  BuildOutcome r = compile_source(src, target);
  if (!r.ok) {
    std::fprintf(stderr, "unsupported: %s\n", r.error.c_str());
    return 2;
  }
  std::string out_file = out_path.empty()
      ? (src.substr(0, src.find_last_of('.')) + ".elf")
      : out_path;
  if (!larkin::write_file_bytes(out_file, r.elf.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  chmod(out_file.c_str(), 0755);
  print_build_json(out_file, target, r);
  return 0;
}

// build [DIR] [-o OUT] [--target T] [--verbose] [--bare]:
// 1:1 with larkin/cli.py::_cmd_build's use of .config.lk + BuildCache, with
// the C++ line's own compiled-unit objects.
int cmd_build(const std::string& root, const std::string& out_path,
              const std::string& target, bool verbose, bool bare,
              bool target_explicit) {
  larkin::ProjectConfig p = larkin::load_project(root);
  if (!p.found) { std::fprintf(stderr, "error: %s\n", p.error.c_str()); return 1; }
  std::string src = (p.root == "." ? p.entry : p.root + "/" + p.entry);
  std::string real_target = target_explicit ? target
                            : (bare ? p.bare_target : target);

  larkin::BuildCache cache(p, LARKIN_CPP_VERSION);
  std::string manifest_warning = cache.load_manifest();
  if (verbose && !manifest_warning.empty())
    std::fprintf(stderr, "%s\n", manifest_warning.c_str());
  bool hash_ok = false;
  std::string source_hash = larkin::sha256_file(src, hash_ok);
  if (!hash_ok) { std::fprintf(stderr, "error: cannot read %s\n", src.c_str());
                  return 1; }
  std::map<std::string, std::string> deps;  // single-unit C++ line (honest)
  std::string key = cache.compute_key(p.entry, source_hash, deps);

  std::string reason;
  std::vector<Json> functions;
  bool hit = false;
  if (cache.enabled()) {
    const Json* rec = cache.unit_record(p.entry);
    const Json* rec_key = rec ? rec->get("key") : nullptr;
    if (!rec) reason = "no cached entry";
    else if (!rec_key || rec_key->s != key) reason = "source changed";
    else {
      std::string w;
      hit = cache.load_object(key, functions, w);
      if (!hit) reason = w.empty() ? "cached object missing or corrupt" : w;
    }
  } else reason = "cache disabled";

  if (!hit) {
    std::string error;
    functions = compile_functions(src, error);
    if (!error.empty() || functions.empty()) {
      std::fprintf(stderr, "unsupported: %s\n",
                   error.empty() ? "no compiled functions" : error.c_str());
      return 2;
    }
    cache.set_unit_record(p.entry, key, source_hash, deps);
    cache.store_object(key, functions);
    cache.save_manifest();
  }
  if (verbose) {
    std::fprintf(stderr, "%s: %s%s\n", p.entry.c_str(),
                 hit ? "cache hit" : "cache miss",
                 reason.empty() ? "" : (" (" + reason + ")").c_str());
  }

  larkin::ElfResult e = emit_functions(functions, real_target);
  if (!e.unsupported.empty()) {
    std::fprintf(stderr, "unsupported: %s\n", e.unsupported.c_str());
    return 2;
  }
  std::string out_file = out_path.empty()
      ? (p.root == "." ? p.output : p.root + "/" + p.output)
      : out_path;
  size_t slash = out_file.find_last_of('/');
  if (slash != std::string::npos) mkdir(out_file.substr(0, slash).c_str(), 0755);
  if (!larkin::write_file_bytes(out_file, e.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  chmod(out_file.c_str(), 0755);

  Json j = Json::object();
  j.add("project", Json::string(p.name));
  j.add("config", Json::string(p.config_path));
  j.add("entry", Json::string(p.entry));
  j.add("output", Json::string(out_file));
  j.add("target", Json::string(real_target));
  j.add("cache", Json::string(cache.enabled() ? (hit ? "hit" : "miss")
                                              : "disabled"));
  j.add("functions", Json::integer(static_cast<int64_t>(functions.size())));
  j.add("bytes", Json::integer(static_cast<int64_t>(e.bytes.size())));

  // Bare-metal: boot with the QEMU command declared in .config.lk when the
  // emulator is available; otherwise report an honest skip.
  if (bare && !p.bare_qemu.empty()) {
    std::string qprog = p.bare_qemu.substr(0, p.bare_qemu.find(' '));
    std::string probe = "command -v " + qprog + " >/dev/null 2>&1";
    if (std::system(probe.c_str()) == 0) {
      std::string cmd = p.bare_qemu;
      size_t ph = cmd.find("{elf}");
      if (ph != std::string::npos)
        cmd.replace(ph, 5, shell_quote(out_file));
      // Capture serial output to a log: QEMU writes to stdout, which would
      // otherwise corrupt the JSON build report.
      std::string log = "/tmp/larkin-cpp-qemu-" +
                        std::to_string(static_cast<long>(getpid())) + ".log";
      std::fflush(stdout);
      int status = std::system(("timeout 20 " + cmd + " > " +
                                shell_quote(log) + " 2>&1").c_str());
      int rc = (status >= 0 && WIFEXITED(status)) ? WEXITSTATUS(status) : -1;
      // A halting kernel keeps QEMU alive until `timeout` fires (124): that
      // is the expected boot path, not a failure.
      j.add("qemu", Json::string(rc == 0 ? "booted"
                                : rc == 124 ? "booted (halt timeout)"
                                            : "boot failed"));
      bool log_ok = false;
      std::string serial = larkin::read_file(log, log_ok);
      if (log_ok && !serial.empty()) {
        size_t nl = serial.find('\n');
        j.add("serial", Json::string(serial.substr(0, nl)));
      }
      std::remove(log.c_str());
    } else {
      j.add("qemu", Json::string("skipped (" + qprog + " not installed)"));
    }
  }
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

// task [NAME|--list] [ARGS...]: mirror larkin/cli.py _cmd_task.
int cmd_task(const std::vector<std::string>& args) {
  larkin::ProjectConfig p = larkin::load_project("");
  if (!p.found) { std::fprintf(stderr, "error: %s\n", p.error.c_str()); return 1; }
  bool list = args.empty();
  std::string name;
  std::vector<std::string> extra;
  for (const std::string& a : args) {
    if (a == "--list" || a == "-l") list = true;
    else if (name.empty()) name = a;
    else extra.push_back(a);
  }
  if (list || name.empty()) {
    if (p.tasks.empty()) { std::printf("no tasks declared in the project config\n");
                           return 0; }
    std::printf("Available tasks:\n");
    for (const auto& kv : p.tasks)
      std::printf("  %s%s%s\n", kv.first.c_str(),
                  kv.second.description.empty() ? "" : "  # ",
                  kv.second.description.c_str());
    return 0;
  }
  auto it = p.tasks.find(name);
  if (it == p.tasks.end()) {
    std::string avail;
    for (const auto& kv : p.tasks) {
      if (!avail.empty()) avail += ", ";
      avail += kv.first;
    }
    if (avail.empty()) avail = "none";
    std::fprintf(stderr, "error: unknown task '%s' (available: %s)\n",
                 name.c_str(), avail.c_str());
    return 1;
  }
  std::string command = it->second.command;
  for (const std::string& e : extra) command += " " + shell_quote(e);
  char* cwd_buf = getcwd(nullptr, 0);
  std::string cwd = cwd_buf ? cwd_buf : ".";
  if (cwd_buf) free(cwd_buf);
  if (chdir(p.root.c_str()) != 0) {
    std::fprintf(stderr, "error: cannot enter %s\n", p.root.c_str());
    return 1;
  }
  std::fflush(stdout);
  int status = std::system(command.c_str());
  if (chdir(cwd.c_str()) != 0) {
    std::fprintf(stderr, "warning: cannot restore cwd %s\n", cwd.c_str());
  }
  if (status < 0 || !WIFEXITED(status)) return 1;
  return WEXITSTATUS(status);
}

int cmd_run(const std::string& path, const std::string& out_path,
            const std::string& target) {
  if (target != "amd64") {
    std::fprintf(stderr,
        "error: run target %s cannot execute natively; use emit-elf / emit-kernel with QEMU\n",
        target.c_str());
    return 2;
  }
  std::string src = path;
  if (larkin::is_dir_path(path)) {
    larkin::ProjectConfig p = larkin::load_project(path);
    if (!p.found) { std::fprintf(stderr, "error: %s\n", p.error.c_str()); return 1; }
    src = (p.root == "." ? p.entry : p.root + "/" + p.entry);
  }
  BuildOutcome r = compile_source(src, target);
  if (!r.ok) {
    std::fprintf(stderr, "unsupported: %s\n", r.error.c_str());
    return 2;
  }
  bool keep = !out_path.empty();
  std::string out_file = keep
      ? out_path
      : "/tmp/larkin-cpp-run-" + std::to_string(static_cast<long>(getpid())) + ".elf";
  if (!larkin::write_file_bytes(out_file, r.elf.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  if (chmod(out_file.c_str(), 0755) != 0) {
    std::fprintf(stderr, "error: cannot chmod %s\n", out_file.c_str());
    if (!keep) std::remove(out_file.c_str());
    return 1;
  }
  std::string cmd = shell_quote(out_file);
  const char* prefix = std::getenv("LARKIN_RUN_PREFIX");
  if (prefix && *prefix) cmd = std::string(prefix) + " " + cmd;
  std::fflush(stdout);
  int status = std::system(cmd.c_str());
  if (!keep) std::remove(out_file.c_str());
  if (status < 0 || !WIFEXITED(status)) return 1;
  return WEXITSTATUS(status);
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
  larkin::ElfResult e = larkin::emit_kernel(u.functions, "main", target, panic_report_template());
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


// emit-kernel-unit UNIT.json [-o OUT] [--target amd64|bare-amd64]:
// consume a bytecode unit (e.g. produced by the Python 0.2.5 oracle) so
// opcodes the C++ front-end does not yet emit can still be differentially
// verified against the frozen VM.
int cmd_emit_kernel_unit(const std::string& path, const std::string& out_path,
                         const std::string& target) {
  bool ok = false;
  std::string text = larkin::read_file(path, ok);
  if (!ok) { std::fprintf(stderr, "error: cannot read %s\n", path.c_str());
             return 1; }
  bool parsed = false;
  Json root = larkin::parse_json(text, parsed);
  if (!parsed) { std::fprintf(stderr, "error: invalid JSON in %s\n",
                              path.c_str()); return 1; }
  const Json* arr = root.get("functions");
  if (!arr || arr->kind != Json::Kind::Array) {
    std::fprintf(stderr, "error: no functions array in %s\n", path.c_str());
    return 1;
  }
  std::vector<Json> functions;
  for (const Json& f : arr->arr) functions.push_back(f);
  larkin::ElfResult e = larkin::emit_kernel(functions, "main", target, panic_report_template());
  if (!e.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(e.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;
  }
  std::string out_file = out_path.empty()
      ? path + (target == "bare-amd64" ? "-bare.elf" : "-kernel.elf")
      : out_path;
  if (!larkin::write_file_bytes(out_file, e.bytes)) {
    std::fprintf(stderr, "error: cannot write %s\n", out_file.c_str());
    return 1;
  }
  chmod(out_file.c_str(), 0755);
  Json j = Json::object();
  j.add("output", Json::string(out_file));
  j.add("target", Json::string(target));
  j.add("bytes", Json::integer(static_cast<int64_t>(e.bytes.size())));
  std::printf("%s\n", j.dump(2).c_str());
  return 0;
}

// larkin-cpp new NAME [-d DIR]: create a project skeleton whose
// authoritative config uses the `*.config.lk` suffix (not a fixed filename).
int cmd_new(const std::vector<std::string>& args) {
  std::string name, dir = ".";
  for (size_t i = 0; i < args.size(); ++i) {
    if (args[i] == "-d" && i + 1 < args.size()) dir = args[++i];
    else if (name.empty()) name = args[i];
  }
  if (name.empty() || name == "." || name == ".." ||
      name.find('/') != std::string::npos ||
      name.find('\\') != std::string::npos) {
    std::fprintf(stderr, "error: invalid project name: %s\n", name.c_str());
    return 2;
  }
  std::string root = dir + "/" + name;
  std::string cfg = root + "/" + name + ".config.lk";
  struct stat st{};
  if (stat(cfg.c_str(), &st) == 0) {
    std::fprintf(stderr, "error: project already exists: %s\n", root.c_str());
    return 1;
  }
  std::string mk = "mkdir -p " + root + "/src";
  if (std::system(mk.c_str()) != 0) {
    std::fprintf(stderr, "error: cannot create %s\n", root.c_str());
    return 1;
  }
  std::string hello =
      "fn main() -> Void {\n"
      "    println(\"hello, larkin\")\n"
      "}\n";
  if (!larkin::write_file_text(root + "/src/main.lk", hello)) return 1;
  std::string conf =
      "/// Larkin project configuration — single source of truth.\n"
      "/// `*.config.lk` is a suffix: any file ending in .config.lk works.\n"
      "config {\n"
      "    name = \"" + name + "\"\n"
      "    version = \"0.3.1-Snapshot1-Phase8\"\n"
      "    lang = \"en\"\n"
      "    entry = \"src/main.lk\"\n"
      "    output = \"build/" + name + "\"\n\n"
      "    compiler {\n"
      "        optimization = 2\n"
      "        debug_info = true\n"
      "        warnings_as_errors = false\n"
      "        target = \"native\"\n"
      "    }\n\n"
      "    dependencies {}\n\n"
      "    incremental {\n"
      "        enabled = true\n"
      "        cache_dir = \".larkin-cache\"\n"
      "        lock_timeout_ms = 5000\n"
      "    }\n\n"
      "    format {\n"
      "        indent = 4\n"
      "        max_width = 100\n"
      "        trailing_comma = true\n"
      "    }\n\n"
      "    task {\n"
      "        hello {\n"
      "            command = \"larkin-cpp run .\"\n"
      "            description = \"run the project\"\n"
      "        }\n"
      "    }\n"
      "}\n";
  if (!larkin::write_file_text(cfg, conf)) return 1;
  if (!larkin::write_file_text(root + "/.gitignore",
                               "build/\n.larkin-cache/\n")) return 1;
  std::printf("created Larkin project %s\n", root.c_str());
  std::printf("  %s\n", cfg.c_str());
  std::printf("  next: larkin-cpp run %s\n", root.c_str());
  return 0;
}

void usage() {
  std::fprintf(stderr,
      "larkin-cpp %s — C++ compiler line (Phase 8)\n"
      "global: [--lang en|zh] [--color auto|always|never] "
      "[--expected-error CODE]\n"
      "usage: larkin-cpp --version\n"
      "       larkin-cpp new NAME [-d DIR]\n"
      "       larkin-cpp run [FILE|DIR] [-o OUT]\n"
      "       larkin-cpp compile [FILE|DIR] [-o OUT] [--target T] [--asm]\n"
      "       larkin-cpp build [DIR] [-o OUT] [--target T] [--verbose] [--bare]\n"
      "       larkin-cpp task [NAME|--list] [ARGS...]\n"
      "       larkin-cpp dump-tokens [--json] FILE\n"
      "       larkin-cpp dump-ast FILE\n"
      "       larkin-cpp check FILE\n"
      "       larkin-cpp dump-unit FILE\n"
      "       larkin-cpp emit-elf FILE [-o OUT] [--target amd64|arm64|arm32|amd32|bare-arm64|bare-amd64]\n"
      "       larkin-cpp emit-elf-targets\n"
      "       larkin-cpp emit-asm FILE [-o OUT] [--target T]\n"
      "       larkin-cpp emit-obj FILE [-o OUT]\n"
      "       larkin-cpp emit-kernel FILE [-o OUT] [--target amd64|bare-amd64]\n"
      "       larkin-cpp emit-kernel-unit UNIT.json [-o OUT] [--target amd64|bare-amd64]\n",
      LARKIN_CPP_VERSION);
}

}  // namespace

int main(int argc, char** argv) {
  std::vector<std::string> args(argv + 1, argv + argc);
  if (argc > 0) g_argv0 = argv[0];
  // Global diagnostic options, accepted anywhere in the command line.
  {
    std::vector<std::string> kept;
    for (size_t i = 0; i < args.size(); ++i) {
      if (args[i] == "--lang" && i + 1 < args.size()) g_opts.lang = args[++i];
      else if (args[i] == "--color" && i + 1 < args.size()) g_opts.color = args[++i];
      else if (args[i].rfind("--lang=", 0) == 0) g_opts.lang = args[i].substr(7);
      else if (args[i].rfind("--color=", 0) == 0) g_opts.color = args[i].substr(8);
      else if (args[i] == "--expected-error" && i + 1 < args.size())
        g_opts.expected.push_back(args[++i]);
      else kept.push_back(args[i]);
    }
    args = std::move(kept);
  }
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
  if (args[0] == "task") {
    std::vector<std::string> rest(args.begin() + 1, args.end());
    return cmd_task(rest);
  }
  if (args[0] == "new") {
    std::vector<std::string> rest(args.begin() + 1, args.end());
    return cmd_new(rest);
  }
  if (args[0] == "run" || args[0] == "compile" || args[0] == "build") {
    std::string path = args.size() > 1 ? args[1] : ".";
    std::string out, target = "amd64";
    bool verbose = false, bare = false, target_explicit = false, asm_mode = false;
    for (size_t i = 1; i < args.size(); ++i) {
      if (args[i] == "--asm") asm_mode = true;
      if (args[i] == "-o" && i + 1 < args.size()) out = args[i + 1];
      if (args[i] == "--target" && i + 1 < args.size()) {
        target = args[i + 1]; target_explicit = true;
      }
      if (args[i] == "--verbose" || args[i] == "-v") verbose = true;
      if (args[i] == "--bare") bare = true;
    }
    // A bare path is a directory / project root, never a positional flag.
    if (path == "--bare" || path == "--verbose" || path == "-v") path = ".";
    if (args[0] == "run") return cmd_run(path, out, target);
    if (args[0] == "compile") return cmd_compile(path, out, target, asm_mode);
    return cmd_build(path, out, target, verbose, bare, target_explicit);
  }
  if (args[0] == "emit-kernel" || args[0] == "emit-kernel-unit") {
    if (args.size() < 2) { usage(); return 2; }
    std::string out, target = "amd64";
    for (size_t i = 2; i + 1 < args.size(); ++i) {
      if (args[i] == "-o") out = args[i + 1];
      if (args[i] == "--target") target = args[i + 1];
    }
    if (args[0] == "emit-kernel-unit")
      return cmd_emit_kernel_unit(args[1], out, target);
    return cmd_emit_kernel(args[1], out, target);
  }
  if (args[0] == "emit-asm") {
    if (args.size() < 2) { usage(); return 2; }
    std::string out, target = "amd64";
    for (size_t i = 2; i + 1 < args.size(); ++i) {
      if (args[i] == "-o") out = args[i + 1];
      if (args[i] == "--target") target = args[i + 1];
    }
    return cmd_compile(args[1], out, target, true);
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

// larkin-cpp — 0.3.1-Snapshot1 command line entry point.
// Subcommands implemented in this snapshot: --version, dump-tokens, dump-ast.
#include <cstdio>
#include <string>
#include <vector>

#include "larkin/core.hpp"
#include "larkin/lexer.hpp"
#include "larkin/parser.hpp"

#ifndef LARKIN_CPP_VERSION
#define LARKIN_CPP_VERSION "0.3.1-Snapshot1"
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
  bool ok = false;
  std::string source = larkin::read_file(path, ok);
  if (!ok) {
    std::fprintf(stderr, "error: cannot read %s\n", path.c_str());
    return 1;
  }
  DiagnosticBag bag;
  std::vector<Token> tokens = larkin::tokenize(source, path, bag);
  if (bag.has_errors()) {
    Json j = Json::object();
    j.add("error", Json::string("lexical diagnostics"));
    std::printf("%s\n", j.dump(2).c_str());
    return 1;
  }
  std::string module_path;
  {
    size_t slash = path.find_last_of('/');
    std::string base = slash == std::string::npos ? path : path.substr(slash + 1);
    size_t dot = base.find_last_of('.');
    module_path = dot == std::string::npos ? base : base.substr(0, dot);
  }
  larkin::ParseResult result = larkin::parse_source(tokens, path, module_path);
  if (!result.unsupported.empty()) {
    Json j = Json::object();
    j.add("unsupported", Json::string(result.unsupported));
    std::printf("%s\n", j.dump(2).c_str());
    return 2;  // oracle: skip AST comparison, still a valid build
  }
  if (!result.diagnostics.empty()) {
    Json j = Json::object();
    j.add("error", Json::string("parse diagnostics"));
    std::printf("%s\n", j.dump(2).c_str());
    return 1;
  }
  std::printf("%s\n", larkin::dump_ast_json(result.module).c_str());
  return 0;
}

void usage() {
  std::fprintf(stderr,
      "larkin-cpp %s — C++ compiler line (Snapshot 1)\n"
      "usage: larkin-cpp --version\n"
      "       larkin-cpp dump-tokens [--json] FILE\n"
      "       larkin-cpp dump-ast FILE\n",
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
  if (args[0] == "dump-ast") {
    if (args.size() < 2) { usage(); return 2; }
    return cmd_dump_ast(args[1]);
  }
  usage();
  return 2;
}

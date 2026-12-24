// 1:1 C++ port (Snapshot 1 subset) of larkin/parser.py.
#ifndef LARKIN_PARSER_HPP
#define LARKIN_PARSER_HPP

#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

struct ParseResult {
  NodePtr module;
  std::vector<Diagnostic> diagnostics;
  // Non-empty when the file uses a construct scheduled for a later snapshot.
  // The oracle skips dump-ast comparison for such files instead of faking it.
  std::string unsupported;
};

ParseResult parse_source(const std::vector<Token>& tokens,
                         const std::string& file,
                         const std::string& module_path);

}  // namespace larkin
#endif  // LARKIN_PARSER_HPP

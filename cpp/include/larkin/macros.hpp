// 1:1 C++ port (subset) of larkin/macros.py — inner attributes and declarative
// token macros. Runs before the lexer, exactly like the Python 0.2.5 line.
#ifndef LARKIN_MACROS_HPP
#define LARKIN_MACROS_HPP

#include <map>
#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

struct MacroDef {
  std::string name;
  std::vector<std::string> params;
  std::vector<Token> body;
};

using MacroTable = std::map<std::string, MacroDef>;

// Strip leading #![...] attributes/macro definitions, replacing removed
// characters with spaces (line/column positions stay stable). Collected
// macro definitions are returned in `macros`.
std::string preprocess(const std::string& source, const std::string& file,
                       MacroTable& macros);

// Expand `name!(...)` invocations (file scoped, depth limited). Token spans
// are preserved, matching the Python implementation's token reuse.
std::vector<Token> expand_tokens(const std::vector<Token>& tokens,
                                 const MacroTable& macros, int depth = 0);

}  // namespace larkin
#endif  // LARKIN_MACROS_HPP

// 1:1 C++ port (Phase 2 subset) of larkin/codegen.py — bytecode backend.
#ifndef LARKIN_CODEGEN_HPP
#define LARKIN_CODEGEN_HPP

#include <string>
#include <vector>

#include "larkin/checker.hpp"
#include "larkin/core.hpp"

namespace larkin {

struct UnitResult {
  std::vector<Json> functions;  // larkin.bytecode.Function.to_json() shape
  std::string unsupported;
};

UnitResult compile_unit(const NodePtr& module, const std::string& module_path,
                        const CheckResult& check);

}  // namespace larkin
#endif  // LARKIN_CODEGEN_HPP

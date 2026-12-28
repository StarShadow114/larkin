// Import-interface resolution for the C++ front end.
// 1:1 subset of larkin/checker.py's module-table / import resolution: locate
// imported .lk files, parse them, collect their exported interface and bind
// the local aliases the import declaration introduces.
#ifndef LARKIN_IMPORTS_HPP
#define LARKIN_IMPORTS_HPP

#include <map>
#include <set>
#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

struct ImportedInterface {
  // Short name visible in the importing file -> qualified name.
  std::map<std::string, std::string> bindings;
  // Short names bound as module namespaces (for `mod::fn` paths).
  std::set<std::string> modules;
  // Fully qualified module namespaces, e.g. "util::math".
  std::set<std::string> qualified_modules;
  // Type information mirrored from the imported declarations.
  std::map<std::string, std::vector<std::string>> struct_fields;
  std::map<std::string, std::map<std::string, std::string>> struct_field_types;
  std::map<std::string, std::string> decl_kinds;
  std::map<std::string, std::vector<std::string>> enum_variants;
  std::map<std::string, std::set<std::string>> class_methods;
  std::map<std::string, std::string> class_base;
  std::map<std::string, std::string> method_ret;
  std::map<std::string, std::string> fn_types;
  std::map<std::string, std::string> team_methods;
  std::map<std::string, std::set<std::string>> impl_methods;
};

ImportedInterface resolve_imports(const NodePtr& module,
                                  const std::string& current_file);

}  // namespace larkin
#endif  // LARKIN_IMPORTS_HPP

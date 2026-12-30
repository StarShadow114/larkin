// 1:1 C++ port (Phase 2 subset) of larkin/checker.py.
// Produces the semantic annotations that larkin/codegen.py consumes.
#ifndef LARKIN_CHECKER_HPP
#define LARKIN_CHECKER_HPP

#include <map>
#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

struct Annotation {
  std::string binding_kind;  // local | global | fn | builtin
  std::string fn_name;       // qualified callable name (short for builtins)
  std::string global_name;   // qualified global name
  std::string call_kind;     // fn | builtin | value | construct | method | team | impl_static
  std::string target_name;   // call target / mono key
  std::string type_name;     // inferred primitive type name
  std::string cast_kind;     // int_float, float_int, ...
  // Phase 8 follow-up: field/tuple access and struct literal layout.
  int field_index = -1;      // FIELD_GET / TUPLE_GET / FIELD_SET operand
  bool tuple_field = false;  // numeric `.0` field -> TUPLE_GET
  std::string field_order;   // comma-separated struct field order (MAKE_STRUCT)
  // Phase 13: runtime type descriptor as JSON text for TYPE_IS / SAFE_CAST.
  std::string test_desc;
  std::string type_args;      // inferred concrete type args (comma-separated)
  std::string enum_type_name;  // module::Enum for MAKE_ENUM
  std::string method_owner;   // class whose init a construct must call
  std::string lambda_name;    // lifted synthetic function
  std::string lambda_captures;  // comma-separated outer locals
  std::string error_field;    // ERROR_FIELD operand (message/code/kind)
  int variant_tag = -1;
};

using AnnotationMap = std::map<const Node*, Annotation>;

struct GlobalMeta {
  std::string name;
  bool lazy = false;
  std::string thunk;
};

struct CheckResult {
  AnnotationMap annotations;
  std::map<std::string, GlobalMeta> globals;
  std::vector<Diagnostic> diagnostics;  // full diagnostics with span/args
  // Phase 13: short "Enum::Variant" -> declared tag (for MatchExpr codegen).
  std::map<std::string, int> enum_variant_tags;
  std::string unsupported;
};

CheckResult check_module(const NodePtr& module, const std::string& module_path);

// Field access helpers shared by checker and codegen.
const NodeValue* node_field(const NodePtr& node, const std::string& key);
std::string node_str(const NodePtr& node, const std::string& key);
bool node_bool(const NodePtr& node, const std::string& key, bool fallback = false);
std::vector<NodePtr> node_list(const NodePtr& node, const std::string& key);
std::vector<std::string> node_str_list(const NodePtr& node,
                                      const std::string& key);
const Annotation* annotation(const AnnotationMap& map, const NodePtr& node);

bool is_builtin_name(const std::string& name);
int cast_code(const std::string& kind);

}  // namespace larkin
#endif  // LARKIN_CHECKER_HPP

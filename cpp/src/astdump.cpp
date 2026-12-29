// astdump.cpp — 1:1 port of larkin/astdump.py, plus the canonical field order
// of all 90 Python AST dataclasses (larkin/ast.py, 0.2.5).
#include "larkin/core.hpp"

#include <algorithm>
#include <cmath>
#include <map>

namespace larkin {

Json span_to_json(const Span& s) {
  Json j = Json::object();
  j.add("file", Json::string(s.file));
  j.add("start_line", Json::integer(s.start_line));
  j.add("start_col", Json::integer(s.start_col));
  j.add("end_line", Json::integer(s.end_line));
  j.add("end_col", Json::integer(s.end_col));
  j.add("start_offset", Json::integer(s.start_offset));
  j.add("end_offset", Json::integer(s.end_offset));
  return j;
}

// Canonical dataclass field order. Generated from the 0.2.5 Python AST.
static const std::map<std::string, std::vector<std::string>>& field_orders() {
  static const std::map<std::string, std::vector<std::string>> orders = {
      {"Module", {"module_path", "decls", "doc", "span"}},
      {"Program", {"modules", "entry", "span"}},
      {"Attr", {"name", "args", "named", "span"}},
      {"Directive", {"name", "args", "span"}},
      {"Param", {"name", "type", "span", "default"}},
      {"TypeBound", {"param", "traits", "span"}},
      {"FnDecl", {"name", "type_params", "params", "ret", "body", "attrs", "doc", "exported", "span", "bounds", "pre", "post"}},
      {"GlobalDecl", {"name", "mutable", "type", "init", "attrs", "doc", "exported", "lazy", "span", "storage"}},
      {"FieldDecl", {"name", "type", "span"}},
      {"StructDecl", {"name", "type_params", "fields", "attrs", "doc", "exported", "span"}},
      {"VariantDecl", {"name", "payload", "span"}},
      {"EnumDecl", {"name", "type_params", "variants", "attrs", "doc", "exported", "span"}},
      {"TraitDecl", {"name", "type_params", "methods", "attrs", "doc", "exported", "span"}},
      {"ImplDecl", {"trait", "type", "methods", "attrs", "doc", "span"}},
      {"ClassField", {"name", "type", "mutable", "default", "span"}},
      {"ClassDecl", {"name", "base", "traits", "fields", "methods", "attrs", "doc", "exported", "span", "is_team"}},
      {"TypeAliasDecl", {"name", "type_params", "target", "newtype", "attrs", "doc", "exported", "span"}},
      {"ImportName", {"name", "alias", "span"}},
      {"ImportDecl", {"kind", "path", "names", "alias", "span"}},
      {"Block", {"items", "span"}},
      {"LetStmt", {"name", "type", "init", "mutable", "span"}},
      {"DestructureStmt", {"pattern", "type", "init", "mutable", "span"}},
      {"Assign", {"target", "op", "value", "span"}},
      {"WhileExpr", {"cond", "body", "span"}},
      {"ForExpr", {"name", "iterable", "body", "span", "pattern", "mutable"}},
      {"DoWhileExpr", {"body", "cond", "until", "span"}},
      {"ContractAssert", {"cond", "label", "span"}},
      {"GuardStmt", {"cond", "else_", "span"}},
      {"DeferStmt", {"body", "span"}},
      {"LoopExpr", {"body", "span"}},
      {"BreakExpr", {"span"}},
      {"ContinueExpr", {"span"}},
      {"ReturnExpr", {"value", "span"}},
      {"ErrorKindLit", {"kind", "span"}},
      {"RaiseExpr", {"error", "span"}},
      {"ErrorPattern", {"kind", "code", "name", "span"}},
      {"ExceptHandler", {"pattern", "body", "span"}},
      {"TryExpr", {"body", "handlers", "finally_body", "span"}},
      {"WithBinding", {"manager", "name", "span"}},
      {"WithExpr", {"managers", "body", "span"}},
      {"Belief", {"lhs", "rhs", "span"}},
      {"BelieveExpr", {"beliefs", "span"}},
      {"IfExpr", {"cond", "then", "else_", "span"}},
      {"MatchArm", {"pattern", "guard", "body", "span"}},
      {"MatchExpr", {"subject", "arms", "span"}},
      {"IntLit", {"value", "span"}},
      {"LongLit", {"value", "span"}},
      {"FloatLit", {"value", "span"}},
      {"BoolLit", {"value", "span"}},
      {"CharLit", {"value", "span"}},
      {"StrLit", {"value", "span"}},
      {"NilLit", {"span"}},
      {"Var", {"name", "span"}},
      {"SuperExpr", {"span"}},
      {"Path", {"segments", "span"}},
      {"ArrayLit", {"items", "span"}},
      {"TupleLit", {"items", "span"}},
      {"FieldInit", {"name", "value", "span"}},
      {"StructLit", {"type_expr", "fields", "span"}},
      {"LambdaExpr", {"params", "ret", "body", "span"}},
      {"MoveExpr", {"operand", "span"}},
      {"AsyncExpr", {"operand", "span"}},
      {"AwaitExpr", {"operand", "span"}},
      {"Call", {"callee", "args", "type_args", "span"}},
      {"FieldAccess", {"obj", "name", "span"}},
      {"Index", {"obj", "index", "span"}},
      {"Slice", {"obj", "start", "end", "span"}},
      {"Unary", {"op", "operand", "span"}},
      {"Binary", {"op", "left", "right", "span"}},
      {"Cast", {"value", "target", "span", "safe"}},
      {"TypeTest", {"value", "target", "negated", "span"}},
      {"Unwrap", {"operand", "span"}},
      {"RangeExpr", {"start", "end", "span"}},
      {"ShareExpr", {"value", "span"}},
      {"TogetherExpr", {"shares", "span"}},
      {"WildcardPat", {"span"}},
      {"BindingPat", {"name", "span"}},
      {"LitPat", {"lit", "span"}},
      {"RangePat", {"lo", "hi", "span"}},
      {"EnumPat", {"name", "qualifier", "payload", "span"}},
      {"TuplePat", {"items", "span"}},
      {"NilPat", {"span"}},
      {"StructPatField", {"name", "pattern", "span"}},
      {"StructPat", {"type_name", "fields", "span"}},
      {"TypeName", {"name", "args", "qualifier", "span"}},
      {"TypeArray", {"elem", "span"}},
      {"TypeTuple", {"items", "span"}},
      {"TypeFn", {"params", "ret", "span"}},
      {"TypePtr", {"inner", "span"}},
      {"TypeOptional", {"inner", "span"}},
  };
  return orders;
}

NodePtr make_node(const std::string& kind, Span span,
                  std::vector<Field> fields) {
  auto n = std::make_shared<Node>();
  n->kind = kind;
  n->span = std::move(span);
  auto it = field_orders().find(kind);
  if (it == field_orders().end()) {
    n->fields = std::move(fields);
  } else {
    for (const std::string& name : it->second) {
      if (name == "span") continue;
      auto found = std::find_if(fields.begin(), fields.end(),
                                [&](const Field& f) { return f.first == name; });
      if (found == fields.end()) continue;
      if (found->second.kind == NodeValue::Kind::None) continue;
      n->fields.push_back(*found);
    }
    // Fields not in the canonical table keep declaration order at the end.
    for (auto& f : fields) {
      if (f.first == "span" || f.second.kind == NodeValue::Kind::None) continue;
      if (std::find(it->second.begin(), it->second.end(), f.first) !=
          it->second.end()) continue;
      n->fields.push_back(f);
    }
  }
  return n;
}

void add_extra(const NodePtr& n, const std::string& key, NodeValue value) {
  if (!n || value.kind == NodeValue::Kind::None) return;
  if (value.kind == NodeValue::Kind::List && value.list.empty()) return;
  n->extras.emplace_back(key, std::move(value));
}

static Json encode(const NodeValue& v) {
  switch (v.kind) {
    case NodeValue::Kind::None: return Json::null();
    case NodeValue::Kind::Bool: return Json::boolean(v.b);
    case NodeValue::Kind::Int: return Json::integer(v.i);
    case NodeValue::Kind::RawNumber: return Json::raw_number(v.s);
    case NodeValue::Kind::Float:
      if (!std::isfinite(v.f)) return Json::string(v.f != v.f ? "nan" : "inf");
      return Json::floating(v.f);
    case NodeValue::Kind::Str: return Json::string(v.s);
    case NodeValue::Kind::EmptyObject: return Json::object();
    case NodeValue::Kind::ObjectMap: {
      Json o = Json::object();
      for (const auto& kv : v.object) o.add(kv.first, encode(kv.second));
      return o;
    }
    case NodeValue::Kind::Node: return ast_to_json(v.node);
    case NodeValue::Kind::List: {
      Json arr = Json::array();
      for (const auto& item : v.list) arr.push(encode(item));
      return arr;
    }
  }
  return Json::null();
}

Json ast_to_json(const NodePtr& node) {
  if (!node) return Json::null();
  Json j = Json::object();
  j.add("kind", Json::string(node->kind));
  j.add("span", span_to_json(node->span));
  for (const auto& f : node->fields) {
    std::string key = f.first;
    if (node->kind == "ImportDecl" && key == "kind") key = "import_kind";
    if (key == "span") continue;
    j.add(key, encode(f.second));
  }
  // 1:1 with larkin/astdump.py::_EXTRA_ATTRIBUTES: only the documented
  // dynamic parser annotations are part of the golden AST view.
  for (const auto& e : node->extras)
    if (e.first == "directives" || e.first == "type_args")
      j.add(e.first, encode(e.second));
  return j;
}

std::string dump_ast_json(const NodePtr& node) {
  return ast_to_json(node).dump(2);
}

}  // namespace larkin

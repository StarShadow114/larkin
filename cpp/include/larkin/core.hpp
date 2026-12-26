// Larkin C++ compiler line — shared core types.
// 1:1 mapping of larkin/{span,tokens,diag,ast,astdump}.py.
#ifndef LARKIN_CORE_HPP
#define LARKIN_CORE_HPP

#include <cstdint>
#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace larkin {

// ---------------------------------------------------------------------------
// span.hpp  (larkin/span.py)
// ---------------------------------------------------------------------------
struct Span {
  std::string file;
  int start_line = 1;
  int start_col = 1;
  int end_line = 1;
  int end_col = 1;
  int start_offset = 0;
  int end_offset = 0;
};

Span merge_spans(const Span* a, const Span* b);
Span synthetic_span(const std::string& file = "<generated>");

// ---------------------------------------------------------------------------
// json.hpp — deterministic ordered JSON writer (mirrors Python json.dumps).
// ---------------------------------------------------------------------------
struct Json;
using JsonPair = std::pair<std::string, Json>;

struct Json {
  enum class Kind { Null, Bool, Int, Float, Str, Array, Object, RawNumber };
  Kind kind = Kind::Null;
  bool b = false;
  int64_t i = 0;
  double f = 0.0;
  std::string s;
  std::vector<Json> arr;
  std::vector<JsonPair> obj;

  static Json null() { return Json{}; }
  static Json boolean(bool v);
  static Json integer(int64_t v);
  static Json raw_number(std::string v);  // arbitrary-precision LONG literals
  static Json floating(double v);
  static Json string(std::string v);
  static Json array();
  static Json object();
  void add(const std::string& key, Json value);
  void push(Json value);
  std::string dump(int indent = 2) const;  // matches json.dumps(indent=2)
  const Json* get(const std::string& key) const;
 private:
  void write(std::string& out, int level, int indent) const;
};

// ---------------------------------------------------------------------------
// tokens.hpp  (larkin/tokens.py)
// ---------------------------------------------------------------------------
struct Token {
  std::string kind;
  std::string text;
  Json value;  // decoded literal value, or Null
  Span span;
  int leading_newlines = 0;
};

const std::vector<std::string>& keywords();
const std::vector<std::string>& type_keywords();
const std::vector<std::string>& punctuation();
bool is_keyword(const std::string& s);
bool is_type_keyword(const std::string& s);
std::string describe_kind(const std::string& kind);

// ---------------------------------------------------------------------------
// diag.hpp  (larkin/diag.py) — collection only in Snapshot 1; rendering of
// the bilingual message table is a later snapshot.
// ---------------------------------------------------------------------------
struct Diagnostic {
  std::string code;
  Span span;
  std::vector<JsonPair> args;
};

struct DiagnosticBag {
  std::vector<Diagnostic> items;
  void add(const std::string& code, Span span,
           std::vector<JsonPair> args = {});
  bool has_errors() const;
};

// ---------------------------------------------------------------------------
// ast.hpp  (larkin/ast.py)
//
// The Python implementation uses 90 dataclasses. To keep the C++ line
// auditable and to make `dump-ast` byte-identical to the oracle, every node
// is one Node carrying its Python class name in `kind` and its dataclass
// fields in declaration order. Later phases dispatch on `kind`.
// ---------------------------------------------------------------------------
struct Node;
using NodePtr = std::shared_ptr<Node>;

struct NodeValue;
using Field = std::pair<std::string, NodeValue>;

struct NodeValue {
  enum class Kind { None, Bool, Int, Float, Str, Node, List, RawNumber,
                    EmptyObject, ObjectMap };
  Kind kind = Kind::None;
  bool b = false;
  int64_t i = 0;
  double f = 0.0;
  std::string s;
  NodePtr node;
  std::vector<NodeValue> list;
  std::vector<std::pair<std::string, NodeValue>> object;

  static NodeValue none() { return NodeValue{}; }
  static NodeValue boolean(bool v);
  static NodeValue integer(int64_t v);
  static NodeValue raw_number(std::string v);
  static NodeValue floating(double v);
  static NodeValue str(std::string v);
  static NodeValue nd(NodePtr v);
  static NodeValue nodes(std::vector<NodePtr> v);
  static NodeValue values(std::vector<NodeValue> v);
  static NodeValue empty_object();
  static NodeValue object_map(std::vector<std::pair<std::string, NodeValue>> v);
};

struct Node {
  std::string kind;
  Span span;
  std::vector<Field> fields;
  std::vector<Field> extras;  // dynamic parser annotations (directives, type_args)
};

NodePtr make_node(const std::string& kind, Span span,
                  std::vector<Field> fields);
void add_extra(const NodePtr& n, const std::string& key, NodeValue value);
Json ast_to_json(const NodePtr& node);
std::string dump_ast_json(const NodePtr& node);
Json span_to_json(const Span& s);

// Little helpers used by both lexer and parser.
std::string read_file(const std::string& path, bool& ok);
std::string py_repr(const Json& value);

// json.hpp reader — the incremental cache needs to load manifests and
// serialised unit objects back. Strict JSON, same value model as the writer.
Json parse_json(const std::string& text, bool& ok);

}  // namespace larkin
#endif  // LARKIN_CORE_HPP

// Larkin C++ compiler line — core implementation.
#include "larkin/core.hpp"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <sstream>

namespace larkin {

// ---------------------------------------------------------------------------
// Span
// ---------------------------------------------------------------------------
Span merge_spans(const Span* a, const Span* b) {
  if (a == nullptr) return b ? *b : Span{};
  if (b == nullptr) return *a;
  const Span& start = a->start_offset <= b->start_offset ? *a : *b;
  const Span& end = a->end_offset >= b->end_offset ? *a : *b;
  Span s;
  s.file = start.file;
  s.start_line = start.start_line;
  s.start_col = start.start_col;
  s.start_offset = start.start_offset;
  s.end_line = end.end_line;
  s.end_col = end.end_col;
  s.end_offset = end.end_offset;
  return s;
}

Span synthetic_span(const std::string& file) {
  Span s;
  s.file = file;
  return s;
}

// ---------------------------------------------------------------------------
// JSON writer — matches Python json.dumps(obj, indent=2, ensure_ascii=False)
// ---------------------------------------------------------------------------
Json Json::boolean(bool v) { Json j; j.kind = Kind::Bool; j.b = v; return j; }
Json Json::integer(int64_t v) { Json j; j.kind = Kind::Int; j.i = v; return j; }
Json Json::raw_number(std::string v) { Json j; j.kind = Kind::RawNumber; j.s = std::move(v); return j; }
Json Json::floating(double v) { Json j; j.kind = Kind::Float; j.f = v; return j; }
Json Json::string(std::string v) { Json j; j.kind = Kind::Str; j.s = std::move(v); return j; }
Json Json::array() { Json j; j.kind = Kind::Array; return j; }
Json Json::object() { Json j; j.kind = Kind::Object; return j; }
void Json::add(const std::string& key, Json value) { obj.emplace_back(key, std::move(value)); }
void Json::push(Json value) { arr.push_back(std::move(value)); }

namespace {
void write_string(std::string& out, const std::string& s) {
  out += '"';
  for (unsigned char c : s) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      case '\b': out += "\\b"; break;
      case '\f': out += "\\f"; break;
      default:
        if (c < 0x20) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", static_cast<unsigned>(c));
          out += buf;
        } else {
          out += static_cast<char>(c);
        }
    }
  }
  out += '"';
}

std::string float_text(double v) {
  if (std::isnan(v)) return "NaN";
  if (std::isinf(v)) return v > 0 ? "Infinity" : "-Infinity";
  char buf[64];
  auto res = std::to_chars(buf, buf + sizeof(buf), v);
  std::string s(buf, res.ptr);
  if (s.find('.') == std::string::npos && s.find('e') == std::string::npos &&
      s.find('E') == std::string::npos) {
    s += ".0";
  }
  // Python spells small/large exponents with an explicit sign: 1e+20.
  auto epos = s.find('e');
  if (epos == std::string::npos) epos = s.find('E');
  if (epos != std::string::npos) {
    s[epos] = 'e';
    if (epos + 1 < s.size() && s[epos + 1] != '-' && s[epos + 1] != '+')
      s.insert(epos + 1, "+");
  }
  return s;
}
}  // namespace

void Json::write(std::string& out, int level, int indent) const {
  switch (kind) {
    case Kind::Null: out += "null"; break;
    case Kind::Bool: out += b ? "true" : "false"; break;
    case Kind::Int: out += std::to_string(i); break;
    case Kind::Float: out += float_text(f); break;
    case Kind::Str: write_string(out, s); break;
    case Kind::RawNumber: out += s; break;
    case Kind::Array: {
      if (arr.empty()) { out += "[]"; break; }
      out += "[\n";
      for (size_t n = 0; n < arr.size(); ++n) {
        out += std::string((level + 1) * indent, ' ');
        arr[n].write(out, level + 1, indent);
        if (n + 1 != arr.size()) out += ',';
        out += '\n';
      }
      out += std::string(level * indent, ' ');
      out += ']';
      break;
    }
    case Kind::Object: {
      if (obj.empty()) { out += "{}"; break; }
      out += "{\n";
      for (size_t n = 0; n < obj.size(); ++n) {
        out += std::string((level + 1) * indent, ' ');
        write_string(out, obj[n].first);
        out += ": ";
        obj[n].second.write(out, level + 1, indent);
        if (n + 1 != obj.size()) out += ',';
        out += '\n';
      }
      out += std::string(level * indent, ' ');
      out += '}';
      break;
    }
  }
}

std::string Json::dump(int indent) const {
  std::string out;
  write(out, 0, indent);
  return out;
}

// ---------------------------------------------------------------------------
// Tokens — exact copies of the Python tables.
// ---------------------------------------------------------------------------
namespace {
const std::vector<std::string> kKeywords = {
    "fn", "let", "mut", "if", "else", "while", "for", "in", "return",
    "break", "continue", "loop", "struct", "enum", "impl", "trait", "match",
    "import", "export", "as", "from", "true", "false", "nil", "lazy",
    "try", "except", "finally", "raise", "with", "class", "newtype",
    "type", "super", "believe", "and", "or", "not", "do", "until",
    "guard", "defer", "is", "team", "together", "share", "move", "async",
    "await", "const", "static", "switch", "case", "default", "where",
    "contract_assert",
};
const std::vector<std::string> kTypeKeywords = {
    "Int", "Float", "Bool", "Char", "Str", "Void", "Any", "Long", "Error",
};
const std::vector<std::string> kPunctuation = {
    "...", "**", "==", "!=", "<=", ">=", "&&", "||",
    "->", "=>", "::", "..", "++", "--", "+=", "-=", "*=", "/=", "%=", "<<", ">>",
    "+", "-", "*", "/", "%", "!", "=", "&", "|", "^", "~", "<", ">", "$",
    "(", ")", "[", "]", "{", "}", ":", ";", ",", "@", "#", ".", "?",
};
}  // namespace

const std::vector<std::string>& keywords() { return kKeywords; }
const std::vector<std::string>& type_keywords() { return kTypeKeywords; }
const std::vector<std::string>& punctuation() { return kPunctuation; }
bool is_keyword(const std::string& s) {
  return std::find(kKeywords.begin(), kKeywords.end(), s) != kKeywords.end();
}
bool is_type_keyword(const std::string& s) {
  return std::find(kTypeKeywords.begin(), kTypeKeywords.end(), s) !=
         kTypeKeywords.end();
}
std::string describe_kind(const std::string& kind) {
  static const std::vector<std::pair<std::string, std::string>> names = {
      {"INT", "integer literal"}, {"LONG", "long integer literal"},
      {"FLOAT", "float literal"}, {"STR", "string literal"},
      {"CHAR", "character literal"}, {"IDENT", "identifier"},
      {"NEWLINE", "end of line"}, {"EOF", "end of file"},
      {"DOC_COMMENT", "documentation comment"}, {"COMMENT", "comment"},
  };
  for (const auto& p : names)
    if (p.first == kind) return p.second;
  if (is_keyword(kind) || is_type_keyword(kind)) return "keyword `" + kind + "`";
  return "`" + kind + "`";
}

// ---------------------------------------------------------------------------
// Diagnostics
// ---------------------------------------------------------------------------
void DiagnosticBag::add(const std::string& code, Span span,
                        std::vector<JsonPair> args) {
  items.push_back(Diagnostic{code, std::move(span), std::move(args)});
}
bool DiagnosticBag::has_errors() const {
  for (const auto& d : items)
    if (!d.code.empty() && d.code[0] == 'E') return true;
  return false;
}

// ---------------------------------------------------------------------------
// NodeValue
// ---------------------------------------------------------------------------
NodeValue NodeValue::boolean(bool v) { NodeValue x; x.kind = Kind::Bool; x.b = v; return x; }
NodeValue NodeValue::integer(int64_t v) { NodeValue x; x.kind = Kind::Int; x.i = v; return x; }
NodeValue NodeValue::floating(double v) { NodeValue x; x.kind = Kind::Float; x.f = v; return x; }
NodeValue NodeValue::raw_number(std::string v) { NodeValue x; x.kind = Kind::RawNumber; x.s = std::move(v); return x; }
NodeValue NodeValue::str(std::string v) { NodeValue x; x.kind = Kind::Str; x.s = std::move(v); return x; }
NodeValue NodeValue::nd(NodePtr v) { NodeValue x; x.kind = Kind::Node; x.node = std::move(v); return x; }
NodeValue NodeValue::values(std::vector<NodeValue> v) {
  NodeValue x; x.kind = Kind::List; x.list = std::move(v); return x;
}
NodeValue NodeValue::empty_object() { NodeValue x; x.kind = Kind::EmptyObject; return x; }
NodeValue NodeValue::nodes(std::vector<NodePtr> v) {
  std::vector<NodeValue> out;
  out.reserve(v.size());
  for (auto& p : v) out.push_back(NodeValue::nd(std::move(p)));
  return NodeValue::values(std::move(out));
}

// ---------------------------------------------------------------------------
// I/O helpers
// ---------------------------------------------------------------------------
std::string read_file(const std::string& path, bool& ok) {
  std::ifstream in(path, std::ios::binary);
  if (!in) { ok = false; return {}; }
  std::ostringstream ss;
  ss << in.rdbuf();
  ok = true;
  return ss.str();
}

// Python-style repr() for the textual `dump-tokens` table.
std::string py_repr(const Json& value) {
  if (value.kind == Json::Kind::Null) return "";
  if (value.kind == Json::Kind::Str) {
    std::string out = "'";
    for (unsigned char c : value.s) {
      if (c == '\n') out += "\\n";
      else if (c == '\r') out += "\\r";
      else if (c == '\t') out += "\\t";
      else if (c == '\\') out += "\\\\";
      else if (c == '\'') out += "\\'";
      else if (c < 0x20) {
        char buf[8];
        std::snprintf(buf, sizeof(buf), "\\x%02x", static_cast<unsigned>(c));
        out += buf;
      } else out += static_cast<char>(c);
    }
    return out + "'";
  }
  if (value.kind == Json::Kind::Float) {
    char buf[64];
    auto res = std::to_chars(buf, buf + sizeof(buf), value.f);
    std::string s(buf, res.ptr);
    if (s.find('.') == std::string::npos && s.find('e') == std::string::npos) s += ".0";
    return s;
  }
  if (value.kind == Json::Kind::Int) return std::to_string(value.i);
  if (value.kind == Json::Kind::RawNumber) return value.s;
  if (value.kind == Json::Kind::Bool) return value.b ? "True" : "False";
  return "";
}

}  // namespace larkin

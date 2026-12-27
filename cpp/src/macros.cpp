// 1:1 C++ port (subset) of larkin/macros.py.
#include "larkin/macros.hpp"

#include <algorithm>
#include <set>

#include "larkin/lexer.hpp"

namespace larkin {
namespace {

const int kMaxExpansionDepth = 32;

std::string blank(const std::string& text, size_t start, size_t end) {
  std::string out = text;
  for (size_t i = start; i < end && i < out.size(); ++i)
    if (out[i] != '\n') out[i] = ' ';
  return out;
}

// Index of the ']' matching '[' at `start` (or std::string::npos).
size_t match_bracket(const std::string& s, size_t start) {
  int depth = 0;
  bool in_string = false;
  char quote = 0;
  for (size_t i = start; i < s.size(); ++i) {
    char ch = s[i];
    if (in_string) {
      if (ch == '\\') { ++i; continue; }
      if (ch == quote) in_string = false;
      continue;
    }
    if (ch == '\'' || ch == '"') { in_string = true; quote = ch; }
    else if (ch == '[') ++depth;
    else if (ch == ']') {
      --depth;
      if (depth == 0) return i;
    }
  }
  return std::string::npos;
}

// Index of the '}' matching '{' at `start` (or std::string::npos).
size_t match_brace(const std::string& s, size_t start) {
  int depth = 0;
  bool in_string = false;
  char quote = 0;
  for (size_t i = start; i < s.size(); ++i) {
    char ch = s[i];
    if (in_string) {
      if (ch == '\\') { ++i; continue; }
      if (ch == quote) in_string = false;
      continue;
    }
    if (ch == '\'' || ch == '"') { in_string = true; quote = ch; }
    else if (ch == '{') ++depth;
    else if (ch == '}') {
      --depth;
      if (depth == 0) return i;
    }
  }
  return std::string::npos;
}

std::string trim(const std::string& s) {
  size_t a = s.find_first_not_of(" \t\r\n");
  if (a == std::string::npos) return "";
  size_t b = s.find_last_not_of(" \t\r\n");
  return s.substr(a, b - a + 1);
}

std::vector<std::string> split_commas(const std::string& s) {
  std::vector<std::string> out;
  std::string cur;
  for (char c : s) {
    if (c == ',') { if (!trim(cur).empty()) out.push_back(trim(cur)); cur.clear(); }
    else cur += c;
  }
  if (!trim(cur).empty()) out.push_back(trim(cur));
  return out;
}

bool ident_start(char c) {
  return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
}
bool ident_char(char c) { return ident_start(c) || (c >= '0' && c <= '9'); }

// Parse "macro name(params) {" from the attribute content. Returns false if
// it is an ordinary inner attribute instead.
bool parse_macro_header(const std::string& content, std::string& name,
                        std::vector<std::string>& params, size_t& brace_offset) {
  std::string c = trim(content);
  if (c.rfind("macro", 0) != 0) return false;
  size_t i = 5;
  while (i < c.size() && (c[i] == ' ' || c[i] == '\t' || c[i] == '\n')) ++i;
  if (i >= c.size() || !ident_start(c[i])) return false;
  size_t ns = i;
  while (i < c.size() && ident_char(c[i])) ++i;
  name = c.substr(ns, i - ns);
  while (i < c.size() && (c[i] == ' ' || c[i] == '\n')) ++i;
  if (i >= c.size() || c[i] != '(') return false;
  size_t close = c.find(')', i + 1);
  if (close == std::string::npos) return false;
  params = split_commas(c.substr(i + 1, close - i - 1));
  i = close + 1;
  while (i < c.size() && (c[i] == ' ' || c[i] == '\n')) ++i;
  if (i >= c.size() || c[i] != '{') return false;
  // Offset of the '{' relative to the *original* content (not trimmed).
  brace_offset = content.find('{', content.find("macro"));
  return brace_offset != std::string::npos;
}

int matching_paren(const std::vector<Token>& ts, size_t start) {
  int depth = 0;
  for (size_t i = start; i < ts.size(); ++i) {
    if (ts[i].kind == "(") ++depth;
    else if (ts[i].kind == ")") {
      --depth;
      if (depth == 0) return static_cast<int>(i);
    }
  }
  return -1;
}

std::vector<std::vector<Token>> split_arguments(const std::vector<Token>& ts) {
  std::vector<std::vector<Token>> parts;
  if (ts.empty()) return parts;
  std::vector<Token> current;
  int depth = 0;
  for (const Token& t : ts) {
    if (t.kind == "(" || t.kind == "[" || t.kind == "{") ++depth;
    else if (t.kind == ")" || t.kind == "]" || t.kind == "}") --depth;
    if (t.kind == "," && depth == 0) { parts.push_back(current); current.clear(); continue; }
    current.push_back(t);
  }
  parts.push_back(current);
  return parts;
}

}  // namespace

std::string preprocess(const std::string& source, const std::string& file,
                       MacroTable& macros) {
  std::string text = source;
  size_t position = 0;
  if (text.rfind("#!", 0) == 0 && text.rfind("#![", 0) != 0) {
    size_t nl = text.find('\n');
    position = nl == std::string::npos ? text.size() : nl + 1;
  }
  while (true) {
    while (position < text.size() &&
           (text[position] == ' ' || text[position] == '\t' ||
            text[position] == '\r' || text[position] == '\n')) ++position;
    if (text.compare(position, 3, "#![") != 0) break;
    size_t open = position + 2;
    size_t close = match_bracket(text, open);
    if (close == std::string::npos) break;
    std::string content = text.substr(open + 1, close - open - 1);
    std::string name;
    std::vector<std::string> params;
    size_t brace_offset = std::string::npos;
    if (parse_macro_header(content, name, params, brace_offset)) {
      size_t body_start = open + 1 + brace_offset;
      size_t body_end = match_brace(text, body_start);
      if (body_end != std::string::npos) {
        std::string body_text = text.substr(body_start + 1,
                                            body_end - body_start - 1);
        DiagnosticBag bag;
        std::vector<Token> body = tokenize(body_text, file, bag);
        body.erase(std::remove_if(body.begin(), body.end(),
                                  [](const Token& t) { return t.kind == "EOF"; }),
                   body.end());
        if (!macros.count(name))
          macros[name] = MacroDef{name, params, std::move(body)};
        // Python blanks the whole #![...] attribute (to and including ']').
        text = blank(text, position, close + 1);
        position = close + 1;
        continue;
      }
    }
    text = blank(text, position, close + 1);
    position = close + 1;
  }
  return text;
}

std::vector<Token> expand_tokens(const std::vector<Token>& tokens,
                                 const MacroTable& macros, int depth) {
  if (macros.empty() || depth > kMaxExpansionDepth) return tokens;
  std::vector<Token> output;
  size_t i = 0;
  while (i < tokens.size()) {
    const Token& t = tokens[i];
    if (t.kind == "IDENT" && macros.count(t.text) && i + 2 < tokens.size() &&
        tokens[i + 1].kind == "!" && tokens[i + 2].kind == "(") {
      const MacroDef& macro = macros.at(t.text);
      int close = matching_paren(tokens, i + 2);
      if (close < 0) { output.push_back(t); ++i; continue; }
      std::vector<Token> arg_tokens(tokens.begin() + static_cast<long>(i) + 3,
                                    tokens.begin() + close);
      auto args = split_arguments(arg_tokens);
      std::map<std::string, std::vector<Token>> mapping;
      for (size_t j = 0; j < macro.params.size() && j < args.size(); ++j)
        mapping[macro.params[j]] = args[j];
      std::vector<Token> body;
      const auto& mb = macro.body;
      for (size_t j = 0; j < mb.size(); ++j) {
        if (mb[j].kind == "$" && j + 1 < mb.size() &&
            mb[j + 1].kind == "IDENT") {
          auto it = mapping.find(mb[j + 1].text);
          if (it != mapping.end()) {
            body.insert(body.end(), it->second.begin(), it->second.end());
            ++j;
            continue;
          }
        }
        body.push_back(mb[j]);
      }
      std::vector<Token> expanded = expand_tokens(body, macros, depth + 1);
      output.insert(output.end(), expanded.begin(), expanded.end());
      i = static_cast<size_t>(close) + 1;
      continue;
    }
    output.push_back(t);
    ++i;
  }
  return output;
}

}  // namespace larkin

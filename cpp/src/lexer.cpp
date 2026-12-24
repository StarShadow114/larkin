// 1:1 C++ port of larkin/lexer.py. Offsets/columns count Unicode code points.
#include "larkin/lexer.hpp"

#include <algorithm>
#include <cstdlib>
#include <set>

namespace larkin {

std::string utf8_encode(const std::u32string& text) {
  std::string out;
  for (char32_t cp : text) {
    if (cp <= 0x7F) out += static_cast<char>(cp);
    else if (cp <= 0x7FF) {
      out += static_cast<char>(0xC0 | (cp >> 6));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    } else if (cp <= 0xFFFF) {
      out += static_cast<char>(0xE0 | (cp >> 12));
      out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    } else {
      out += static_cast<char>(0xF0 | (cp >> 18));
      out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
      out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
      out += static_cast<char>(0x80 | (cp & 0x3F));
    }
  }
  return out;
}

std::u32string utf8_decode(const std::string& bytes) {
  std::u32string out;
  size_t i = 0;
  while (i < bytes.size()) {
    unsigned char c = static_cast<unsigned char>(bytes[i]);
    char32_t cp = c;
    size_t n = 1;
    if ((c & 0xE0) == 0xC0) { cp = c & 0x1F; n = 2; }
    else if ((c & 0xF0) == 0xE0) { cp = c & 0x0F; n = 3; }
    else if ((c & 0xF8) == 0xF0) { cp = c & 0x07; n = 4; }
    for (size_t k = 1; k < n && i + k < bytes.size(); ++k)
      cp = (cp << 6) | (static_cast<unsigned char>(bytes[i + k]) & 0x3F);
    out += cp;
    i += n;
  }
  return out;
}

namespace {
bool is_ascii_digit(char32_t ch) { return ch >= U'0' && ch <= U'9'; }
bool is_ascii_alpha(char32_t ch) {
  return (ch >= U'a' && ch <= U'z') || (ch >= U'A' && ch <= U'Z');
}
bool is_ident_char(char32_t ch) {
  return ch == U'_' || is_ascii_alpha(ch) || is_ascii_digit(ch);
}
// Approximation of Python str.isalpha()/isalnum() for the code point ranges
// that matter to source files. Symbols such as § (U+00A7) stay non-letters,
// so they correctly take the "unknown character" E0001 path.
bool is_unicode_letter(char32_t ch) {
  return (ch >= 0x00C0 && ch <= 0x02AF) ||
         (ch >= 0x0370 && ch <= 0x1FFF) ||
         (ch >= 0x2C00 && ch <= 0xD7FF) ||
         (ch >= 0xF900 && ch <= 0xFDCF);
}
bool is_alnum(char32_t ch) {
  return ch == U'_' || is_ascii_alpha(ch) || is_ascii_digit(ch) ||
         is_unicode_letter(ch);
}
bool is_alpha(char32_t ch) { return is_ascii_alpha(ch) || is_unicode_letter(ch); }
std::string collapse(const std::u32string& chars) {
  return utf8_encode(chars);
}
// Arbitrary-precision radix -> decimal string (multiplies a digit vector).
std::string decimal_from_radix(const std::string& digits, int base) {
  std::vector<int> acc{0};
  for (char c : digits) {
    int d;
    if (c >= '0' && c <= '9') d = c - '0';
    else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
    else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
    else d = 0;
    int carry = d;
    for (size_t k = acc.size(); k-- > 0;) {
      int v = acc[k] * base + carry;
      acc[k] = v % 10;
      carry = v / 10;
    }
    while (carry) { acc.insert(acc.begin(), carry % 10); carry /= 10; }
  }
  std::string out;
  bool started = false;
  for (int d : acc) {
    if (d == 0 && !started) continue;
    started = true;
    out += static_cast<char>('0' + d);
  }
  return out.empty() ? "0" : out;
}
bool decimal_gt_max(const std::string& dec) {
  const std::string max = "9223372036854775807";
  if (dec.size() != max.size()) return dec.size() > max.size();
  return dec > max;
}
}  // namespace

Lexer::Lexer(const std::string& source, const std::string& file,
             DiagnosticBag& bag)
    : src_(utf8_decode(source), file), bag_(bag) {
  // A shebang line is not part of the language: blank it, keeping offsets.
  if (src_.text.size() >= 2 && src_.text[0] == U'#' && src_.text[1] == U'!' &&
      !(src_.text.size() >= 3 && src_.text[2] == U'[')) {
    size_t end = 0;
    while (end < src_.text.size() && src_.text[end] != U'\n') ++end;
    for (size_t k = 0; k < end; ++k) src_.text[k] = U' ';
  }
}

Token Lexer::emit(const std::string& kind, const std::string& text, Json value,
                  int line, int col, int offset) {
  Token t;
  t.kind = kind;
  t.text = text;
  t.value = std::move(value);
  t.span = src_.make_span(line, col, offset);
  t.leading_newlines = newlines_since_token_;
  tokens_.push_back(t);
  newlines_since_token_ = 0;
  return t;
}

void Lexer::emit_newline() {
  int line = src_.line, col = src_.col, offset = static_cast<int>(src_.i);
  src_.advance();
  if (paren_depth_ > 0) { ++newlines_since_token_; return; }
  if (!tokens_.empty() && tokens_.back().kind == "NEWLINE") {
    ++newlines_since_token_;
    Token& previous = tokens_.back();
    previous.span = src_.make_span(previous.span.start_line,
                                   previous.span.start_col,
                                   previous.span.start_offset);
    return;
  }
  Token t;
  t.kind = "NEWLINE";
  t.text = "\n";
  t.span = src_.make_span(line, col, offset);
  t.leading_newlines = newlines_since_token_;
  tokens_.push_back(t);
  newlines_since_token_ = 0;
}

void Lexer::error(const std::string& code, int line, int col, int offset,
                  std::vector<JsonPair> args) {
  bag_.add(code, src_.make_span(line, col, offset), std::move(args));
}

void Lexer::newline_from_cr(int line, int col, int offset) {
  if (paren_depth_ > 0) { ++newlines_since_token_; return; }
  Token t;
  t.kind = "NEWLINE";
  t.text = "\r";
  t.span = src_.make_span(line, col, offset);
  t.leading_newlines = newlines_since_token_;
  tokens_.push_back(t);
  newlines_since_token_ = 0;
}

void Lexer::doc_comment() {
  int line = src_.line, col = src_.col, offset = static_cast<int>(src_.i);
  src_.advance(); src_.advance(); src_.advance();  // ///
  std::u32string content;
  while (!src_.at_end() && src_.peek() != U'\r' && src_.peek() != U'\n')
    content += src_.advance();
  std::string text = utf8_encode(content);
  if (!text.empty() && text[0] == ' ') text.erase(0, 1);
  emit("DOC_COMMENT", text, Json::string(text), line, col, offset);
}

void Lexer::block_comment() {
  int line = src_.line, col = src_.col, offset = static_cast<int>(src_.i);
  src_.advance(); src_.advance();  // /*
  int depth = 1;
  while (!src_.at_end()) {
    if (src_.peek() == U'/' && src_.peek(1) == U'*') {
      src_.advance(); src_.advance(); ++depth; continue;
    }
    if (src_.peek() == U'*' && src_.peek(1) == U'/') {
      src_.advance(); src_.advance(); --depth;
      if (depth == 0) return;
      continue;
    }
    src_.advance();
  }
  error("E0006", line, col, offset);
}

void Lexer::identifier(int line, int col, int offset) {
  std::u32string chars;
  while (!src_.at_end() && is_ident_char(src_.peek()))
    chars += src_.advance();
  std::string text = utf8_encode(chars);
  if (is_keyword(text) || is_type_keyword(text))
    emit(text, text, Json::null(), line, col, offset);
  else
    emit("IDENT", text, Json::string(text), line, col, offset);
}

void Lexer::unicode_identifier(int line, int col, int offset) {
  std::u32string chars;
  while (!src_.at_end() && is_alnum(src_.peek()))
    chars += src_.advance();
  std::string text = utf8_encode(chars);
  error("E0009", line, col, offset, {{"name", Json::string(text)}});
  emit("IDENT", text, Json::null(), line, col, offset);
}

void Lexer::validate_digit_separators(const std::string& raw, int line,
                                      int col, int offset,
                                      const std::string& kind) {
  if (raw.empty()) return;
  if (raw.front() == '_' || raw.back() == '_' || raw.find("__") != std::string::npos)
    error("E0005", line, col, offset,
          {{"literal", Json::string(kind + " digits with misplaced `_`")}});
}

void Lexer::check_int_range(int64_t value, int line, int col, int offset) {
  if (value > INT64_MAX)  // unreachable for int64; kept for parity
    error("E0007", line, col, offset, {{"value", Json::integer(value)}});
}

bool Lexer::long_suffix_ahead() const {
  char32_t c = src_.peek();
  if (c != U'L' && c != U'l') return false;
  char32_t n = src_.peek(1);
  return !(is_alnum(n) || n == U'_');
}

void Lexer::emit_number(const std::string& kind, size_t start_i, Json value,
                        int line, int col, int offset) {
  std::string out_kind = kind;
  if (long_suffix_ahead()) { src_.advance(); out_kind = "LONG"; }
  emit(out_kind, src_.slice(start_i, src_.i), std::move(value), line, col, offset);
}

void Lexer::number(int line, int col, int offset) {
  size_t start_i = src_.i;
  if (src_.peek() == U'0' && (src_.peek(1) == U'x' || src_.peek(1) == U'X')) {
    src_.advance(); src_.advance();
    std::u32string digits;
    while (!src_.at_end() && ((src_.peek() >= U'0' && src_.peek() <= U'9') ||
           (src_.peek() >= U'a' && src_.peek() <= U'f') ||
           (src_.peek() >= U'A' && src_.peek() <= U'F') || src_.peek() == U'_'))
      digits += src_.advance();
    std::string raw = collapse(digits);
    validate_digit_separators(raw, line, col, offset, "hexadecimal");
    std::string clean;
    for (char32_t c : digits) if (c != U'_') clean += static_cast<char>(c);
    std::string dec = clean.empty() ? "0" : decimal_from_radix(clean, 16);
    if (clean.empty())
      error("E0005", line, col, offset, {{"literal", Json::string("0x" + raw)}});
    else if (decimal_gt_max(dec))
      error("E0007", line, col, offset, {{"value", Json::raw_number(dec)}});
    emit_number("INT", start_i, Json::raw_number(dec), line, col, offset);
    return;
  }
  if (src_.peek() == U'0' && (src_.peek(1) == U'b' || src_.peek(1) == U'B')) {
    src_.advance(); src_.advance();
    std::u32string digits;
    while (!src_.at_end() && (src_.peek() == U'0' || src_.peek() == U'1' ||
                              src_.peek() == U'_'))
      digits += src_.advance();
    std::string raw = collapse(digits);
    validate_digit_separators(raw, line, col, offset, "binary");
    std::string clean;
    for (char32_t c : digits) if (c != U'_') clean += static_cast<char>(c);
    std::string dec = clean.empty() ? "0" : decimal_from_radix(clean, 2);
    if (clean.empty())
      error("E0005", line, col, offset, {{"literal", Json::string("0b" + raw)}});
    else if (decimal_gt_max(dec))
      error("E0007", line, col, offset, {{"value", Json::raw_number(dec)}});
    emit_number("INT", start_i, Json::raw_number(dec), line, col, offset);
    return;
  }

  std::u32string digits;
  while (!src_.at_end() && (is_ascii_digit(src_.peek()) || src_.peek() == U'_'))
    digits += src_.advance();
  std::string raw = collapse(digits);
  validate_digit_separators(raw, line, col, offset, "decimal");
  bool is_float = false;
  bool after_member_dot = start_i > 0 && src_.text[start_i - 1] == U'.';
  if (src_.peek() == U'.' && is_ascii_digit(src_.peek(1)) && !after_member_dot) {
    is_float = true;
    digits += src_.advance();  // .
    std::u32string frac;
    while (!src_.at_end() && (is_ascii_digit(src_.peek()) || src_.peek() == U'_'))
      frac += src_.advance();
    validate_digit_separators(collapse(frac), line, col, offset, "float");
    for (char32_t c : frac) digits += c;
  }
  if (src_.peek() == U'e' || src_.peek() == U'E') {
    size_t ahead = 1;
    if (src_.peek(ahead) == U'+' || src_.peek(ahead) == U'-') ++ahead;
    if (is_ascii_digit(src_.peek(ahead))) {
      is_float = true;
      digits += src_.advance();  // e
      if (src_.peek() == U'+' || src_.peek() == U'-') digits += src_.advance();
      std::u32string exp;
      while (!src_.at_end() && (is_ascii_digit(src_.peek()) || src_.peek() == U'_'))
        exp += src_.advance();
      validate_digit_separators(collapse(exp), line, col, offset, "exponent");
      for (char32_t c : exp) digits += c;
    }
  }
  std::string text = src_.slice(start_i, src_.i);
  std::string clean;
  for (char32_t c : digits) if (c != U'_') clean += static_cast<char>(c);
  if (is_float) {
    double value = std::strtod(clean.c_str(), nullptr);
    emit("FLOAT", text, Json::floating(value), line, col, offset);
  } else {
    std::string dec = clean.empty() ? "0" : decimal_from_radix(clean, 10);
    if (long_suffix_ahead())
      emit_number("LONG", start_i, Json::raw_number(dec), line, col, offset);
    else {
      if (decimal_gt_max(dec))
        error("E0007", line, col, offset, {{"value", Json::raw_number(dec)}});
      emit("INT", text, Json::raw_number(dec), line, col, offset);
    }
  }
}

std::string Lexer::decode_escape(int line, int col, int offset) {
  if (src_.at_end()) {
    error("E0003", line, col, offset, {{"escape", Json::string("\\")}});
    return "";
  }
  char32_t ch = src_.advance();
  const std::vector<std::pair<char32_t, std::string>> simple = {
      {U'n', "\n"}, {U't', "\t"}, {U'r', "\r"},
      {U'0', std::string(1, '\0')},
      {U'\\', "\\"}, {U'\'', "'"}, {U'"', "\""},
  };
  for (const auto& p : simple)
    if (p.first == ch) return p.second;
  if (ch == U'u') {
    if (src_.peek() != U'{') {
      error("E0008", line, col, offset, {{"escape", Json::string("\\u")}});
      return "";
    }
    src_.advance();
    std::string digits;
    while (!src_.at_end() && src_.peek() != U'}')
      digits += static_cast<char>(src_.advance());
    if (src_.at_end()) {
      error("E0008", line, col, offset, {{"escape", Json::string("\\u{...}")}});
      return "";
    }
    src_.advance();
    bool valid = !digits.empty() && digits.size() <= 6;
    for (char c : digits)
      if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') ||
            (c >= 'A' && c <= 'F'))) valid = false;
    if (!valid) {
      error("E0008", line, col, offset,
            {{"escape", Json::string("\\u{" + digits + "}")}});
      return "";
    }
    long cp = std::strtol(digits.c_str(), nullptr, 16);
    if (cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF)) {
      error("E0008", line, col, offset,
            {{"escape", Json::string("\\u{" + digits + "}")}});
      return "\uFFFD";
    }
    std::u32string one(1, static_cast<char32_t>(cp));
    return utf8_encode(one);
  }
  error("E0003", line, col, offset,
        {{"escape", Json::string("\\" + utf8_encode(std::u32string(1, ch)))}});
  return utf8_encode(std::u32string(1, ch));
}

void Lexer::string_literal(int line, int col, int offset, bool raw) {
  if (raw) { raw_string(line, col, offset); return; }
  src_.advance();  // opening quote
  std::string chars;
  bool terminated = false;
  while (!src_.at_end()) {
    char32_t ch = src_.peek();
    if (ch == U'"') { src_.advance(); terminated = true; break; }
    if (ch == U'\r' || ch == U'\n') break;
    if (ch == U'\\') {
      int el = src_.line, ec = src_.col, eo = static_cast<int>(src_.i);
      src_.advance();
      chars += decode_escape(el, ec, eo);
      continue;
    }
    chars += utf8_encode(std::u32string(1, src_.advance()));
  }
  if (!terminated) error("E0002", line, col, offset);
  emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
}

void Lexer::raw_string(int line, int col, int offset) {
  src_.advance();  // opening quote
  if (src_.peek() == U'"' && src_.peek(1) == U'"') {
    src_.advance(); src_.advance();
    std::string chars;
    while (!src_.at_end()) {
      if (src_.peek() == U'"' && src_.peek(1) == U'"' && src_.peek(2) == U'"') {
        src_.advance(); src_.advance(); src_.advance();
        emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
        return;
      }
      chars += utf8_encode(std::u32string(1, src_.advance()));
    }
    error("E0002", line, col, offset);
    emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
    return;
  }
  std::string chars;
  bool terminated = false;
  while (!src_.at_end()) {
    if (src_.peek() == U'\r' || src_.peek() == U'\n') break;
    if (src_.peek() == U'"') { src_.advance(); terminated = true; break; }
    chars += utf8_encode(std::u32string(1, src_.advance()));
  }
  if (!terminated) error("E0002", line, col, offset);
  emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
}

void Lexer::multiline_string(int line, int col, int offset) {
  src_.advance(); src_.advance(); src_.advance();  // """
  std::string chars;
  while (!src_.at_end()) {
    if (src_.peek() == U'"' && src_.peek(1) == U'"' && src_.peek(2) == U'"') {
      src_.advance(); src_.advance(); src_.advance();
      emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
      return;
    }
    if (src_.peek() == U'\\') {
      int el = src_.line, ec = src_.col, eo = static_cast<int>(src_.i);
      src_.advance();
      chars += decode_escape(el, ec, eo);
      continue;
    }
    chars += utf8_encode(std::u32string(1, src_.advance()));
  }
  error("E0002", line, col, offset);
  emit("STR", src_.slice(offset, src_.i), Json::string(chars), line, col, offset);
}

void Lexer::char_literal(int line, int col, int offset) {
  src_.advance();  // '
  std::string chars;
  if (src_.at_end() || src_.peek() == U'\r' || src_.peek() == U'\n') {
    error("E0004", line, col, offset, {{"reason", Json::string("unterminated")}});
    emit("CHAR", "", Json::null(), line, col, offset);
    return;
  }
  while (!src_.at_end() && src_.peek() != U'\'') {
    if (src_.peek() == U'\r' || src_.peek() == U'\n') {
      error("E0004", line, col, offset, {{"reason", Json::string("unterminated")}});
      break;
    }
    if (src_.peek() == U'\\') {
      int el = src_.line, ec = src_.col, eo = static_cast<int>(src_.i);
      src_.advance();
      chars += decode_escape(el, ec, eo);
      continue;
    }
    chars += utf8_encode(std::u32string(1, src_.advance()));
  }
  if (src_.peek() == U'\'') src_.advance();
  std::u32string value = utf8_decode(chars);
  if (value.size() != 1)
    error("E0004", line, col, offset,
          {{"reason", Json::string(value.empty() ? "empty" : "multiple_characters")}});
  Json v = value.empty() ? Json::null()
                         : Json::integer(static_cast<int64_t>(value[0]));
  emit("CHAR", src_.slice(offset, src_.i), std::move(v), line, col, offset);
}

std::vector<Token> Lexer::tokenize() {
  while (!src_.at_end()) {
    char32_t ch = src_.peek();
    int line = src_.line, col = src_.col, offset = static_cast<int>(src_.i);

    if (ch == U' ' || ch == U'\t' || ch == U'\f' || ch == U'\v') {
      src_.advance(); continue;
    }
    if (ch == U'\r') {
      if (src_.peek(1) == U'\n') { src_.advance(); emit_newline(); }
      else { src_.advance(); newline_from_cr(line, col, offset); }
      continue;
    }
    if (ch == U'\n') { emit_newline(); continue; }

    if (ch == U'/' && src_.peek(1) == U'/') {
      if (src_.peek(2) == U'/') doc_comment();
      else while (!src_.at_end() && src_.peek() != U'\r' && src_.peek() != U'\n')
        src_.advance();
      continue;
    }
    if (ch == U'/' && src_.peek(1) == U'*') { block_comment(); continue; }

    if (ch == U'r' && src_.peek(1) == U'"') {
      src_.advance();
      string_literal(line, col, offset, true);
      continue;
    }
    if (ch == U'"') {
      if (src_.peek(1) == U'"' && src_.peek(2) == U'"')
        multiline_string(line, col, offset);
      else
        string_literal(line, col, offset, false);
      continue;
    }
    if (ch == U'\'') { char_literal(line, col, offset); continue; }
    if (is_ascii_digit(ch)) { number(line, col, offset); continue; }
    if (ch == U'_' || is_ascii_alpha(ch)) { identifier(line, col, offset); continue; }
    if (ch != U'_' && ch > 0x7F && (is_alpha(ch) || ch == U'_')) {
      unicode_identifier(line, col, offset); continue;
    }

    std::string matched;
    for (const auto& punct : punctuation()) {
      bool same = true;
      for (size_t k = 0; k < punct.size(); ++k)
        if (src_.i + k >= src_.text.size() ||
            static_cast<unsigned char>(punct[k]) != src_.text[src_.i + k]) {
          same = false; break;
        }
      if (same) { matched = punct; break; }
    }
    if (!matched.empty()) {
      for (size_t k = 0; k < matched.size(); ++k) src_.advance();
      if (matched == "(" || matched == "[") ++paren_depth_;
      else if ((matched == ")" || matched == "]") && paren_depth_ > 0) --paren_depth_;
      emit(matched, matched, Json::null(), line, col, offset);
      continue;
    }

    src_.advance();
    error("E0001", line, col, offset,
          {{"ch", Json::string(utf8_encode(std::u32string(1, ch)))}});
  }
  Token t;
  t.kind = "EOF";
  t.text = "";
  t.span = src_.make_span(src_.line, src_.col, static_cast<int>(src_.i));
  t.leading_newlines = newlines_since_token_;
  tokens_.push_back(t);
  return tokens_;
}

std::vector<Token> tokenize(const std::string& source, const std::string& file,
                            DiagnosticBag& bag) {
  return Lexer(source, file, bag).tokenize();
}

Json tokens_to_json(const std::vector<Token>& tokens, const DiagnosticBag& bag) {
  Json out = Json::array();
  for (const Token& t : tokens) {
    Json j = Json::object();
    j.add("kind", Json::string(t.kind));
    j.add("text", Json::string(t.text));
    j.add("value", t.value);
    j.add("span", span_to_json(t.span));
    j.add("leading_newlines", Json::integer(t.leading_newlines));
    out.push(std::move(j));
  }
  Json diags = Json::array();
  for (const Diagnostic& d : bag.items) {
    Json j = Json::object();
    j.add("code", Json::string(d.code));
    j.add("span", span_to_json(d.span));
    Json args = Json::object();
    for (const auto& p : d.args) args.add(p.first, p.second);
    j.add("args", std::move(args));
    diags.push(std::move(j));
  }
  Json root = Json::object();
  root.add("tokens", std::move(out));
  root.add("diagnostics", std::move(diags));
  return root;
}

}  // namespace larkin

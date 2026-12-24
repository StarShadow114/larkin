// 1:1 C++ port of larkin/lexer.py (0.2.5 golden implementation).
#ifndef LARKIN_LEXER_HPP
#define LARKIN_LEXER_HPP

#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

std::string utf8_encode(const std::u32string& text);
std::u32string utf8_decode(const std::string& bytes);

struct SourceCursor {
  std::u32string text;
  std::string file;
  size_t i = 0;
  int line = 1;
  int col = 1;

  SourceCursor(std::u32string t, std::string f)
      : text(std::move(t)), file(std::move(f)) {}
  char32_t peek(size_t ahead = 0) const {
    size_t k = i + ahead;
    return k < text.size() ? text[k] : 0;
  }
  bool at_end() const { return i >= text.size(); }
  char32_t advance() {
    char32_t ch = text[i++];
    if (ch == U'\n') { ++line; col = 1; }
    else ++col;
    return ch;
  }
  Span make_span(int start_line, int start_col, int start_offset) const {
    Span s;
    s.file = file;
    s.start_line = start_line;
    s.start_col = start_col;
    s.start_offset = start_offset;
    s.end_line = line;
    s.end_col = col;
    s.end_offset = static_cast<int>(i);
    return s;
  }
  std::string slice(size_t from, size_t to) const {
    return utf8_encode(std::u32string(text.begin() + from, text.begin() + to));
  }
};

class Lexer {
 public:
  Lexer(const std::string& source, const std::string& file, DiagnosticBag& bag);
  std::vector<Token> tokenize();

 private:
  SourceCursor src_;
  DiagnosticBag& bag_;
  std::vector<Token> tokens_;
  int paren_depth_ = 0;
  int newlines_since_token_ = 0;

  Token emit(const std::string& kind, const std::string& text, Json value,
             int line, int col, int offset);
  void emit_newline();
  void error(const std::string& code, int line, int col, int offset,
             std::vector<JsonPair> args = {});

  void doc_comment();
  void block_comment();
  void identifier(int line, int col, int offset);
  void unicode_identifier(int line, int col, int offset);
  void number(int line, int col, int offset);
  void string_literal(int line, int col, int offset, bool raw);
  void raw_string(int line, int col, int offset);
  void multiline_string(int line, int col, int offset);
  void char_literal(int line, int col, int offset);
  std::string decode_escape(int line, int col, int offset);

  bool long_suffix_ahead() const;
  void emit_number(const std::string& kind, size_t start_i, Json value,
                   int line, int col, int offset);
  void validate_digit_separators(const std::string& raw, int line, int col,
                                 int offset, const std::string& kind);
  void check_int_range(int64_t value, int line, int col, int offset);
  void newline_from_cr(int line, int col, int offset);
};

std::vector<Token> tokenize(const std::string& source, const std::string& file,
                            DiagnosticBag& bag);
Json tokens_to_json(const std::vector<Token>& tokens,
                    const DiagnosticBag& bag);

}  // namespace larkin
#endif  // LARKIN_LEXER_HPP

// larkin/diag.hpp — Rust-style bilingual coloured diagnostics for the C++
// line. 1:1 port of larkin/diag.py's Renderer + larkin/i18n.py's I18n over
// the same messages/en.yml and messages/zh.yml tables the Python 0.2.5 line
// consumes. No third-party dependency: the YAML subset is parsed here.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "larkin/core.hpp"

namespace larkin {

// A secondary source annotation ("variable defined here").
struct DiagLabel {
  Span span;
  std::string key;
  std::vector<JsonPair> args;
};

// A free-standing note/help line attached to a diagnostic.
struct DiagNote {
  std::string key;
  std::vector<JsonPair> args;
};

// One compiler or runtime diagnostic. `severity` may be empty (derived from
// the code prefix), "error", "warning" or "note". `expected` marks a
// diagnostic that the harness declared as expected (snapshot mode).
struct DiagnosticFull {
  std::string code;
  Span span;
  std::vector<JsonPair> args;
  std::vector<DiagLabel> labels;
  std::vector<DiagNote> notes;
  std::string severity;
  bool expected = false;
  std::string explain_override;
  std::string help_override;
};

struct RuntimeFrame {
  std::string function;
  Span span;
};

// Loaded message table for one language, with English fallback.
class MessageTable {
 public:
  bool load(const std::string& lang, const std::string& messages_dir);
  std::string get(const std::string& key,
                  const std::vector<JsonPair>& args = {}) const;
  std::string label(const std::string& key,
                    const std::vector<JsonPair>& args = {}) const;
  std::string title(const std::string& code,
                    const std::vector<JsonPair>& args = {}) const;
  const std::string& lang() const { return lang_; }

 private:
  std::string lang_;
  std::map<std::string, std::string> flat_;
  std::map<std::string, std::string> fallback_;
};

// Rust-style renderer: coloured severity header, source excerpts with
// carets, = explanation:, = help:, = note:, jump hints, footers and
// runtime stack traces. colour: "auto", "always" or "never".
class Renderer {
 public:
  Renderer(MessageTable table, std::string color = "auto",
           bool stream_is_tty = true);

  std::string render(const DiagnosticFull& diag) const;
  std::string render_all(const std::vector<DiagnosticFull>& diags) const;
  std::string render_runtime_error(const std::string& code, const Span& span,
                                   const std::vector<RuntimeFrame>& trace,
                                   const std::vector<JsonPair>& args = {}) const;
  std::string footer(const std::vector<DiagnosticFull>& diags) const;
  std::string severity(const DiagnosticFull& diag) const;

  bool colored() const { return color_; }

 private:
  std::string p(const std::string& text, const std::string& style) const;
  std::string sev_color(const std::string& sev) const;
  std::vector<std::string> render_snippet(const Span& span,
                                          const std::string& label_text,
                                          const DiagnosticFull& diag,
                                          const std::string& sev) const;
  std::vector<std::string> lines(const std::string& file) const;

  MessageTable table_;
  bool color_ = false;
  mutable std::map<std::string, std::vector<std::string>> cache_;
};

// Convert a plain DiagnosticBag (the C++ front end's collection type) into
// full diagnostics ready for the Renderer.
std::vector<DiagnosticFull> lift(const DiagnosticBag& bag);
DiagnosticFull lift_one(const Diagnostic& d);

// Convenience: render a whole bag to stderr and return the error count.
int report(const DiagnosticBag& bag, const std::string& lang,
           const std::string& messages_dir, const std::string& color,
           const std::vector<std::string>& expected = {});

}  // namespace larkin

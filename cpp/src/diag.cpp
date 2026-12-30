// larkin/diag.cpp — Rust-style bilingual coloured diagnostics for the C++
// line. Byte-for-byte compatible with larkin/diag.py's Renderer output.
#include "larkin/diag.hpp"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <unistd.h>

namespace larkin {
namespace {

// ---- ANSI palette (larkin/diag.py::_Palette) ------------------------------
const char* RESET = "\x1b[0m";
const char* ERROR = "\x1b[1;31m";
const char* WARNING = "\x1b[1;33m";
const char* NOTE = "\x1b[1;36m";
const char* LOCATION = "\x1b[1;34m";
const char* LINE_NO = "\x1b[90m";
const char* DIM = "\x1b[2m";
const char* BOLD = "\x1b[1m";

std::string trim(const std::string& s) {
  size_t a = 0, b = s.size();
  while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
  while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
  return s.substr(a, b - a);
}

std::string unquote(std::string s) {
  s = trim(s);
  if (s.size() >= 2 && s.front() == '"' && s.back() == '"') {
    s = s.substr(1, s.size() - 2);
    std::string out;
    for (size_t i = 0; i < s.size(); ++i) {
      if (s[i] == '\\' && i + 1 < s.size()) {
        char c = s[++i];
        switch (c) {
          case 'n': out += '\n'; break;
          case 't': out += '\t'; break;
          case 'r': out += '\r'; break;
          case '0': out += '\0'; break;
          default: out += c; break;
        }
      } else out += s[i];
    }
    return out;
  }
  return s;
}

std::string arg_value(const std::vector<JsonPair>& args,
                      const std::string& key) {
  for (const auto& kv : args) {
    if (kv.first != key) continue;
    const Json& v = kv.second;
    if (v.kind == Json::Kind::Str) return v.s;
    if (v.kind == Json::Kind::Int) return std::to_string(v.i);
    if (v.kind == Json::Kind::Bool) return v.b ? "true" : "false";
    if (v.kind == Json::Kind::Float) return std::to_string(v.f);
  }
  return "";
}

std::string substitute(const std::string& text,
                       const std::vector<JsonPair>& args) {
  std::string out;
  for (size_t i = 0; i < text.size();) {
    if (text[i] == '{') {
      size_t end = text.find('}', i + 1);
      if (end != std::string::npos) {
        std::string key = text.substr(i + 1, end - i - 1);
        std::string val = arg_value(args, key);
        if (!val.empty()) { out += val; i = end + 1; continue; }
      }
    }
    out += text[i++];
  }
  return out;
}

// Parse the same YAML subset as larkin/yamlparse.py needs for messages:
//   CODE:\n  title: "..."\n  explain: |\n    lines...\n  help: | ...
// plus the top-level `labels:` and `footer:` maps.
bool parse_messages(const std::string& path,
                    std::map<std::string, std::string>& flat) {
  std::ifstream in(path);
  if (!in) return false;
  std::vector<std::string> ls;
  std::string line;
  while (std::getline(in, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    ls.push_back(line);
  }
  std::string section;   // current top-level key (code / labels / footer)
  std::string field;     // current indented field
  std::string block;     // accumulating | block scalar
  auto flush = [&]() {
    if (!section.empty() && !field.empty() && !block.empty()) {
      while (!block.empty() && block.back() == '\n') block.pop_back();
      flat[section + "." + field] = block;
    }
    block.clear(); field.clear();
  };
  for (const std::string& l : ls) {
    if (trim(l).empty() || trim(l)[0] == '#') {
      if (!block.empty() && trim(l).empty()) block += "\n";
      continue;
    }
    size_t indent = 0;
    while (indent < l.size() && l[indent] == ' ') ++indent;
    std::string t = trim(l);
    if (indent == 0 && t.back() == ':') {
      flush();
      section = t.substr(0, t.size() - 1);
      continue;
    }
    if (section.empty()) continue;
    size_t colon = t.find(':');
    if (colon == std::string::npos) {
      if (!field.empty() && indent >= 4) {
        // Block scalar body: strip exactly the leading 4-space indent.
        std::string body = l;
        size_t cut = 0;
        while (cut < 4 && cut < body.size() && body[cut] == ' ') ++cut;
        if (cut) body = body.substr(cut);
        block += body + "\n";
      }
      continue;
    }
    std::string key = trim(t.substr(0, colon));
    std::string val = trim(t.substr(colon + 1));
    if (val == "|") { flush(); field = key; block.clear(); continue; }
    flush();
    flat[section + "." + key] = unquote(val);
  }
  flush();
  return true;
}

bool color_enabled(const std::string& mode, bool tty) {
  // NO_COLOR / TERM=dumb win even over --color always: a user who sets the
  // standard environment variable must never get escape codes in a log.
  if (mode == "never") return false;
  if (std::getenv("NO_COLOR") != nullptr) return false;
  const char* term = std::getenv("TERM");
  if (term && std::string(term) == "dumb") return false;
  if (mode == "always") return true;
  return tty;
}

std::string visual_pad(const std::string& line, int col) {
  std::string out;
  for (int i = 0; i < col - 1 && static_cast<size_t>(i) < line.size(); ++i)
    out += line[i] == '\t' ? '\t' : ' ';
  return out;
}

}  // namespace

// ---- MessageTable ---------------------------------------------------------
bool MessageTable::load(const std::string& lang,
                        const std::string& messages_dir) {
  lang_ = lang == "zh" ? "zh" : "en";
  fallback_.clear();
  flat_.clear();
  std::string want = messages_dir + "/" + lang_ + ".yml";
  if (!parse_messages(want, flat_)) return false;
  if (lang_ != "en") parse_messages(messages_dir + "/en.yml", fallback_);
  return true;
}

std::string MessageTable::get(const std::string& key,
                              const std::vector<JsonPair>& args) const {
  auto it = flat_.find(key);
  if (it == flat_.end() || it->second.empty()) it = fallback_.find(key);
  if (it == fallback_.end() || it->second.empty()) return "";
  return substitute(it->second, args);
}

std::string MessageTable::label(const std::string& key,
                                const std::vector<JsonPair>& args) const {
  return get("labels." + key, args);
}

std::string MessageTable::title(const std::string& code,
                                const std::vector<JsonPair>& args) const {
  return get(code + ".title", args);
}

// ---- Renderer -------------------------------------------------------------
Renderer::Renderer(MessageTable table, std::string color, bool stream_is_tty)
    : table_(std::move(table)), color_(color_enabled(color, stream_is_tty)) {}

std::string Renderer::p(const std::string& text,
                        const std::string& style) const {
  if (!color_ || style.empty() || text.empty()) return text;
  return style + text + RESET;
}

std::string Renderer::sev_color(const std::string& sev) const {
  if (sev == "error") return ERROR;
  if (sev == "warning") return WARNING;
  return NOTE;
}

std::string Renderer::severity(const DiagnosticFull& d) const {
  if (!d.severity.empty()) return d.severity;
  return (!d.code.empty() && d.code[0] == 'W') ? "warning" : "error";
}

std::vector<std::string> Renderer::lines(const std::string& file) const {
  auto it = cache_.find(file);
  if (it != cache_.end()) return it->second;
  std::vector<std::string> out;
  std::ifstream in(file);
  std::string line;
  while (std::getline(in, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    // Expand tabs to 4-space stops, like larkin/diag.py::_expand_tab.
    std::string exp;
    for (char c : line) {
      if (c == '\t') exp += std::string(4 - (exp.size() % 4), ' ');
      else exp += c;
    }
    out.push_back(exp);
  }
  cache_[file] = out;
  return out;
}

std::vector<std::string> Renderer::render_snippet(
    const Span& span, const std::string& label_text,
    const DiagnosticFull& diag, const std::string& sev) const {
  std::vector<std::string> out;
  if (span.file.empty() || span.start_line <= 0) return out;
  std::vector<std::string> src = lines(span.file);
  if (span.start_line > static_cast<int>(src.size())) return out;
  std::string sc = sev_color(sev);
  std::string loc = span.file + ":" + std::to_string(span.start_line) + ":" +
                    std::to_string(span.start_col);
  out.push_back("  " + p("--> ", LOCATION) + p(loc, LOCATION));
  int width = std::max(1, static_cast<int>(std::to_string(span.start_line).size()));
  std::string gutter(width, ' ');
  out.push_back("  " + p(gutter + " |", LINE_NO));
  std::string text = src[span.start_line - 1];
  std::string num = std::to_string(span.start_line);
  out.push_back("  " + p(num, LINE_NO) + " | " + text);
  int col = std::max(1, span.start_col);
  int len = std::max(1, std::min(span.end_col > span.start_col
                                     ? span.end_col - span.start_col : 1,
                                 static_cast<int>(text.size()) - col + 1));
  std::string caret = "  " + p(std::string(width, ' ') + " |", LINE_NO) + " " +
                      visual_pad(text, col) +
                      p(std::string(len, '^'), sc);
  if (!label_text.empty()) caret += " " + p(label_text, sc);
  out.push_back(caret);
  out.push_back("  " + p(gutter + " |", LINE_NO));
  return out;
}

std::string Renderer::render(const DiagnosticFull& diag) const {
  std::string sev = severity(diag);
  std::string sc = sev_color(sev);
  std::string title = table_.title(diag.code, diag.args);
  if (title.empty()) title = diag.code;
  std::vector<std::string> out;
  std::string header = p(sev, sc) + p("[" + diag.code + "]", sc) + ": " + title;
  if (diag.expected) header = p("expected ", NOTE) + header;
  out.push_back(header);

  std::vector<std::string> snippet = render_snippet(diag.span, "", diag, sev);
  out.insert(out.end(), snippet.begin(), snippet.end());
  for (const DiagLabel& label : diag.labels) {
    if (label.span.file == diag.span.file &&
        label.span.start_line == diag.span.start_line) continue;
    std::string text = table_.label(label.key, label.args);
    std::vector<std::string> s = render_snippet(label.span, text, diag, sev);
    out.insert(out.end(), s.begin(), s.end());
  }

  std::string explain = diag.explain_override.empty()
      ? table_.get(diag.code + ".explain", diag.args) : diag.explain_override;
  if (!explain.empty()) {
    out.push_back(p("  = ", NOTE) + p("explanation:", NOTE));
    std::istringstream is(explain);
    std::string l;
    while (std::getline(is, l)) out.push_back("    " + l);
  }
  std::string help = diag.help_override.empty()
      ? table_.get(diag.code + ".help", diag.args) : diag.help_override;
  if (!help.empty()) {
    out.push_back(p("  = ", NOTE) + p("help:", NOTE));
    std::istringstream is(help);
    std::string l;
    while (std::getline(is, l)) out.push_back("    " + l);
  }
  for (const DiagNote& note : diag.notes) {
    std::string text = table_.label(note.key, note.args);
    if (!text.empty()) out.push_back(p("  = note: ", DIM) + text);
  }
  for (const DiagLabel& label : diag.labels) {
    std::string text = table_.label(label.key, label.args);
    std::string loc = label.span.file + ":" +
                      std::to_string(label.span.start_line) + ":" +
                      std::to_string(label.span.start_col);
    out.push_back(p("  = note: ", DIM) + text + " " + p("(" + loc + ")", DIM));
  }
  std::string out_s;
  for (size_t i = 0; i < out.size(); ++i) {
    if (i) out_s += "\n";
    out_s += out[i];
  }
  return out_s;
}

std::string Renderer::render_all(
    const std::vector<DiagnosticFull>& diags) const {
  std::string out;
  for (size_t i = 0; i < diags.size(); ++i) {
    if (i) out += "\n\n";
    out += render(diags[i]);
  }
  return out;
}

std::string Renderer::render_runtime_error(
    const std::string& code, const Span& span,
    const std::vector<RuntimeFrame>& trace,
    const std::vector<JsonPair>& args) const {
  DiagnosticFull d;
  d.code = code; d.span = span; d.args = args;
  std::string text = render(d);
  if (trace.empty()) return text;
  std::string out = text + "\n\n" + p("stack trace:", BOLD);
  for (size_t i = 0; i < trace.size(); ++i) {
    std::string loc = trace[i].span.file + ":" +
                      std::to_string(trace[i].span.start_line) + ":" +
                      std::to_string(trace[i].span.start_col);
    out += "\n  " + p(std::to_string(i), LINE_NO) + "  " +
           p(trace[i].function, NOTE) + " at " + loc;
  }
  return out;
}

std::string Renderer::footer(const std::vector<DiagnosticFull>& diags) const {
  int errors = 0, warnings = 0;
  for (const auto& d : diags) {
    std::string s = severity(d);
    if (s == "error") ++errors;
    else if (s == "warning") ++warnings;
  }
  std::vector<std::string> parts;
  if (errors) {
    std::string t = table_.get("footer.errors", {{"n", Json::string(
        std::to_string(errors))}});
    if (t.empty()) t = "aborting due to " + std::to_string(errors) +
                       " error" + (errors == 1 ? "" : "s");
    parts.push_back(p(t, ERROR));
  }
  if (warnings) {
    std::string t = table_.get("footer.warnings", {{"n", Json::string(
        std::to_string(warnings))}});
    if (t.empty()) t = std::to_string(warnings) + " warning" +
                       (warnings == 1 ? "" : "s");
    parts.push_back(p(t, WARNING));
  }
  std::string out;
  for (size_t i = 0; i < parts.size(); ++i) {
    if (i) out += "  ";
    out += parts[i];
  }
  return out;
}

// ---- Bag lifting ----------------------------------------------------------
DiagnosticFull lift_one(const Diagnostic& d) {
  DiagnosticFull f;
  f.code = d.code; f.span = d.span; f.args = d.args;
  return f;
}

std::vector<DiagnosticFull> lift(const DiagnosticBag& bag) {
  std::vector<DiagnosticFull> out;
  for (const auto& d : bag.items) out.push_back(lift_one(d));
  return out;
}

int report(const DiagnosticBag& bag, const std::string& lang,
           const std::string& messages_dir, const std::string& color,
           const std::vector<std::string>& expected) {
  std::vector<DiagnosticFull> ds = lift(bag);
  for (auto& d : ds)
    if (std::find(expected.begin(), expected.end(), d.code) != expected.end())
      d.expected = true;
  MessageTable table;
  if (!table.load(lang, messages_dir)) {
    // No message table (standalone binary): degrade to plain text rather
    // than swallowing the diagnostic entirely.
    if (!ds.empty()) {
      for (const auto& d : ds)
        std::fprintf(stderr, "%s[%s]: %s at %s:%d:%d\n",
                     (!d.code.empty() && d.code[0] == 'W') ? "warning" : "error",
                     d.code.c_str(), d.code.c_str(), d.span.file.c_str(),
                     d.span.start_line, d.span.start_col);
    }
    int n = 0;
    for (const auto& d : ds)
      if ((!d.code.empty() && d.code[0] == 'W') == false && !d.expected) ++n;
    return n;
  }
  Renderer r(table, color, isatty(2) != 0);
  if (!ds.empty()) std::fprintf(stderr, "%s\n", r.render_all(ds).c_str());
  std::string f = r.footer(ds);
  if (!f.empty()) std::fprintf(stderr, "%s\n", f.c_str());
  int errors = 0;
  for (const auto& d : ds)
    if (r.severity(d) == "error" && !d.expected) ++errors;
  return errors;
}

}  // namespace larkin

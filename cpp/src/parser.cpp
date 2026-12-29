// C++ parser — Snapshot 1 subset of larkin/parser.py.
// Constructs not yet ported set `unsupported` and are reported honestly.
#include "larkin/parser.hpp"
#include "larkin/lexer.hpp"

#include <algorithm>
#include <set>
#include <functional>

namespace larkin {

namespace {
const std::vector<std::vector<std::string>> kBinaryLevels = {
    {"||", "or"}, {"&&", "and"}, {"|"}, {"^"}, {"&"},
    {"==", "!="}, {"<", "<=", ">", ">="}, {"__is__"},
    {"<<", ">>"}, {"+", "-"}, {"*", "/", "%"},
};
const std::set<std::string> kAssignOps = {"=", "+=", "-=", "*=", "/=", "%="};

NodeValue nlist(const std::vector<NodePtr>& v) { return NodeValue::nodes(v); }
NodeValue s(const std::string& v) { return NodeValue::str(v); }
NodeValue b(bool v) { return NodeValue::boolean(v); }
NodeValue n(NodePtr v) { return NodeValue::nd(std::move(v)); }
NodeValue empty() { return NodeValue::values({}); }
}  // namespace

class Parser {
 public:
  Parser(const std::vector<Token>& tokens, const std::string& file,
         const std::string& module_path)
      : t_(tokens), file_(file), module_path_(module_path) {}

  ParseResult run() {
    ParseResult result;
    result.module = parse_module();
    result.diagnostics = bag_.items;
    result.unsupported = unsupported_;
    return result;
  }

 private:
  const std::vector<Token>& t_;
  std::string file_, module_path_;
  size_t index_ = 0;
  DiagnosticBag bag_;
  std::string unsupported_;
  int bracket_depth_ = 0;
  bool no_range_ = false;  // inside `[ ... ]`, `..` belongs to a slice
  bool allow_struct_literal_ = true;  // false while parsing a condition
  bool suppress_assign_ = false;      // believe's lhs uses _parse_range
  bool no_as_cast_ = false;           // with-binding `as name` is not a cast
  std::vector<NodePtr> pending_type_args_;

  const Token& current() const { return t_[std::min(index_, t_.size() - 1)]; }
  const Token& peek(size_t off = 1) const {
    return t_[std::min(index_ + off, t_.size() - 1)];
  }
  const std::string& kind() const { return current().kind; }
  bool at(const std::string& k) const { return current().kind == k; }
  bool at_any(std::initializer_list<const char*> ks) const {
    for (auto k : ks) if (at(k)) return true;
    return false;
  }
  Token advance() {
    Token tok = current();
    if (index_ + 1 < t_.size()) ++index_;
    return tok;
  }
  Span prev_span() const {
    return t_[index_ > 0 ? index_ - 1 : index_].span;
  }
  void skip_newlines() { while (at("NEWLINE")) advance(); }
  const Token& peek_non_newline() const {
    size_t i = index_;
    while (i < t_.size() && t_[i].kind == "NEWLINE") ++i;
    return t_[std::min(i, t_.size() - 1)];
  }
  bool skip_newline_before(std::initializer_list<const char*> ks) {
    if (!at("NEWLINE")) return false;
    for (auto k : ks) if (peek_non_newline().kind == k) {
      skip_newlines(); return true;
    }
    return false;
  }
  static Span merge(const Span& a, const Span& b) { return merge_spans(&a, &b); }
  Span span_of(const Token& tok) const { return tok.span; }
  void error(const std::string& code, const Span& sp) {
    bag_.add(code, sp);
  }
  void unsupported(const std::string& reason) {
    if (unsupported_.empty()) unsupported_ = reason;
  }
  bool expect(const std::string& k) {
    if (at(k)) { advance(); return true; }
    error("E1001", current().span);
    return false;
  }
  std::string ident_text(const Token& tok) { return tok.text; }

  NodePtr node(const std::string& kind, const Span& sp,
               std::vector<Field> fields) {
    return make_node(kind, sp, std::move(fields));
  }

  // -- types -------------------------------------------------------------
  NodePtr parse_type() {
    Token start = current();
    if (at("[")) {
      advance();
      NodePtr elem = parse_type();
      expect("]");
      return node("TypeArray", merge(start.span, prev_span()), {{"elem", n(elem)}});
    }
    if (at("(")) {
      advance();
      std::vector<NodePtr> items;
      if (!at(")")) {
        items.push_back(parse_type());
        while (at(",")) { advance(); items.push_back(parse_type()); }
      }
      expect(")");
      return node("TypeTuple", merge(start.span, prev_span()),
                  {{"items", nlist(items)}});
    }
    if (at("&")) {
      advance();
      if (at("mut")) advance();
      NodePtr inner = parse_type();
      return node("TypePtr", merge(start.span, prev_span()), {{"inner", n(inner)}});
    }
    if (at("fn")) {
      advance();
      expect("(");
      std::vector<NodePtr> params;
      if (!at(")")) {
        params.push_back(parse_type());
        while (at(",")) { advance(); params.push_back(parse_type()); }
      }
      expect(")");
      expect("->");
      NodePtr ret = parse_type();
      return node("TypeFn", merge(start.span, prev_span()),
                  {{"params", nlist(params)}, {"ret", n(ret)}});
    }
    if (current().kind != "IDENT" && !is_type_keyword(current().kind)) {
      error("E1006", current().span);
      return node("TypeName", current().span,
                  {{"name", s(current().text)}, {"args", empty()},
                   {"qualifier", empty()}});
    }
    Token name = advance();
    std::vector<std::string> qualifier;
    std::vector<NodePtr> args;
    if (at("::")) {
      // Qualified type name: m::Type
      qualifier.push_back(name.text);
      while (at("::")) {
        advance();
        if (current().kind == "IDENT" || is_type_keyword(current().kind))
          qualifier.push_back(advance().text);
      }
      // last segment is the name; Python stores qualifier separately
      if (!qualifier.empty()) {
        name.text = qualifier.back();
        qualifier.pop_back();
      }
    }
    if (at("[")) {
      advance();
      if (!at("]")) {
        args.push_back(parse_type());
        while (at(",")) { advance(); args.push_back(parse_type()); }
      }
      expect("]");
    }
    Span sp = merge(start.span, prev_span());
    std::vector<NodeValue> qs;
    for (const auto& seg : qualifier) qs.push_back(s(seg));
    std::vector<Field> fields = {{"name", s(name.text)}, {"args", nlist(args)},
                                 {"qualifier", NodeValue::values(qs)}};
    NodePtr tn = node("TypeName", sp, std::move(fields));
    if (at("?")) { advance(); return node("TypeOptional", merge(sp, prev_span()), {{"inner", n(tn)}}); }
    return tn;
  }

  // -- expressions -------------------------------------------------------
  NodePtr parse_expr() { return parse_binary(0); }

  // Parse a standalone expression token stream (used by interpolated strings).
  // Diagnostics and unsupported flags of the sub-parser are merged back.
  NodePtr parse_expr_fragment(const std::vector<Token>& toks) {
    Parser sub(toks, file_, module_path_);
    NodePtr e = sub.parse_expr();
    for (const auto& d : sub.bag_.items) bag_.items.push_back(d);
    if (unsupported_.empty() && !sub.unsupported_.empty())
      unsupported_ = sub.unsupported_;
    return e;
  }

  NodePtr parse_binary(int level) {
    if (level >= static_cast<int>(kBinaryLevels.size())) return parse_unary();
    Span start = current().span;
    NodePtr left = parse_binary(level + 1);
    while (true) {
      const std::string& op = kind();
      bool matched = false;
      for (const auto& candidate : kBinaryLevels[level])
        if (op == candidate) { matched = true; break; }
      if (level == 7 /* __is__ */) {
        if (at("is") || (at("not") && peek().kind == "is")) {
          Token op_tok = current();
          bool negated = false;
          if (at("not")) { negated = true; advance(); }
          if (!at("is")) { unsupported("type test"); return left; }
          advance();
          if (at("not")) { negated = true; advance(); }
          NodePtr target = parse_type();
          left = node("TypeTest", merge(start, prev_span()),
                      {{"value", n(left)}, {"target", n(target)},
                       {"negated", b(negated)}});
          continue;
        }
        matched = false;
      }
      if (!matched) break;
      advance();
      NodePtr right = parse_binary(level + 1);
      left = node("Binary", merge(left->span, right->span),
                  {{"op", s(op)}, {"left", n(left)}, {"right", n(right)}});
    }
    // assignment binds looser than all binary levels
    if (level == 0 && !suppress_assign_ && kAssignOps.count(kind())) {
      std::string op = advance().kind;
      NodePtr value = parse_binary(0);
      return node("Assign", merge(left->span, value->span),
                  {{"target", n(left)}, {"op", s(op)}, {"value", n(value)}});
    }
    return left;
  }

  NodePtr parse_unary() {
    Token start = current();
    if (at("**")) {
      Token op = advance();
      NodePtr operand = parse_unary();
      Span sp = merge(op.span, operand->span);
      NodePtr inner = node("Unary", sp, {{"op", s("*")}, {"operand", n(operand)}});
      return node("Unary", sp, {{"op", s("*")}, {"operand", n(inner)}});
    }
    if (at_any({"-", "+", "!", "~", "&", "*", "not", "++", "--"})) {
      Token op = advance();
      if (op.kind == "&" && at("mut")) {
        advance();
        op.kind = "&mut";
      }
      if (op.kind == "++" || op.kind == "--") {
        NodePtr operand = parse_unary();
        NodePtr one = node("IntLit", op.span, {{"value", NodeValue::raw_number("1")}});
        NodePtr rhs = node("Binary", merge(operand->span, one->span),
                           {{"op", s(op.kind == "++" ? "+" : "-")},
                            {"left", n(operand)}, {"right", n(one)}});
        // ++e desugars to e = e + 1 (an Assign node in the Python parser)
        return node("Assign", merge(op.span, rhs->span),
                    {{"target", n(operand)}, {"op", s("=")}, {"value", n(rhs)}});
      }
      NodePtr operand = parse_unary();
      return node("Unary", merge(op.span, operand->span),
                  {{"op", s(op.kind)}, {"operand", n(operand)}});
    }
    if (at("await") || at("async") || at("move")) {
      Token kw = advance();
      NodePtr operand = parse_unary();
      std::string k = kw.kind == "await" ? "AwaitExpr"
                    : kw.kind == "async" ? "AsyncExpr" : "MoveExpr";
      return node(k, merge(start.span, prev_span()), {{"operand", n(operand)}});
    }
    return parse_power();
  }

  NodePtr parse_power() {
    NodePtr left = parse_postfix();
    if (at("**")) {
      advance();
      skip_newlines();
      NodePtr right = parse_unary();
      Span sp = merge(left->span, right->span);
      return node("Binary", sp, {{"op", s("**")}, {"left", n(left)}, {"right", n(right)}});
    }
    return left;
  }

  // 1:1 with larkin/parser.py::_try_generic_type_args (speculative).
  bool try_generic_type_args(std::vector<NodePtr>& types, size_t& close_index) {
    size_t save = index_;
    size_t bag_size = bag_.items.size();
    size_t i = index_;
    int depth = 0;
    while (i < t_.size()) {
      if (t_[i].kind == "[") ++depth;
      else if (t_[i].kind == "]") { --depth; if (depth == 0) break; }
      ++i;
    }
    bool ok = true;
    if (depth != 0 || i + 1 >= t_.size()) ok = false;
    std::string after;
    if (ok) {
      after = t_[i + 1].kind;
      if (after != "(" && after != "{" && after != "::") ok = false;
    }
    if (ok) {
      advance();  // [
      if (at("]")) ok = false;
      while (ok && !at("]") && !at("EOF")) {
        size_t before = index_;
        types.push_back(parse_type());
        if (index_ == before) { ok = false; break; }
        if (bag_.items.size() != bag_size) { ok = false; break; }
        if (at(",")) { advance(); continue; }
        break;
      }
      if (!at("]")) ok = false;
      if (ok) close_index = index_;
    }
    bag_.items.resize(bag_size);
    if (!ok) { index_ = save; types.clear(); return false; }
    return true;
  }

  NodePtr parse_postfix() {
    Span start = current().span;
    NodePtr expr = parse_primary();
    while (true) {
      if (at("(")) {
        advance();
        std::vector<NodePtr> args;
        if (!at(")")) {
          args.push_back(parse_expr());
          while (at(",")) { advance(); if (!at(")")) args.push_back(parse_expr()); }
        }
        expect(")");
        expr = node("Call", merge(start, prev_span()),
                    {{"callee", n(expr)}, {"args", nlist(args)}});
        if (!pending_type_args_.empty()) {
          add_extra(expr, "type_args", NodeValue::nodes(pending_type_args_));
          pending_type_args_.clear();
        }
        continue;
      }
      if (at(".") || at("::")) {
        Token dot = advance();
        if (dot.kind == "::" && current().kind == "<") {
          advance();  // <
          skip_newlines();
          std::vector<NodePtr> targs;
          while (!at(">") && !at("EOF")) {
            size_t before = index_;
            targs.push_back(parse_type());
            if (index_ == before) break;
            if (at(",")) { advance(); skip_newlines(); continue; }
            break;
          }
          skip_newlines();
          expect(">");
          if (!targs.empty()) {
            pending_type_args_ = targs;
            add_extra(expr, "type_args", NodeValue::nodes(targs));
          }
          continue;
        }
        if (current().kind == "IDENT" || is_ascii_digit_str(current().text)) {
          std::string name = advance().text;
          if (dot.kind == "::") {
            std::vector<NodeValue> segs;
            if (expr->kind == "Var") {
              for (const auto& f : expr->fields)
                if (f.first == "name") segs.push_back(f.second);
            } else if (expr->kind == "Path") {
              for (const auto& f : expr->fields)
                if (f.first == "segments") segs = f.second.list;
            }
            segs.push_back(s(name));
            expr = node("Path", merge(start, prev_span()),
                        {{"segments", NodeValue::values(segs)}});
          } else if (!name.empty() && name[0] >= '0' && name[0] <= '9') {
            expr = node("FieldAccess", merge(start, prev_span()),
                        {{"obj", n(expr)}, {"name", s(name)}});
          } else {
            expr = node("FieldAccess", merge(start, prev_span()),
                        {{"obj", n(expr)}, {"name", s(name)}});
          }
          continue;
        }
        break;
      }
      if (at("[")) {
        std::vector<NodePtr> targs;
        size_t ci = 0;
        if (try_generic_type_args(targs, ci)) {
          std::string after = t_[ci + 1].kind;
          if (after == "(" || after == "::") {
            index_ = ci + 1;
            pending_type_args_ = targs;
            if (expr->kind == "FieldAccess")
              add_extra(expr, "type_args", NodeValue::nodes(targs));
            if (after == "::") continue;
            // "(" is handled by the call branch at the top of the loop.
            continue;
          }
          if (after == "{") {
            index_ = ci + 1;
            NodePtr ty = node("TypeName", expr->span,
                {{"name", s(var_name(expr))},
                 {"args", NodeValue::nodes(targs)},
                 {"qualifier", NodeValue::values({})}});
            expr = parse_struct_literal(ty);
            continue;
          }
        }
        advance();
        if (at("..")) {
          advance();
          NodePtr end = at("]") ? nullptr : parse_expr();
          expect("]");
          expr = node("Slice", merge(start, prev_span()),
                      {{"obj", n(expr)}, {"end", end ? n(end) : NodeValue::none()}});
          continue;
        }
        bool saved_no_range = no_range_;
        no_range_ = true;
        NodePtr first = parse_expr();
        no_range_ = saved_no_range;
        if (at("..")) {
          advance();
          NodePtr end = at("]") ? nullptr : parse_expr();
          expect("]");
          expr = node("Slice", merge(start, prev_span()),
                      {{"obj", n(expr)}, {"start", n(first)},
                       {"end", end ? n(end) : NodeValue::none()}});
        } else {
          expect("]");
          expr = node("Index", merge(start, prev_span()),
                      {{"obj", n(expr)}, {"index", n(first)}});
        }
        continue;
      }
      if (at("!")) {
        advance();
        expr = node("Unwrap", merge(start, prev_span()), {{"operand", n(expr)}});
        continue;
      }
      if (at("as") && !no_as_cast_) {
        advance();
        bool safe = false;
        if (at("?")) { safe = true; advance(); }
        NodePtr target = parse_type();
        std::vector<Field> fields = {{"value", n(expr)}, {"target", n(target)},
                                     {"safe", b(safe)}};
        expr = node("Cast", merge(start, prev_span()), std::move(fields));
        continue;
      }
      if (at("..") && !no_range_) {
        advance();
        NodePtr end = parse_expr();
        expr = node("RangeExpr", merge(start, prev_span()),
                    {{"start", n(expr)}, {"end", n(end)}});
        continue;
      }
      break;
    }
    return expr;
  }

  static bool is_ascii_digit_str(const std::string& s) {
    return !s.empty() && s[0] >= '0' && s[0] <= '9';
  }

  std::string var_name(const NodePtr& n) {
    for (const auto& f : n->fields)
      if (f.first == "name" && f.second.kind == NodeValue::Kind::Str) return f.second.s;
    return "";
  }

  static int64_t int_of(const Json& j) {
    if (j.kind == Json::Kind::Int) return j.i;
    if (j.kind == Json::Kind::RawNumber)
      return std::strtoll(j.s.c_str(), nullptr, 10);
    return 0;
  }

  // ---- 0.2.5 expression constructs (phase 12) ------------------------
  NodePtr parse_pattern() {
    Token tok = current();
    Span sp = tok.span;
    if (tok.kind == "IDENT" && tok.text == "_") {
      advance(); return node("WildcardPat", sp, {});
    }
    if (tok.kind == "nil") { advance(); return node("NilPat", sp, {}); }
    if (tok.kind == "true" || tok.kind == "false") {
      advance();
      return node("LitPat", sp,
                  {{"lit", n(node("BoolLit", sp, {{"value", b(tok.kind == "true")}}))}});
    }
    if (tok.kind == "INT") {
      advance();
      int64_t v = int_of(tok.value);
      if (at("..")) {
        advance();
        if (at("INT")) {
          Token hi = advance();
          int64_t hv = int_of(hi.value);
          return node("RangePat", merge(sp, hi.span),
                      {{"lo", NodeValue::integer(v)}, {"hi", NodeValue::integer(hv)}});
        }
        error("E1005", current().span);
        return node("LitPat", sp, {{"lit", n(node("IntLit", sp, {{"value", NodeValue::integer(v)}}))}});
      }
      return node("LitPat", sp, {{"lit", n(node("IntLit", sp, {{"value", NodeValue::integer(v)}}))}});
    }
    if (tok.kind == "FLOAT") {
      advance();
      return node("LitPat", sp, {{"lit", n(node("FloatLit", sp,
          {{"value", NodeValue::floating(tok.value.f)}}))}});
    }
    if (tok.kind == "STR") {
      advance();
      return node("LitPat", sp, {{"lit", n(node("StrLit", sp, {{"value", s(tok.value.s)}}))}});
    }
    if (tok.kind == "CHAR") {
      advance();
      return node("LitPat", sp, {{"lit", n(node("CharLit", sp,
          {{"value", json_to_value(tok.value)}}))}});
    }
    if (tok.kind == "-") {
      advance(); Token num = current();
      if (num.kind == "INT") {
        advance();
        int64_t v = -int_of(num.value);
        Span litsp = merge(sp, num.span);
        if (at("..")) {
          advance();
          int sign = 1;
          if (at("-")) { sign = -1; advance(); }
          Token hi = current();
          if (hi.kind == "INT") {
            advance();
            int64_t hv = int_of(hi.value);
            return node("RangePat", merge(litsp, hi.span),
                        {{"lo", NodeValue::integer(v)},
                         {"hi", NodeValue::integer(sign * hv)}});
          }
          error("E1005", current().span);
        }
        return node("LitPat", litsp, {{"lit", n(node("IntLit", litsp,
                     {{"value", NodeValue::integer(v)}}))}});
      }
      error("E1005", current().span);
      return node("LitPat", sp, {{"lit", n(node("IntLit", sp,
                   {{"value", NodeValue::integer(0)}}))}});
    }
    if (tok.kind == "(") {
      Token open = advance();
      std::vector<NodePtr> items;
      while (!at(")") && !at("EOF")) {
        size_t before = index_;
        items.push_back(parse_pattern());
        if (index_ == before) break;
        if (at(",")) { advance(); continue; }
        break;
      }
      Token close = current(); expect(")");
      return node("TuplePat", merge(open.span, close.span), {{"items", nlist(items)}});
    }
    if (tok.kind == "IDENT") {
      Token first = advance();
      std::vector<std::string> segs{first.text};
      while (at("::")) {
        advance();
        if (at("IDENT")) segs.push_back(advance().text);
        else { error("E1006", current().span); break; }
      }
      std::string name = segs.back();
      std::string qualifier;
      for (size_t i = 0; i + 1 < segs.size(); ++i) {
        if (i) qualifier += "::";
        qualifier += segs[i];
      }
      std::vector<NodePtr> payload;
      if (at("(")) {
        advance();
        while (!at(")") && !at("EOF")) {
          size_t before = index_;
          payload.push_back(parse_pattern());
          if (index_ == before) break;
          if (at(",")) { advance(); continue; }
          break;
        }
        expect(")");
      }
      Span span = merge(first.span, prev_span());
      if (!payload.empty() || !qualifier.empty() ||
          (!name.empty() && name[0] >= 'A' && name[0] <= 'Z'))
        return node("EnumPat", span,
                    {{"name", s(name)},
                     {"qualifier", qualifier.empty() ? NodeValue::none() : s(qualifier)},
                     {"payload", nlist(payload)}});
      return node("BindingPat", span, {{"name", s(name)}});
    }
    error("E1005", sp);
    if (tok.kind != "EOF" && tok.kind != "NEWLINE" && tok.kind != "}" &&
        tok.kind != ")" && tok.kind != "]" && tok.kind != ",") advance();
    return node("WildcardPat", sp, {});
  }

  // 1:1 with larkin/parser.py::_parse_binding_target: unlike match
  // patterns, `_` binds a name and identifiers are always BindingPat.
  NodePtr parse_binding_target() {
    Token tok = current();
    if (tok.kind == "IDENT" && tok.text != "_" &&
        !at_looks_like_struct_pattern())
      return node("BindingPat", tok.span, {{"name", s(advance().text)}});
    if (tok.kind == "(") {
      Token open = advance();
      std::vector<NodePtr> items;
      skip_newlines();
      while (!at(")") && !at("EOF")) {
        size_t before = index_;
        items.push_back(parse_binding_target());
        skip_newlines();
        if (index_ == before) break;
        if (at(",")) { advance(); skip_newlines(); continue; }
        break;
      }
      Token close = current(); expect(")");
      return node("TuplePat", merge(open.span, close.span),
                  {{"items", nlist(items)}});
    }
    NodePtr p = parse_pattern();
    if (p && p->kind == "WildcardPat" && tok.kind == "IDENT")
      return node("BindingPat", p->span, {{"name", s(tok.text)}});
    return p;
  }

  bool at_looks_like_struct_pattern() const {
    if (current().kind != "IDENT") return false;
    size_t i = index_ + 1;
    while (i + 1 < t_.size() && t_[i].kind == "::" &&
           t_[i + 1].kind == "IDENT") i += 2;
    return i < t_.size() && t_[i].kind == "{";
  }

  NodePtr parse_match_arm() {
    Span start = current().span;
    NodePtr pattern = parse_pattern();
    NodePtr guard;
    if (at("if")) { advance(); guard = parse_expr(); }
    if (at("=>")) advance();
    else error("E1001", current().span);
    skip_newlines();
    NodePtr body = parse_expr();
    return node("MatchArm", merge(start, prev_span()),
                {{"pattern", n(pattern)},
                 {"guard", guard ? n(guard) : NodeValue::none()},
                 {"body", n(body)}});
  }

  NodePtr parse_match() {
    Token start = advance();
    NodePtr subject = parse_cond_expr();
    if (!at("{")) {
      error("E1001", current().span);
      return node("MatchExpr", merge(start.span, prev_span()),
                  {{"subject", n(subject)}, {"arms", empty()}});
    }
    Token open = current();
    advance();
    std::vector<NodePtr> arms;
    skip_newlines();
    while (!at("}") && !at("EOF")) {
      size_t before = index_;
      arms.push_back(parse_match_arm());
      skip_newlines();
      if (at(",")) { advance(); skip_newlines(); }
      if (index_ == before) advance();
    }
    Token close = current();
    if (at("}")) advance(); else error("E1007", open.span);
    return node("MatchExpr", merge(start.span, close.span),
                {{"subject", n(subject)}, {"arms", nlist(arms)}});
  }

  NodePtr parse_switch() {
    Token start = advance();
    NodePtr subject = parse_cond_expr();
    if (!at("{")) {
      error("E1001", current().span);
      return node("MatchExpr", merge(start.span, prev_span()),
                  {{"subject", n(subject)}, {"arms", empty()}});
    }
    advance(); skip_newlines();
    std::vector<NodePtr> arms;
    while (!at("}") && !at("EOF")) {
      size_t before = index_;
      if (at("case")) {
        advance(); skip_newlines();
        std::vector<NodePtr> patterns;
        patterns.push_back(parse_pattern());
        while (at(",")) { advance(); skip_newlines(); patterns.push_back(parse_pattern()); }
        if (at(":") || at("=>")) advance();
        else if (!at("{")) error("E1001", current().span);
        skip_newlines();
        NodePtr body = parse_expr();
        for (const auto& p : patterns)
          arms.push_back(node("MatchArm", merge(p->span, body->span),
                             {{"pattern", n(p)}, {"guard", NodeValue::none()},
                              {"body", n(body)}}));
      } else if (at("default")) {
        Token tok = advance();
        if (at(":") || at("=>")) advance();
        skip_newlines();
        NodePtr body = parse_expr();
        NodePtr pat = node("WildcardPat", tok.span, {});
        arms.push_back(node("MatchArm", merge(tok.span, body->span),
                           {{"pattern", n(pat)}, {"guard", NodeValue::none()},
                            {"body", n(body)}}));
      } else {
        error("E1002", current().span);
        while (!at_any({"NEWLINE", ";", "}", "case", "default", "EOF"})) advance();
      }
      if (at(";") || at("NEWLINE")) skip_newlines();
      if (index_ == before) advance();
    }
    Token close = current();
    if (at("}")) advance(); else error("E1007", start.span);
    return node("MatchExpr", merge(start.span, close.span),
                {{"subject", n(subject)}, {"arms", nlist(arms)}});
  }

  NodePtr parse_error_pattern() {
    Span start = current().span;
    if (at("{")) return node("ErrorPattern", start, {});
    std::string kind;
    NodePtr code;
    if (at("IDENT") && (current().text == "E" || current().text == "W" ||
                        current().text == "R")) kind = advance().text;
    else if (at("IDENT") && current().text == "CustomError") {
      advance(); expect("("); skip_newlines();
      if (at("IDENT") && (current().text == "E" || current().text == "W" ||
                          current().text == "R")) kind = advance().text;
      else {
        error("E2002", current().span);
        if (!at_any({"EOF", ",", ")"})) advance();
      }
      skip_newlines();
      if (at(",")) {
        advance(); skip_newlines();
        if (at("IDENT") && current().text == "_") advance();
        else if (!at(")")) code = parse_expr();
      }
      expect(")");
    } else error("E2002", current().span);
    std::string name;
    if (at("as")) { advance(); if (at("IDENT")) name = advance().text;
                    else error("E1006", current().span); }
    return node("ErrorPattern", merge(start, prev_span()),
                {{"kind", kind.empty() ? NodeValue::none() : s(kind)},
                 {"code", code ? n(code) : NodeValue::none()},
                 {"name", name.empty() ? NodeValue::none() : s(name)}});
  }

  NodePtr parse_try() {
    Token start = advance();
    NodePtr body = parse_block();
    std::vector<NodePtr> handlers;
    while (true) {
      size_t checkpoint = index_;
      skip_newlines();
      if (!at("except")) { index_ = checkpoint; break; }
      Token ex = advance(); skip_newlines();
      NodePtr pattern = parse_error_pattern();
      skip_newlines();
      NodePtr hbody = parse_block();
      handlers.push_back(node("ExceptHandler", merge(ex.span, prev_span()),
                             {{"pattern", n(pattern)}, {"body", n(hbody)}}));
    }
    NodePtr finally_body;
    size_t checkpoint = index_;
    skip_newlines();
    if (at("finally")) { advance(); skip_newlines(); finally_body = parse_block(); }
    else index_ = checkpoint;
    return node("TryExpr", merge(start.span, prev_span()),
                {{"body", n(body)}, {"handlers", nlist(handlers)},
                 {"finally_body", finally_body ? n(finally_body) : NodeValue::none()}});
  }

  NodePtr parse_lambda() {
    Span start = current().span;
    advance();  // fn
    std::vector<NodePtr> params;
    expect("(");
    if (!at(")")) {
      params.push_back(parse_param());
      while (at(",")) { advance(); if (!at(")")) params.push_back(parse_param()); }
    }
    expect(")");
    skip_newline_before({"->", "{"});
    NodePtr ret;
    if (at("->")) { advance(); skip_newlines(); ret = parse_type(); skip_newline_before({"{"}); }
    NodePtr body;
    if (at("{")) body = parse_block();
    else { error("E1011", current().span);
           body = node("Block", current().span, {{"items", empty()}}); }
    return node("LambdaExpr", merge(start, prev_span()),
                {{"params", nlist(params)},
                 {"ret", ret ? n(ret) : NodeValue::none()}, {"body", n(body)}});
  }

  NodePtr parse_believe() {
    Token start = advance();
    if (!at("{")) {
      error("E1001", current().span);
      return node("BelieveExpr", start.span, {{"beliefs", empty()}});
    }
    advance();
    std::vector<NodePtr> beliefs;
    while (true) {
      skip_newlines();
      if (at("EOF")) { error("E1007", start.span); break; }
      if (at("}")) { advance(); break; }
      if (at("COMMENT") || at("DOC_COMMENT")) { advance(); continue; }
      Span bstart = current().span;
      bool saved = suppress_assign_;
      suppress_assign_ = true;
      NodePtr lhs = parse_expr();
      suppress_assign_ = saved;
      if (!at("=")) {
        error("E1001", current().span);
        while (!at_any({"NEWLINE", ";", "}", "EOF"})) advance();
        if (at("NEWLINE") || at(";")) advance();
        continue;
      }
      advance(); skip_newlines();
      NodePtr rhs = parse_expr();
      beliefs.push_back(node("Belief", merge(bstart, prev_span()),
                            {{"lhs", n(lhs)}, {"rhs", n(rhs)}}));
      if (at(";")) { advance(); continue; }
      if (at("NEWLINE")) { skip_newlines(); continue; }
      if (at("}")) continue;
      error("E1001", current().span);
      while (!at_any({"NEWLINE", ";", "}", "EOF"})) advance();
      if (at(";") || at("NEWLINE")) advance();
    }
    return node("BelieveExpr", merge(start.span, prev_span()),
                {{"beliefs", nlist(beliefs)}});
  }

  NodePtr parse_together() {
    Token start = advance();
    if (!at("{")) {
      error("E1001", current().span);
      return node("TogetherExpr", start.span, {{"shares", empty()}});
    }
    advance();
    std::vector<NodePtr> shares;
    while (true) {
      skip_newlines();
      if (at("COMMENT") || at("DOC_COMMENT") || at(";")) { advance(); continue; }
      if (at("}")) { advance(); break; }
      if (at("EOF")) { error("E1007", start.span); break; }
      if (!at("share")) {
        error("E1001", current().span);
        while (!at_any({"NEWLINE", ";", "}", "share", "EOF"})) advance();
        continue;
      }
      Token sh = advance(); skip_newlines();
      NodePtr value;
      if (can_start_expr(current().kind)) value = parse_expr();
      else { error("E1003", current().span);
             value = node("NilLit", current().span, {}); }
      shares.push_back(node("ShareExpr", merge(sh.span, value->span),
                           {{"value", n(value)}}));
      if (at(";")) { advance(); continue; }
      if (at("NEWLINE")) { skip_newlines(); continue; }
      if (at("}") || at("EOF")) continue;
      error("E1001", current().span);
      while (!at_any({"NEWLINE", ";", "}", "EOF"})) advance();
    }
    return node("TogetherExpr", merge(start.span, prev_span()),
                {{"shares", nlist(shares)}});
  }

  bool can_start_expr(const std::string& k) const {
    return k == "IDENT" || k == "INT" || k == "LONG" || k == "FLOAT" ||
           k == "STR" || k == "CHAR" || k == "true" || k == "false" ||
           k == "nil" || k == "(" || k == "[" || k == "{" || k == "-" ||
           k == "!" || k == "not" || k == "~" || k == "++" || k == "--" ||
           k == "&" || k == "move" || k == "async" || k == "await" ||
           k == "share" || k == "fn" || k == "if" || k == "match" ||
           k == "switch" || k == "loop" || k == "try" || k == "with" ||
           k == "believe" || k == "together" || k == "super" || k == "$";
  }

  NodePtr parse_with() {
    Token start = advance();
    std::vector<NodePtr> managers;
    bool saved_no_as_cast = no_as_cast_;
    no_as_cast_ = true;
    while (true) {
      skip_newlines();
      Span mstart = current().span;
      NodePtr manager = parse_expr();
      std::string name;
      if (at("as")) { advance(); if (at("IDENT")) name = advance().text;
                      else error("E1006", current().span); }
      managers.push_back(node("WithBinding", merge(mstart, prev_span()),
                             {{"manager", n(manager)},
                              {"name", name.empty() ? NodeValue::none() : s(name)}}));
      if (at(",")) { advance(); continue; }
      break;
    }
    no_as_cast_ = saved_no_as_cast;
    skip_newlines();
    NodePtr body = parse_block();
    NodePtr result = body;
    for (int idx = static_cast<int>(managers.size()) - 1; idx >= 0; --idx) {
      NodePtr binding = managers[idx];
      Span sp = binding->span;
      NodePtr mgr, nm;
      std::string bname;
      for (const auto& f : binding->fields) {
        if (f.first == "manager") mgr = f.second.node;
        else if (f.first == "name" && f.second.kind == NodeValue::Kind::Str) bname = f.second.s;
      }
      std::string temp = "_with_mgr_" + std::to_string(start.span.start_offset) +
                         "_" + std::to_string(idx);
      NodePtr tv = node("Var", sp, {{"name", s(temp)}});
      NodePtr enter_call = node("Call", sp,
          {{"callee", n(node("FieldAccess", sp, {{"obj", n(tv)}, {"name", s("enter")}}))},
           {"args", empty()}});
      NodePtr manager_let = node("LetStmt", sp,
          {{"name", s(temp)}, {"type", NodeValue::none()},
           {"init", n(mgr)}, {"mutable", b(false)}});
      NodePtr enter_let = node("LetStmt", sp,
          {{"name", s(bname.empty() ? "_with_value_" + std::to_string(idx) : bname)},
           {"type", NodeValue::none()}, {"init", n(enter_call)}, {"mutable", b(false)}});
      NodePtr tv2 = node("Var", sp, {{"name", s(temp)}});
      NodePtr exit_call = node("Call", sp,
          {{"callee", n(node("FieldAccess", sp, {{"obj", n(tv2)}, {"name", s("exit")}}))},
           {"args", empty()}});
      NodePtr finally_block = node("Block", sp, {{"items", nlist({exit_call})}});
      NodePtr try_node = node("TryExpr", sp,
          {{"body", n(result)}, {"handlers", empty()},
           {"finally_body", n(finally_block)}});
      result = node("Block", sp,
          {{"items", nlist({manager_let, enter_let, try_node})}});
    }
    return result;
  }

  NodePtr parse_struct_literal(const NodePtr& ty) {
    Span sp = ty->span;
    advance();  // {
    std::vector<NodePtr> fields;
    skip_newlines();
    while (!at("}") && !at("EOF")) {
      Token fname = current();
      if (fname.kind != "IDENT") { unsupported("struct field name"); break; }
      advance(); skip_newlines();
      if (at("=") || at(":")) advance();
      else { unsupported("struct field initializer"); break; }
      skip_newlines();
      NodePtr value = parse_expr();
      fields.push_back(node("FieldInit", merge(fname.span, value->span),
          {{"name", s(fname.text)}, {"value", n(value)}}));
      skip_newlines();
      if (at(",") || at(";")) { advance(); skip_newlines(); }
      else break;
    }
    skip_newlines();
    expect("}");
    return node("StructLit", merge(sp, prev_span()),
                {{"type_expr", n(ty)}, {"fields", nlist(fields)}});
  }

  NodePtr parse_primary() {
    Token tok = current();
    Span sp = tok.span;
    if (tok.kind == "INT") { advance(); return node("IntLit", sp, {{"value", json_to_value(tok.value)}}); }
    if (tok.kind == "LONG") { advance(); return node("LongLit", sp, {{"value", json_to_value(tok.value)}}); }
    if (tok.kind == "FLOAT") { advance(); return node("FloatLit", sp, {{"value", NodeValue::floating(tok.value.f)}}); }
    if (tok.kind == "STR") { advance(); return node("StrLit", sp, {{"value", s(tok.value.s)}}); }
    if (tok.kind == "CHAR") { advance(); return node("CharLit", sp, {{"value", json_to_value(tok.value)}}); }
    if (tok.kind == "true" || tok.kind == "false") {
      advance();
      return node("BoolLit", sp, {{"value", b(tok.kind == "true")}});
    }
    if (tok.kind == "nil") { advance(); return node("NilLit", sp, {}); }
    if (tok.kind == "share") {
      advance();
      NodePtr value = parse_expr();
      return node("ShareExpr", merge(sp, value->span), {{"value", n(value)}});
    }
    if (tok.kind == "super") { advance(); return node("SuperExpr", sp, {}); }
    if (tok.kind == "IDENT") {
      advance();
      NodePtr var = node("Var", sp, {{"name", s(tok.text)}});
      if (allow_struct_literal_ && at("{")) {
        NodePtr ty = node("TypeName", sp,
            {{"name", s(tok.text)}, {"args", NodeValue::values({})},
             {"qualifier", NodeValue::values({})}});
        return parse_struct_literal(ty);
      }
      return var;
    }
    if (tok.kind == "$") {
      // $"text {expr} text" desugars to "text " + str(expr) + " text",
      // 1:1 with larkin/parser.py::_parse_interpolated_str.
      advance();
      if (!at("STR")) { error("E1001", current().span); return node("NilLit", sp, {}); }
      Token str = advance();
      Span span = merge(sp, str.span);
      const std::string text = str.value.s;
      struct Chunk { bool expr; std::string text; };
      std::vector<Chunk> chunks;
      size_t pos = 0;
      while (pos < text.size()) {
        size_t opening = text.find('{', pos);
        if (opening == std::string::npos) {
          chunks.push_back({false, text.substr(pos)}); break;
        }
        if (opening > pos) chunks.push_back({false, text.substr(pos, opening - pos)});
        int depth = 1;
        size_t end = opening + 1;
        while (end < text.size() && depth) {
          if (text[end] == '{') ++depth;
          else if (text[end] == '}') --depth;
          ++end;
        }
        if (depth) { error("E1007", span); break; }
        chunks.push_back({true, text.substr(opening + 1, end - opening - 2)});
        pos = end;
      }
      NodePtr result;
      for (const Chunk& c : chunks) {
        NodePtr part;
        if (!c.expr) {
          if (c.text.empty()) continue;
          part = node("StrLit", span, {{"value", s(c.text)}});
        } else {
          DiagnosticBag subbag;
          std::vector<Token> toks = tokenize(c.text, file_, subbag);
          for (const auto& d : subbag.items) bag_.items.push_back(d);
          NodePtr inner = parse_expr_fragment(toks);
          if (!inner) inner = node("NilLit", span, {});
          part = node("Call", span,
                      {{"callee", n(node("Var", span, {{"name", s("str")}}))},
                       {"args", nlist({inner})},
                       {"type_args", NodeValue::none()}});
        }
        if (!result) result = part;
        else result = node("Binary", span,
                           {{"op", s("+")}, {"left", n(result)},
                            {"right", n(part)}});
      }
      return result ? result : node("StrLit", span, {{"value", s("")}});
    }
    if (tok.kind == "(") {
      advance();
      std::vector<NodePtr> items;
      items.push_back(parse_expr());
      bool tuple = false;
      while (at(",")) { advance(); tuple = true; if (!at(")")) items.push_back(parse_expr()); }
      expect(")");
      if (tuple) return node("TupleLit", merge(sp, prev_span()), {{"items", nlist(items)}});
      return items[0];
    }
    if (tok.kind == "[") {
      // `[Type]()` typed empty array literal. Speculative, 1:1 with
      // larkin/parser.py::_try_parse_array_new: on failure index is restored
      // (here we simply do not consume) and no diagnostics are emitted.
      if ((peek(1).kind == "IDENT" || is_type_keyword(peek(1).kind)) &&
          peek(2).kind == "]" && peek(3).kind == "(" && peek(4).kind == ")") {
        advance(); advance(); advance(); advance(); advance();
        return node("ArrayLit", merge(sp, prev_span()), {{"items", empty()}});
      }
      advance();
      std::vector<NodePtr> items;
      if (!at("]")) {
        items.push_back(parse_expr());
        while (at(",")) { advance(); if (!at("]")) items.push_back(parse_expr()); }
      }
      expect("]");
      return node("ArrayLit", merge(sp, prev_span()), {{"items", nlist(items)}});
    }
    if (tok.kind == "{") return parse_block();
    if (tok.kind == "if") return parse_if();
    if (tok.kind == "while") return parse_while();
    if (tok.kind == "for") return parse_for();
    if (tok.kind == "raise") {
      Token st = advance(); skip_newlines();
      NodePtr err = parse_expr();
      return node("RaiseExpr", merge(st.span, prev_span()), {{"error", n(err)}});
    }
    if (tok.kind == "return") {
      advance();
      NodePtr value = nullptr;
      if (!at("NEWLINE") && !at("}") && !at("EOF") && !at(";"))
        value = parse_expr();
      return node("ReturnExpr", merge(sp, prev_span()),
                  {{"value", value ? n(value) : NodeValue::none()}});
    }
    if (tok.kind == "break") { advance(); return node("BreakExpr", sp, {}); }
    if (tok.kind == "continue") { advance(); return node("ContinueExpr", sp, {}); }
    if (tok.kind == "match") return parse_match();
    if (tok.kind == "switch") return parse_switch();
    if (tok.kind == "loop") {
      Token st = advance();
      NodePtr body = parse_block();
      return node("LoopExpr", merge(st.span, prev_span()), {{"body", n(body)}});
    }
    if (tok.kind == "do") {
      Token st = advance(); skip_newlines();
      NodePtr body = parse_block();
      skip_newline_before({"while", "until"});
      bool until = false;
      NodePtr cond;
      if (at("while") || at("until")) {
        until = at("until"); advance(); cond = parse_cond_expr();
      } else {
        error("E1001", current().span);
        cond = node("NilLit", current().span, {});
      }
      return node("DoWhileExpr", merge(st.span, prev_span()),
                  {{"body", n(body)}, {"cond", n(cond)}, {"until", b(until)}});
    }
    if (tok.kind == "try") return parse_try();
    if (tok.kind == "with") return parse_with();
    if (tok.kind == "believe") return parse_believe();
    if (tok.kind == "fn") return parse_lambda();
    if (tok.kind == "guard") {
      Token st = advance();
      NodePtr cond = parse_cond_expr();
      skip_newline_before({"else"});
      NodePtr else_block;
      if (at("else")) { advance(); skip_newlines(); else_block = parse_block(); }
      else { error("E1001", current().span);
             else_block = node("Block", current().span, {{"items", empty()}}); }
      return node("GuardStmt", merge(st.span, prev_span()),
                  {{"cond", n(cond)}, {"else_", n(else_block)}});
    }
    if (tok.kind == "defer") {
      Token st = advance(); skip_newlines();
      NodePtr body;
      if (at("{")) body = parse_block();
      else {
        NodePtr e = parse_expr();
        body = node("Block", e->span, {{"items", nlist({e})}});
      }
      return node("DeferStmt", merge(st.span, prev_span()), {{"body", n(body)}});
    }
    if (tok.kind == "together") return parse_together();
    if (tok.kind == "contract_assert") {
      Token kw = advance();
      skip_newlines();
      NodePtr cond = parse_expr();
      Span csp = merge_spans(&kw.span, &cond->span);
      return node("ContractAssert", csp,
                  {{"cond", n(cond)}, {"label", s("contract_assert")}});
    }
    error("E1002", sp);
    advance();
    return node("NilLit", sp, {});
  }

  static NodeValue json_to_value(const Json& j) {
    if (j.kind == Json::Kind::RawNumber) return NodeValue::raw_number(j.s);
    if (j.kind == Json::Kind::Int) return NodeValue::integer(j.i);
    if (j.kind == Json::Kind::Str) return NodeValue::str(j.s);
    return NodeValue::integer(0);
  }

  // -- blocks and statements ---------------------------------------------
  NodePtr parse_block() {
    Token open = current();
    expect("{");
    ++bracket_depth_;
    std::vector<NodePtr> items;
    skip_newlines();
    while (!at("}") && !at("EOF")) {
      if (at("NEWLINE") || at(";")) { advance(); continue; }
      size_t before = index_;
      NodePtr item = parse_statement();
      if (item) items.push_back(item);
      if (at(";")) advance();
      skip_newlines();
      if (index_ == before) advance();
    }
    expect("}");
    --bracket_depth_;
    return node("Block", merge(open.span, prev_span()), {{"items", nlist(items)}});
  }

  NodePtr parse_statement() {
    // Type arguments are scoped to the expression that produced them; a
    // left-over pending list must not leak into the next statement's call.
    pending_type_args_.clear();
    Token start = current();
    if (start.kind == "let" || start.kind == "mut") {
      advance();
      bool mutable_ = start.kind == "mut";
      if (at("mut")) { mutable_ = true; advance(); }
      if (at("(")) {
        NodePtr pattern = parse_binding_target();
        NodePtr type;
        if (at(":")) { advance(); type = parse_type(); }
        NodePtr init;
        if (at("=")) { advance(); init = parse_expr(); }
        return node("DestructureStmt", merge(start.span, prev_span()),
                    {{"pattern", n(pattern)},
                     {"type", type ? n(type) : NodeValue::none()},
                     {"init", init ? n(init) : NodeValue::none()},
                     {"mutable", b(mutable_)}});
      }
      if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
      std::string name = advance().text;
      NodePtr type = nullptr;
      if (at(":")) { advance(); type = parse_type(); }
      NodePtr init = nullptr;
      if (at("=")) { advance(); init = parse_expr(); }
      return node("LetStmt", merge(start.span, prev_span()),
                  {{"name", s(name)},
                   {"type", type ? n(type) : NodeValue::none()},
                   {"init", init ? n(init) : NodeValue::none()},
                   {"mutable", b(mutable_)}});
    }
    if (start.kind == "[" && looks_like_conditional_expansion()) {
      advance();
      NodePtr cond = parse_expr();
      expect("]");
      NodePtr body;
      if (at("{")) body = parse_block();
      else {
        Token nxt = current();
        NodePtr stmt = parse_statement();
        body = node("Block", merge(nxt.span, prev_span()),
                    {{"items", nlist({stmt})}});
      }
      return node("IfExpr", merge(start.span, prev_span()),
                  {{"cond", n(cond)}, {"then", n(body)}});
    }
    if (start.kind == "if") return parse_if();
    if (start.kind == "while") return parse_while();
    if (start.kind == "for") return parse_for();
    if (start.kind == "return" || start.kind == "break" || start.kind == "continue")
      return parse_primary();
    return parse_expr();
  }

  bool looks_like_conditional_expansion() {
    // [cond] stmt in statement position: the closing ] is followed by a
    // statement starter rather than an expression continuation.
    size_t i = index_ + 1;
    int depth = 1;
    while (i < t_.size() && depth > 0) {
      if (t_[i].kind == "[") ++depth;
      else if (t_[i].kind == "]") --depth;
      ++i;
    }
    if (depth != 0 || i >= t_.size()) return false;
    const std::string& after = t_[i].kind;
    return after == "IDENT" || after == "{" || after == "let" ||
           after == "mut" || after == "if" || after == "return";
  }

  // Phase 6: an identifier directly before a block in a condition is the
  // condition's last operand (`while k < n {`), not a struct literal.
  NodePtr parse_cond_expr() {
    bool saved = allow_struct_literal_;
    allow_struct_literal_ = false;
    NodePtr e = parse_expr();
    allow_struct_literal_ = saved;
    return e;
  }

  NodePtr parse_if() {
    Token start = current();
    advance();  // if
    NodePtr cond = parse_cond_expr();
    NodePtr then = parse_block();
    NodePtr else_ = nullptr;
    skip_newline_before({"else"});
    if (at("else")) {
      advance();
      if (at("if")) else_ = parse_if();
      else else_ = parse_block();
    }
    std::vector<Field> fields = {{"cond", n(cond)}, {"then", n(then)}};
    if (else_) fields.push_back({"else_", n(else_)});
    return node("IfExpr", merge(start.span, prev_span()), std::move(fields));
  }

  NodePtr parse_while() {
    Token start = current();
    advance();
    NodePtr cond = parse_cond_expr();
    NodePtr body = parse_block();
    return node("WhileExpr", merge(start.span, prev_span()),
                {{"cond", n(cond)}, {"body", n(body)}});
  }

  NodePtr parse_for() {
    Token start = current();
    advance();
    bool mutable_ = false;
    if (at("mut")) { mutable_ = true; advance(); }
    NodePtr pattern;
    std::string name;
    if (at("(")) {
      // `for (index, value) in iterable { ... }` binds a tuple/struct
      // pattern; 1:1 with larkin/parser.py::_parse_binding_target.
      pattern = parse_binding_target();
    } else {
      if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
      name = advance().text;
    }
    if (!expect("in")) return nullptr;
    NodePtr iterable = parse_cond_expr();
    NodePtr body = parse_block();
    std::vector<Field> fields = {{"name", s(name)}, {"iterable", n(iterable)},
                                 {"body", n(body)}};
    if (pattern) fields.push_back({"pattern", n(pattern)});
    fields.push_back({"mutable", b(mutable_)});
    return node("ForExpr", merge(start.span, prev_span()), std::move(fields));
  }

  // 1:1 with larkin/parser.py::_parse_braced_list / _parse_decl_body.
  std::vector<NodePtr> parse_decl_body(const std::function<NodePtr()>& item) {
    std::vector<NodePtr> items;
    if (!at("{")) { error("E1001", current().span); return items; }
    Token open = advance();
    while (true) {
      skip_newlines();
      if (at("DOC_COMMENT") || at("COMMENT")) { advance(); continue; }
      if (at("}")) { advance(); return items; }
      if (at("EOF")) { error("E1007", open.span); return items; }
      size_t before = index_;
      NodePtr got = item();
      if (got) items.push_back(got);
      if (index_ == before) { advance(); continue; }
      if (at(",")) { advance(); continue; }
      if (at("}") || at("NEWLINE")) continue;
      if (at("EOF")) { error("E1007", open.span); return items; }
      error("E1001", current().span);
      while (!at_any({"NEWLINE", ",", "}", "EOF"})) advance();
      if (at(",")) advance();
    }
  }

  std::vector<NodeValue> parse_type_param_values() {
    std::vector<NodeValue> out;
    if (!at("[")) return out;
    advance();
    if (!at("]")) {
      if (at("IDENT")) out.push_back(s(advance().text));
      while (at(",")) { advance(); if (at("IDENT")) out.push_back(s(advance().text)); }
      while (!at("]") && !at("EOF")) advance();
    }
    expect("]");
    return out;
  }

  NodePtr parse_method_item(bool in_trait) {
    (void)in_trait;
    Span start = current().span;
    std::vector<NodePtr> attrs, directives;
    while (at("@") || at("#")) {
      if (at("@")) {
        Token a = advance();
        std::string name = advance().text;
        std::vector<NodePtr> args;
        if (at("(")) {
          advance();
          while (!at(")") && !at("EOF")) {
            if (current().kind == "STR" || current().kind == "INT") {
              Token x = advance();
              args.push_back(node("StrLit", x.span, {{"value", s(x.value.s)}}));
            } else advance();
            if (at(",")) advance();
          }
          expect(")");
        }
        attrs.push_back(node("Attr", merge(a.span, prev_span()),
                             {{"name", s(name)}, {"args", nlist(args)},
                              {"named", NodeValue::empty_object()}}));
      } else directives.push_back(parse_directive());
      skip_newlines();
    }
    if (!at("fn")) { error("E1002", current().span); return nullptr; }
    Token st = current(); st.span = start;
    NodePtr method = parse_fn("", false, attrs, st);
    if (method && !directives.empty())
      add_extra(method, "directives", NodeValue::nodes(directives));
    return method;
  }

  NodePtr parse_enum(const std::string& doc, bool exported,
                     const std::vector<NodePtr>& attrs, const Token& start) {
    advance();  // enum
    if (!at("IDENT")) { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    auto tps = parse_type_param_values();
    auto variants = parse_decl_body([&]() -> NodePtr {
      Span sp = current().span;
      if (!at("IDENT")) { error("E1006", current().span); return nullptr; }
      Token nm = advance();
      std::vector<NodePtr> payload;
      if (at("(")) {
        advance();
        while (!at(")") && !at("EOF")) {
          size_t before = index_;
          payload.push_back(parse_type());
          if (index_ == before) break;
          if (at(",")) { advance(); continue; }
          break;
        }
        expect(")");
      }
      return node("VariantDecl", merge(sp, prev_span()),
                  {{"name", s(nm.text)}, {"payload", nlist(payload)}});
    });
    return node("EnumDecl", merge(start.span, prev_span()),
                {{"name", s(name)}, {"type_params", NodeValue::values(tps)},
                 {"variants", nlist(variants)}, {"attrs", nlist(attrs)},
                 {"doc", doc.empty() ? NodeValue::none() : s(doc)},
                 {"exported", b(exported)}});
  }

  NodePtr parse_trait(const std::string& doc, bool exported,
                      const std::vector<NodePtr>& attrs, const Token& start) {
    advance();
    if (!at("IDENT")) { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    auto tps = parse_type_param_values();
    auto methods = parse_decl_body([&]() { return parse_method_item(true); });
    return node("TraitDecl", merge(start.span, prev_span()),
                {{"name", s(name)}, {"type_params", NodeValue::values(tps)},
                 {"methods", nlist(methods)}, {"attrs", nlist(attrs)},
                 {"doc", doc.empty() ? NodeValue::none() : s(doc)},
                 {"exported", b(exported)}});
  }

  NodePtr parse_impl(const std::string& doc,
                     const std::vector<NodePtr>& attrs, const Token& start) {
    advance();
    NodePtr first = parse_type();
    NodePtr trait, impl_type = first;
    if (at("for")) { advance(); skip_newlines(); trait = first; impl_type = parse_type(); }
    auto methods = parse_decl_body([&]() { return parse_method_item(false); });
    return node("ImplDecl", merge(start.span, prev_span()),
                {{"trait", trait ? n(trait) : NodeValue::none()},
                 {"type", n(impl_type)}, {"methods", nlist(methods)},
                 {"attrs", nlist(attrs)},
                 {"doc", doc.empty() ? NodeValue::none() : s(doc)}});
  }

  void insert_self_param(const NodePtr& method) {
    if (!method) return;
    auto it = std::find_if(method->fields.begin(), method->fields.end(),
                           [](const Field& f) { return f.first == "params"; });
    if (it == method->fields.end() || it->second.kind != NodeValue::Kind::List)
      return;
    auto& list = it->second.list;
    bool has_self = !list.empty() && list[0].kind == NodeValue::Kind::Node &&
                    list[0].node && list[0].node->kind == "Param";
    if (has_self) {
      for (const auto& f : list[0].node->fields)
        if (f.first == "name" && f.second.kind == NodeValue::Kind::Str &&
            f.second.s == "self") return;
    }
    NodePtr p = node("Param", method->span, {{"name", s("self")}});
    list.insert(list.begin(), NodeValue::nd(p));
  }

  NodePtr parse_class(const std::string& doc, bool exported,
                      const std::vector<NodePtr>& attrs, const Token& start,
                      bool is_team) {
    advance();  // class / team
    if (!at("IDENT")) { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    NodePtr base;
    std::vector<NodePtr> traits, fields, methods;
    if (!is_team && at("(")) {
      advance(); skip_newlines();
      if (!at(")")) {
        base = parse_type();
        while (at(",")) { advance(); skip_newlines(); traits.push_back(parse_type()); }
      }
      expect(")");
    }
    auto make_result = [&]() {
      return node("ClassDecl", merge(start.span, prev_span()),
                  {{"name", s(name)},
                   {"base", base ? n(base) : NodeValue::none()},
                   {"traits", nlist(traits)}, {"fields", nlist(fields)},
                   {"methods", nlist(methods)}, {"attrs", nlist(attrs)},
                   {"doc", doc.empty() ? NodeValue::none() : s(doc)},
                   {"exported", b(exported)}, {"is_team", b(is_team)}});
    };
    if (!at("{")) { error("E1001", current().span); return make_result(); }
    advance();
    while (true) {
      skip_newlines();
      if (at("EOF")) { error("E1007", start.span); break; }
      if (at("}")) { advance(); break; }
      if (at("COMMENT") || at("DOC_COMMENT") || at(";")) { advance(); continue; }
      if (!is_team && (at("let") || at("mut"))) {
        Token kw = advance(); skip_newlines();
        if (!at("IDENT")) { error("E1006", current().span); continue; }
        std::string fname = advance().text;
        NodePtr ftype;
        if (!at(":")) { error("E1001", current().span);
                        ftype = node("TypeName", current().span, {{"name", s("")}}); }
        else { advance(); skip_newlines(); ftype = parse_type(); }
        NodePtr def;
        if (at("=")) { advance(); skip_newlines(); def = parse_expr(); }
        std::vector<Field> ff = {{"name", s(fname)}, {"type", n(ftype)},
                                 {"mutable", b(kw.kind == "mut")}};
        if (def) ff.push_back({"default", n(def)});
        fields.push_back(node("ClassField", merge(kw.span, prev_span()), std::move(ff)));
        continue;
      }
      if (at("fn") || at("@") || at("#")) {
        NodePtr method;
        if (at("fn") && !is_team) {
          Token st = current();
          method = parse_fn("", false, {}, st);
        } else method = parse_method_item(false);
        insert_self_param(method);
        if (method) methods.push_back(method);
        continue;
      }
      size_t before = index_;
      error(is_team ? "E1001" : "E1002", current().span);
      while (!at_any({"NEWLINE", ";", "}", "fn", "EOF"})) advance();
      if (index_ == before) advance();
    }
    return make_result();
  }

  // -- declarations ------------------------------------------------------
  // 1:1 with larkin/parser.py::_parse_type_params_with_bounds.
  void parse_type_params_with_bounds(std::vector<NodeValue>& names,
                                     std::vector<NodePtr>& bounds) {
    if (!at("[")) return;
    Token open = advance();
    std::set<std::string> seen;
    bool bad = false;
    while (!at("]") && !at("EOF")) {
      if (at("IDENT")) {
        Token tok = advance();
        if (seen.count(tok.text)) { error("E1012", tok.span); bad = true; }
        else { seen.insert(tok.text); names.push_back(s(tok.text)); }
        if (at(":")) {
          advance(); skip_newlines();
          std::vector<NodePtr> traits;
          traits.push_back(parse_type());
          while (at("+")) { advance(); skip_newlines(); traits.push_back(parse_type()); }
          bounds.push_back(node("TypeBound", merge(tok.span, traits.back()->span),
                               {{"param", s(tok.text)}, {"traits", nlist(traits)}}));
        }
      } else {
        error("E1012", current().span); bad = true;
        while (!at_any({",", "]", "EOF"})) advance();
        if (at(",")) { advance(); continue; }
        break;
      }
      if (at(",")) { advance(); continue; }
      if (at("]")) break;
      error("E1012", current().span); bad = true;
      while (!at_any({",", "]", "EOF"})) advance();
      if (at(",")) { advance(); continue; }
      break;
    }
    Token close = current();
    if (at("]")) advance();
    else error("E1001", current().span);
    if (names.empty() && !bad) error("E1012", merge(open.span, close.span));
  }

  // 1:1 with larkin/parser.py::_parse_where_clause.
  std::vector<NodePtr> parse_where_clause() {
    std::vector<NodePtr> bounds;
    advance(); skip_newlines();
    while (!at("{") && !at("EOF")) {
      Span start = current().span;
      if (!at("IDENT")) { error("E1006", current().span); break; }
      std::string name = advance().text;
      while (at("::")) {
        advance();
        if (!at("IDENT")) { error("E1006", current().span); break; }
        name += "::" + advance().text;
      }
      if (!at(":")) { error("E1001", current().span); break; }
      advance(); skip_newlines();
      std::vector<NodePtr> traits;
      traits.push_back(parse_type());
      while (at("+")) { advance(); skip_newlines(); traits.push_back(parse_type()); }
      bounds.push_back(node("TypeBound", merge(start, traits.back()->span),
                           {{"param", s(name)}, {"traits", nlist(traits)}}));
      if (at(",")) { advance(); skip_newlines(); continue; }
      break;
    }
    skip_newline_before({"{"});
    return bounds;
  }

  // 1:1 with larkin/parser.py::_parse_contract_clauses.
  void parse_contract_clauses(std::vector<NodePtr>& pre,
                              std::vector<NodePtr>& post) {
    while (current().kind == "IDENT" &&
           (current().text == "pre" || current().text == "post")) {
      size_t saved = index_;
      Token kw = advance();
      skip_newlines();
      if (!at("{")) { index_ = saved; break; }
      NodePtr clause = parse_block();
      std::vector<NodePtr>& target = kw.text == "pre" ? pre : post;
      for (const auto& f : clause->fields) {
        if (f.first != "items" || f.second.kind != NodeValue::Kind::List) continue;
        for (const auto& item : f.second.list) {
          if (item.kind != NodeValue::Kind::Node || !item.node) continue;
          // Statements (LetStmt/Assign/...) are invalid in a contract clause.
          static const std::set<std::string> kStmts = {
              "LetStmt", "DestructureStmt", "Assign", "GuardStmt", "DeferStmt",
              "WhileExpr", "ForExpr", "DoWhileExpr", "LoopExpr", "TryExpr",
              "ReturnExpr", "BreakExpr", "ContinueExpr", "WithExpr"};
          if (kStmts.count(item.node->kind)) error("E3034", item.node->span);
          else target.push_back(item.node);
        }
      }
      skip_newline_before({"pre", "post", "{"});
    }
  }

  NodePtr parse_fn(const std::string& doc, bool exported,
                   const std::vector<NodePtr>& attrs,
                   const Token& start, const std::string& abi = "") {
    advance();  // fn
    if (current().kind != "IDENT" && !at("export")) {
      error("E1006", current().span); return nullptr;
    }
    std::string name = advance().text;
    std::vector<NodeValue> type_params;
    std::vector<NodePtr> bounds, pre, post;
    parse_type_params_with_bounds(type_params, bounds);
    expect("(");
    std::vector<NodePtr> params;
    if (!at(")")) {
      params.push_back(parse_param());
      while (at(",")) { advance(); if (!at(")")) params.push_back(parse_param()); }
    }
    expect(")");
    NodePtr ret = nullptr;
    if (at("->")) { advance(); ret = parse_type(); }
    if (at("where")) {
      std::vector<NodePtr> w = parse_where_clause();
      for (auto& x : w) bounds.push_back(x);
    }
    parse_contract_clauses(pre, post);
    NodePtr body = nullptr;
    if (at("{")) body = parse_block();
    else if (at(";") || at("NEWLINE")) { /* trait method signature */ }
    Span sp = merge(start.span, prev_span());
    std::vector<Field> fields = {
        {"name", s(name)},
        {"type_params", NodeValue::values(type_params)},
        {"params", nlist(params)},
        {"ret", ret ? n(ret) : NodeValue::none()},
        {"body", body ? n(body) : NodeValue::none()},
        {"attrs", nlist(attrs)},
        {"doc", doc.empty() ? NodeValue::none() : s(doc)},
        {"exported", b(exported)},
        {"bounds", nlist(bounds)},
        {"pre", nlist(pre)},
        {"post", nlist(post)},
    };
    if (!abi.empty()) fields.push_back({"abi", s(abi)});
    return node("FnDecl", sp, std::move(fields));
  }

  NodePtr parse_fn_from(const std::string& doc, bool exported,
                        const std::vector<NodePtr>& attrs,
                        const Token& start, const std::string& abi,
                        const Token& fn_tok) {
    (void)fn_tok;
    if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    expect("(");
    std::vector<NodePtr> params;
    if (!at(")")) {
      params.push_back(parse_param());
      while (at(",")) { advance(); if (!at(")")) params.push_back(parse_param()); }
    }
    expect(")");
    NodePtr ret = nullptr;
    if (at("->")) { advance(); ret = parse_type(); }
    if (at("{")) { unsupported("extern fn with a body"); return nullptr; }
    Span sp = merge(start.span, prev_span());
    std::vector<Field> fields = {
        {"name", s(name)},
        {"type_params", empty()},
        {"params", nlist(params)},
        {"ret", ret ? n(ret) : NodeValue::none()},
        {"body", NodeValue::none()},
        {"attrs", nlist(attrs)},
        {"doc", doc.empty() ? NodeValue::none() : s(doc)},
        {"exported", b(exported)},
        {"bounds", empty()},
        {"pre", empty()},
        {"post", empty()},
        {"abi", s(abi)},
    };
    return node("FnDecl", sp, std::move(fields));
  }

  NodePtr parse_param() {
    Token start = current();
    if (current().kind != "IDENT" && current().kind != "self") {
      error("E1006", current().span);
      return node("Param", start.span, {{"name", s("_")}});
    }
    std::string name = advance().text;
    NodePtr type = nullptr;
    if (at(":")) { advance(); type = parse_type(); }
    NodePtr def = nullptr;
    if (at("=")) { advance(); def = parse_expr(); }
    std::vector<Field> fields = {{"name", s(name)},
                                 {"type", type ? n(type) : NodeValue::none()}};
    if (def) fields.push_back({"default", n(def)});
    return node("Param", merge(start.span, prev_span()), std::move(fields));
  }

  NodePtr parse_global(const std::string& doc, bool exported,
                       const std::vector<NodePtr>& attrs, const Token& start,
                       const std::string& storage) {
    bool lazy = false, mutable_ = false;
    if (at("lazy")) { lazy = true; advance(); }
    if (at("const")) { advance(); }
    else if (at("static")) {
      advance();
      if (at("mut")) { mutable_ = true; advance(); }
    } else if (at("let")) { advance(); }
    else if (at("mut")) { mutable_ = true; advance(); }
    else if (at("lazy")) { lazy = true; advance(); }
    if (at("fn")) {
      NodePtr fn = parse_fn(doc, exported, attrs, start);
      if (fn) add_extra(fn, "lazy", NodeValue::boolean(true));
      return fn;
    }
    if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    NodePtr type = nullptr;
    if (at(":")) { advance(); type = parse_type(); }
    NodePtr init = nullptr;
    if (at("=")) { advance(); init = parse_expr(); }
    std::vector<Field> fields = {
        {"name", s(name)}, {"mutable", b(mutable_)},
        {"type", type ? n(type) : NodeValue::none()},
        {"init", init ? n(init) : NodeValue::none()},
        {"attrs", nlist(attrs)},
        {"doc", doc.empty() ? NodeValue::none() : s(doc)},
        {"exported", b(exported)}, {"lazy", b(lazy)},
    };
    if (!storage.empty()) fields.push_back({"storage", s(storage)});
    return node("GlobalDecl", merge(start.span, prev_span()), std::move(fields));
  }

  std::vector<NodeValue> parse_path() {
    std::vector<NodeValue> path;
    if (current().kind == "IDENT" || is_type_keyword(current().kind))
      path.push_back(s(advance().text));
    while (at("::") || at(".")) {
      advance();
      if (current().kind == "IDENT" || is_type_keyword(current().kind))
        path.push_back(s(advance().text));
    }
    return path;
  }

  std::vector<NodePtr> parse_import_names(const Span* base = nullptr) {
    std::vector<NodePtr> names;
    if (!at("{")) return names;
    advance();
    while (!at("}") && !at("EOF")) {
      if (current().kind == "IDENT") {
        Token nm = advance();
        std::string a;
        if (at("as")) { advance(); if (current().kind == "IDENT") a = advance().text; }
        Span sp = base ? merge(*base, prev_span()) : merge(nm.span, prev_span());
        names.push_back(node("ImportName", sp,
                             {{"name", s(nm.text)},
                              {"alias", a.empty() ? NodeValue::none() : s(a)}}));
      } else advance();
      if (at(",")) advance();
    }
    expect("}");
    return names;
  }

  NodePtr import_decl(const Token& start, const std::string& flavour,
                      std::vector<NodeValue> path, std::vector<NodePtr> names,
                      const std::string& alias) {
    std::vector<Field> fields = {{"kind", s(flavour)},
                                 {"path", NodeValue::values(std::move(path))}};
    if (!names.empty()) fields.push_back({"names", nlist(names)});
    if (!alias.empty()) fields.push_back({"alias", s(alias)});
    return node("ImportDecl", merge(start.span, prev_span()), std::move(fields));
  }

  NodePtr parse_import(bool exported, const Token& start) {
    if (at("from")) {
      // from a::b import { x, y }  /  from a::b import x
      advance();
      std::vector<NodeValue> path = parse_path();
      if (at("import")) advance();
      std::vector<NodePtr> names = parse_import_names();
      if (names.empty() && (current().kind == "IDENT")) {
        Token nm = advance();
        std::string a;
        if (at("as")) { advance(); if (current().kind == "IDENT") a = advance().text; }
        names.push_back(node("ImportName", merge(nm.span, prev_span()),
                             {{"name", s(nm.text)},
                              {"alias", a.empty() ? NodeValue::none() : s(a)}}));
      }
      return import_decl(start, "from", path, names, "");
    }
    expect("import");
    if (at("*")) {                 // import *from a::b
      advance(); skip_newlines();
      expect("from"); skip_newlines();
      std::vector<NodeValue> path = parse_path();
      return import_decl(start, "all", path, {}, "");
    }
    if (at("{")) {
      std::vector<NodePtr> names = parse_import_names(&start.span);
      std::vector<NodeValue> path;
      if (at("from")) { advance(); path = parse_path(); }
      return import_decl(start, "names", path, names, "");
    }
    std::vector<NodeValue> path = parse_path();
    std::string alias;
    if (at("as")) { advance(); if (current().kind == "IDENT") alias = advance().text; }
    return import_decl(start, "path", path, {}, alias);
  }

  NodePtr parse_struct_or_alias(const std::string& doc, bool exported,
                                const std::vector<NodePtr>& attrs,
                                const Token& start) {
    if (at("type") || at("newtype")) {
      bool newtype = at("newtype");
      advance();
      std::string name = advance().text;
      std::vector<NodeValue> tps;
      if (at("[")) {
        advance();
        while (!at("]") && !at("EOF")) {
          if (current().kind == "IDENT") tps.push_back(s(advance().text));
          else advance();
        }
        expect("]");
      }
      if (at("=")) advance();
      NodePtr target = parse_type();
      return node("TypeAliasDecl", merge(start.span, prev_span()),
                  {{"name", s(name)}, {"type_params", NodeValue::values(tps)},
                   {"target", n(target)}, {"newtype", b(newtype)},
                   {"attrs", nlist(attrs)},
                   {"doc", doc.empty() ? NodeValue::none() : s(doc)},
                   {"exported", b(exported)}});
    }
    if (at("struct")) {
      advance();
      std::string name = advance().text;
      std::vector<NodeValue> tps;
      if (at("[")) {
        advance();
        while (!at("]") && !at("EOF")) {
          if (current().kind == "IDENT") tps.push_back(s(advance().text));
          else advance();
        }
        expect("]");
      }
      std::vector<NodePtr> fields;
      if (at("{")) {
        advance(); skip_newlines();
        while (!at("}") && !at("EOF")) {
          if (at("NEWLINE") || at(",")) { advance(); continue; }
          if (current().kind == "IDENT") {
            Token f = advance();
            NodePtr ty = nullptr;
            if (at(":")) { advance(); ty = parse_type(); }
            fields.push_back(node("FieldDecl", merge(f.span, prev_span()),
                                  {{"name", s(f.text)}, {"type", ty ? n(ty) : NodeValue::none()}}));
          } else advance();
          if (at(",")) advance();
          skip_newlines();
        }
        expect("}");
      }
      return node("StructDecl", merge(start.span, prev_span()),
                  {{"name", s(name)}, {"type_params", NodeValue::values(tps)},
                   {"fields", nlist(fields)}, {"attrs", nlist(attrs)},
                   {"doc", doc.empty() ? NodeValue::none() : s(doc)},
                   {"exported", b(exported)}});
    }
    unsupported("declaration " + start.kind);
    return nullptr;
  }

  // 1:1 with larkin/parser.py::_parse_directive.
  NodePtr parse_directive() {
    Token hash = advance();  // #
    if (!at("IDENT")) {
      error("E1014", current().span);
      return node("Directive", merge(hash.span, current().span),
                  {{"name", s("")}, {"args", NodeValue::object_map({})}});
    }
    Token name = advance();
    std::vector<std::pair<std::string, NodeValue>> args;
    Span end_span = name.span;
    if (at("(")) {
      advance();
      while (!at(")") && !at("EOF")) {
        size_t before = index_;
        if (at("IDENT") && peek().kind == ":") {
          std::string key = current().text;
          advance(); advance(); skip_newlines();
          args.emplace_back(key, n(parse_expr()));
        } else {
          error("E1014", current().span);
          parse_expr();
        }
        if (index_ == before) break;
        if (at(",")) { advance(); continue; }
        break;
      }
      Token close = current();
      expect(")");
      end_span = close.span;
    }
    return node("Directive", merge(hash.span, end_span),
                {{"name", s(name.text)}, {"args", NodeValue::object_map(args)}});
  }

  NodePtr parse_decl(const std::string& doc) {
    Token start = current();
    std::vector<NodePtr> attrs;
    std::vector<NodePtr> directives;
    bool exported = false;
    while (true) {
      if (at("@")) {
        Token a = advance();
        std::string name = advance().text;
        std::vector<NodePtr> args;
        if (at("(")) {
          advance();
          while (!at(")") && !at("EOF")) {
            if (current().kind == "STR" || current().kind == "INT") {
              Token x = advance();
              args.push_back(node("StrLit", x.span, {{"value", s(x.value.s)}}));
            } else advance();
            if (at(",")) advance();
          }
          expect(")");
        }
        attrs.push_back(node("Attr", merge(a.span, prev_span()),
                             {{"name", s(name)}, {"args", nlist(args)},
                              {"named", NodeValue::empty_object()}}));
      } else if (at("#")) {
        directives.push_back(parse_directive());
      } else if (at("export")) {
        Token x = advance();
        if (exported) error("E1002", x.span);
        exported = true;
      } else break;
      skip_newlines();
    }
    auto attach = [&](NodePtr decl) -> NodePtr {
      if (decl && !directives.empty())
        add_extra(decl, "directives", NodeValue::nodes(directives));
      return decl;
    };
    if (at("fn")) return attach(parse_fn(doc, exported, attrs, start));
    // Phase 5: `extern "C" fn name(...) -> T` — declaration only, no body.
    // `extern` stays an IDENT in the token stream so the frozen Python
    // oracle's dump-tokens output is unchanged.
    if (current().kind == "IDENT" && current().text == "extern" &&
        peek().kind == "STR" &&
        (peek().value.kind == Json::Kind::Str && peek().value.s == "C") &&
        peek(2).kind == "fn") {
      advance();                       // extern
      advance();                       // "C"
      advance();                       // fn
      // Reuse parse_fn's body by shifting the start token back conceptually:
      // create the FnDecl directly with the same field layout.
      Token fn_tok = t_[std::min(index_ - 1, t_.size() - 1)];
      return attach(parse_fn_from(doc, exported, attrs, start, "C", fn_tok));
    }
    if (at("const") || at("static") || at("let") || at("mut") || at("lazy")) {
      std::string storage;
      if (at("const")) storage = "const";
      else if (at("static")) storage = "static";
      return attach(parse_global(doc, exported, attrs, start, storage));
    }
    if (at("import") || at("from")) return attach(parse_import(exported, start));
    if (at("type") || at("newtype") || at("struct"))
      return attach(parse_struct_or_alias(doc, exported, attrs, start));
    if (at("enum")) return attach(parse_enum(doc, exported, attrs, start));
    if (at("trait")) return attach(parse_trait(doc, exported, attrs, start));
    if (at("impl")) return attach(parse_impl(doc, attrs, start));
    if (at("class")) return attach(parse_class(doc, exported, attrs, start, false));
    if (at("team")) return attach(parse_class(doc, exported, attrs, start, true));
    error("E1002", start.span);
    return nullptr;
  }

  NodePtr parse_module() {
    std::vector<NodePtr> decls;
    std::string module_doc;
    while (!at("EOF")) {
      if (at("NEWLINE") || at(";") || at("COMMENT")) { advance(); continue; }
      std::vector<std::string> doc_lines;
      bool blank_after = false;
      while (at("DOC_COMMENT")) {
        Token tok = advance();
        doc_lines.push_back(tok.value.kind == Json::Kind::Str ? tok.value.s : tok.text);
        if (!at("NEWLINE")) break;
        advance();
        if (at("DOC_COMMENT")) {
          if (current().leading_newlines >= 1) { blank_after = true; break; }
          continue;
        }
        blank_after = current().leading_newlines >= 1;
        break;
      }
      skip_newlines();
      if (!doc_lines.empty() && decls.empty() && blank_after) {
        for (size_t k = 0; k < doc_lines.size(); ++k) {
          if (k) module_doc += "\n";
          module_doc += doc_lines[k];
        }
        doc_lines.clear();
      }
      if (at("EOF")) {
        if (!doc_lines.empty() && decls.empty()) {
          for (auto& l : doc_lines) { if (!module_doc.empty()) module_doc += "\n"; module_doc += l; }
        }
        break;
      }
      std::string doc;
      for (size_t k = 0; k < doc_lines.size(); ++k) {
        if (k) doc += "\n";
        doc += doc_lines[k];
      }
      size_t before = index_;
      NodePtr decl = parse_decl(doc);
      if (decl) decls.push_back(decl);
      if (index_ == before) advance();
    }
    Span sp = merge(t_.front().span, t_.back().span);
    std::vector<Field> fields = {{"module_path", s(module_path_)},
                                 {"decls", nlist(decls)}};
    if (!module_doc.empty()) fields.push_back({"doc", s(module_doc)});
    return node("Module", sp, std::move(fields));
  }
};

ParseResult parse_source(const std::vector<Token>& tokens,
                         const std::string& file,
                         const std::string& module_path) {
  return Parser(tokens, file, module_path).run();
}

}  // namespace larkin

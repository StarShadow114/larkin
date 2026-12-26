// C++ parser — Snapshot 1 subset of larkin/parser.py.
// Constructs not yet ported set `unsupported` and are reported honestly.
#include "larkin/parser.hpp"

#include <algorithm>
#include <set>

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
    if (level == 0 && kAssignOps.count(kind())) {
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
        continue;
      }
      if (at(".") || at("::")) {
        Token dot = advance();
        if (dot.kind == "::" && (current().kind == "<")) {
          unsupported("turbofish");
          return expr;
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
      if (at("as")) {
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
        advance();  // {
        std::vector<NodePtr> fields;
        skip_newlines();
        while (!at("}")) {
          Token fname = current();
          if (fname.kind != "IDENT") { unsupported("struct field name");
                                       return var; }
          advance();
          skip_newlines();
          if (at("=") || at(":")) advance();
          else { unsupported("struct field initializer"); return var; }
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
        NodePtr ty = node("TypeName", sp,
            {{"name", s(tok.text)}, {"args", NodeValue::values({})},
             {"qualifier", NodeValue::values({})}});
        return node("StructLit", merge(sp, prev_span()),
            {{"type_expr", n(ty)}, {"fields", nlist(fields)}});
      }
      return var;
    }
    if (tok.kind == "$" ) { unsupported("string interpolation"); advance(); return node("StrLit", sp, {{"value", s("")}}); }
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
    if (tok.kind == "match") { unsupported("match"); return node("NilLit", sp, {}); }
    if (tok.kind == "loop") { unsupported("loop"); return node("NilLit", sp, {}); }
    if (tok.kind == "do") { unsupported("do-while"); return node("NilLit", sp, {}); }
    if (tok.kind == "try") { unsupported("try/except"); return node("NilLit", sp, {}); }
    if (tok.kind == "with") { unsupported("with"); return node("NilLit", sp, {}); }
    if (tok.kind == "believe") { unsupported("believe"); return node("NilLit", sp, {}); }
    if (tok.kind == "switch") { unsupported("switch"); return node("NilLit", sp, {}); }
    if (tok.kind == "fn") { unsupported("lambda"); return node("NilLit", sp, {}); }
    if (tok.kind == "guard") { unsupported("guard"); return node("NilLit", sp, {}); }
    if (tok.kind == "defer") { unsupported("defer"); return node("NilLit", sp, {}); }
    if (tok.kind == "together") { unsupported("together"); return node("NilLit", sp, {}); }
    if (tok.kind == "contract_assert") {
      Token kw = advance();
      skip_newlines();
      NodePtr cond = parse_expr();
      Span csp = merge_spans(&kw.span, &cond->span);
      return node("ContractAssert", csp,
                  {{"cond", n(cond)}, {"label", s("contract_assert")}});
    }
    // A type name in expression position is a turbofish (`identity[Int](5)`),
    // not a syntax error: report it as an unported construct so the oracle
    // records an honest skip instead of a mismatch.
    if (tok.kind == "Int" || tok.kind == "Long" || tok.kind == "Float" ||
        tok.kind == "Bool" || tok.kind == "Char" || tok.kind == "Str" ||
        tok.kind == "Void" || tok.kind == "Any") {
      unsupported("turbofish");
      advance();
      return node("NilLit", sp, {});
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
    Token start = current();
    if (start.kind == "let" || start.kind == "mut") {
      advance();
      bool mutable_ = start.kind == "mut";
      if (at("mut")) { mutable_ = true; advance(); }
      if (at("(")) { unsupported("destructuring statement"); return nullptr; }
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
      else body = parse_statement();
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
    if (at("(")) { unsupported("destructuring for"); return nullptr; }
    if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    if (!expect("in")) return nullptr;
    NodePtr iterable = parse_cond_expr();
    NodePtr body = parse_block();
    std::vector<Field> fields = {{"name", s(name)}, {"iterable", n(iterable)},
                                 {"body", n(body)}};
    if (mutable_) fields.push_back({"mutable", b(true)});
    return node("ForExpr", merge(start.span, prev_span()), std::move(fields));
  }

  // -- declarations ------------------------------------------------------
  NodePtr parse_fn(const std::string& doc, bool exported,
                   const std::vector<NodePtr>& attrs,
                   const Token& start, const std::string& abi = "") {
    advance();  // fn
    if (current().kind != "IDENT") { error("E1006", current().span); return nullptr; }
    std::string name = advance().text;
    std::vector<NodeValue> type_params;
    if (at("[")) {
      advance();
      if (!at("]")) {
        if (current().kind == "IDENT") type_params.push_back(s(advance().text));
        else { unsupported("trait bounds"); }
        while (at(",")) { advance(); if (current().kind == "IDENT") type_params.push_back(s(advance().text)); }
        while (!at("]") && !at("EOF")) advance();
      }
      expect("]");
    }
    expect("(");
    std::vector<NodePtr> params;
    if (!at(")")) {
      params.push_back(parse_param());
      while (at(",")) { advance(); if (!at(")")) params.push_back(parse_param()); }
    }
    expect(")");
    NodePtr ret = nullptr;
    if (at("->")) { advance(); ret = parse_type(); }
    // where clause
    if (at("where")) { unsupported("where clause"); while (!at("{") && !at("EOF")) advance(); }
    // contract clauses
    if (current().kind == "IDENT" && (current().text == "pre" || current().text == "post")) {
      unsupported("contract clauses");
      while (!at("{") && !at("EOF")) advance();
    }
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
        {"bounds", empty()},
        {"pre", empty()},
        {"post", empty()},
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
    if (at("fn")) { unsupported("lazy fn"); return nullptr; }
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

  NodePtr parse_decl(const std::string& doc) {
    Token start = current();
    std::vector<NodePtr> attrs;
    while (at("@")) {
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

      skip_newlines();
    }
    if (at("#")) { unsupported("compiler directive"); return nullptr; }
    bool exported = false;
    if (at("export")) {
      exported = true;
      advance();
    }
    if (at("fn")) return parse_fn(doc, exported, attrs, start);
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
      return parse_fn_from(doc, exported, attrs, start, "C", fn_tok);
    }
    if (at("const") || at("static") || at("let") || at("mut") || at("lazy")) {
      std::string storage;
      if (at("const")) storage = "const";
      else if (at("static")) storage = "static";
      return parse_global(doc, exported, attrs, start, storage);
    }
    if (at("import") || at("from")) return parse_import(exported, start);
    if (at("type") || at("newtype") || at("struct"))
      return parse_struct_or_alias(doc, exported, attrs, start);
    if (at_any({"enum", "trait", "impl", "class", "team"})) {
      unsupported("declaration " + start.kind);
      return nullptr;
    }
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
          if (current().leading_newlines >= 1) blank_after = true;
          continue;
        }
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

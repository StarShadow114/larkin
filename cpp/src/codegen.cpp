// C++ bytecode backend — Phase 2 of the 0.3.1 line.
// Emits the same Function JSON shape as larkin/bytecode.py.
#include "larkin/codegen.hpp"
#include "larkin/opcodes_gen.hpp"

#include <algorithm>
#include <cstdio>
#include <map>
#include <set>

namespace larkin {

namespace {
// The ISA enum comes from the generated header (spec/opcodes.yml).
using namespace larkin::op;

const std::map<std::string, int>& binary_ops() {
  static const std::map<std::string, int> m = {
      {"+", ADD}, {"-", SUB}, {"*", MUL}, {"/", DIV}, {"%", MOD},
      {"**", POW}, {"==", EQ}, {"!=", NE}, {"<", LT}, {"<=", LE},
      {">", GT}, {">=", GE}, {"&", BITAND}, {"|", BITOR}, {"^", BITXOR},
      {"<<", SHL}, {">>", SHR},
  };
  return m;
}
const std::map<std::string, int>& long_binary_ops() {
  static const std::map<std::string, int> m = {
      {"+", LADD}, {"-", LSUB}, {"*", LMUL}, {"/", LDIV}, {"%", LMOD},
      {"**", LPOW}, {"&", LBITAND}, {"|", LBITOR}, {"^", LBITXOR},
      {"<<", LSHL}, {">>", LSHR},
  };
  return m;
}
const std::map<std::string, int>& unary_ops() {
  static const std::map<std::string, int> m = {
      {"-", NEG}, {"!", NOT}, {"not", NOT}, {"~", BITNOT},
  };
  return m;
}
const std::map<std::string, int>& long_unary_ops() {
  static const std::map<std::string, int> m = {{"-", LNEG}, {"~", LBITNOT}};
  return m;
}

NodePtr first(const NodePtr& n, const std::string& key) {
  const NodeValue* v = node_field(n, key);
  return (v && v->kind == NodeValue::Kind::Node) ? v->node : nullptr;
}
std::vector<NodePtr> children(const NodePtr& n, const std::string& key) {
  return node_list(n, key);
}

struct LoopInfo {
  std::vector<int> break_jumps;
  int continue_jump = -1;
  std::vector<int> continue_jumps;  // DoWhile: patched to the condition
};

class FunctionCompiler {
 public:
  FunctionCompiler(const NodePtr& decl, const std::string& name,
                   const std::string& module_path, const CheckResult& check,
                   UnitResult& out)
      : decl_(decl), name_(name), module_path_(module_path), check_(check),
        out_(out), current_span_(decl->span) {}

  void set_thunk(bool value) { thunk_ = value; }

  Json compile() {
    current_span_ = decl_->span;
    scopes_.emplace_back();
    for (const NodePtr& p : children(decl_, "params"))
      declare(node_str(p, "name"));
    NodePtr body = first(decl_, "body");
    std::string ret = type_name_of(first(decl_, "ret"));
    bool is_void = !thunk_ && (ret.empty() || ret == "Void");
    if (!body) {
      emit(NIL, {}, decl_->span);
      emit(RETURN, {}, decl_->span);
    } else {
      compile_block(body, true);
      if (is_void) {
        emit(POP, {}, decl_->span);
        emit(NIL, {}, decl_->span);
      }
      emit(RETURN, {}, decl_->span);
    }
    scopes_.pop_back();

    Json fn = Json::object();
    fn.add("name", Json::string(name_));
    fn.add("file", Json::string(decl_->span.file));
    fn.add("params", Json::integer(static_cast<int64_t>(children(decl_, "params").size())));
    fn.add("locals", Json::integer(locals_count_));
    Json cs = Json::array();
    for (const auto& c : consts_) cs.push(c);
    fn.add("consts", std::move(cs));
    Json code = Json::array();
    for (const auto& ins : code_) code.push(ins);
    fn.add("code", std::move(code));
    Json lines = Json::array();
    for (const auto& l : lines_) lines.push(l);
    fn.add("lines", std::move(lines));
    Json hs = Json::array();
    for (const auto& h : handlers_) {
      Json row = Json::array();
      for (int v : h) row.push(Json::integer(v));
      hs.push(std::move(row));
    }
    fn.add("handlers", std::move(hs));
    Json names = Json::array();
    for (const auto& n : local_names_) names.push(Json::string(n));
    fn.add("local_names", std::move(names));
    return fn;
  }

 private:
  const NodePtr decl_;
  std::string name_, module_path_;
  const CheckResult& check_;
  UnitResult& out_;
  Span current_span_;
  std::vector<Json> code_, lines_, consts_;
  std::vector<std::vector<int>> handlers_;
  std::map<std::string, int> const_index_;
  int locals_count_ = 0;
  std::vector<std::string> local_names_;
  std::vector<std::map<std::string, int>> scopes_;
  std::vector<LoopInfo> loops_;
  bool thunk_ = false;
  std::vector<std::pair<NodePtr, NodePtr>> beliefs_;
  std::vector<int>* pattern_fail_jumps_ = nullptr;
  bool in_belief_ = false;

  static std::string type_name_of(const NodePtr& n) {
    if (!n) return "";
    if (n->kind == "TypeName") return node_str(n, "name");
    return "Other";  // arrays, tuples, optionals, pointers — never Void
  }

  void unsupported(const std::string& reason) {
    if (out_.unsupported.empty()) out_.unsupported = reason;
  }

  int declare(const std::string& name) {
    int slot = locals_count_++;
    local_names_.push_back(name);
    if (!scopes_.empty()) scopes_.back()[name] = slot;
    return slot;
  }
  int new_temp() {
    int slot = locals_count_++;
    local_names_.push_back("$tmp" + std::to_string(slot));
    return slot;
  }
  int lookup(const std::string& name) const {
    for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
      auto f = it->find(name);
      if (f != it->end()) return f->second;
    }
    return -1;
  }

  Json line_pair(const Span& s) {
    Json j = Json::array();
    j.push(Json::integer(s.start_line));
    j.push(Json::integer(s.start_col));
    return j;
  }
  int emit(int op, std::vector<Json> args, const Span& span) {
    Json ins = Json::array();
    ins.push(Json::integer(op));
    for (auto& a : args) ins.push(std::move(a));
    int index = static_cast<int>(code_.size());
    code_.push_back(std::move(ins));
    lines_.push_back(line_pair(span));
    return index;
  }
  int emit_jump(int op) {
    return emit(op, {Json::integer(-1)}, current_span_);
  }
  void patch(int index) {
    Json ins = Json::array();
    ins.push(code_[index].arr[0]);
    ins.push(Json::integer(static_cast<int64_t>(code_.size())));
    code_[index] = std::move(ins);
  }
  void patch_to(int index, int target) {
    Json ins = Json::array();
    ins.push(code_[index].arr[0]);
    ins.push(Json::integer(target));
    code_[index] = std::move(ins);
  }
  int const_index(const std::string& tag, const Json& value) {
    std::string key = tag + "\x1f" + value.dump(0);
    auto it = const_index_.find(key);
    if (it != const_index_.end()) return it->second;
    int index = static_cast<int>(consts_.size());
    Json c = Json::object();
    c.add("t", Json::string(tag));
    if (tag != "nil") c.add("v", value);
    consts_.push_back(std::move(c));
    const_index_[key] = index;
    return index;
  }
  void push_const(const std::string& tag, const Json& value) {
    emit(CONST, {Json::integer(const_index(tag, value))}, current_span_);
  }

  const Annotation* ann(const NodePtr& n) const {
    return annotation(check_.annotations, n);
  }

  // 1:1 with larkin/codegen.py::_belief_key (structural, spans ignored).
  static std::string belief_value_key(const NodeValue& v) {
    switch (v.kind) {
      case NodeValue::Kind::None: return "None";
      case NodeValue::Kind::Bool: return v.b ? "True" : "False";
      case NodeValue::Kind::Int: return std::to_string(v.i);
      case NodeValue::Kind::Float: return std::to_string(v.f);
      case NodeValue::Kind::RawNumber: return "long:" + v.s;
      case NodeValue::Kind::Str: return "str:" + v.s;
      case NodeValue::Kind::EmptyObject: return "{}";
      case NodeValue::Kind::Node: return belief_key(v.node);
      case NodeValue::Kind::ObjectMap: {
        std::string out = "obj(";
        for (const auto& kv : v.object)
          out += kv.first + ":" + belief_value_key(kv.second) + ",";
        return out + ")";
      }
      case NodeValue::Kind::List: {
        std::string out = "[";
        for (const auto& x : v.list) out += belief_value_key(x) + ",";
        return out + "]";
      }
    }
    return "";
  }
  static std::string belief_key(const NodePtr& n) {
    if (!n) return "None";
    std::string out = n->kind + "(";
    for (const auto& f : n->fields)
      if (f.first != "span") out += f.first + ":" + belief_value_key(f.second) + ",";
    return out + ")";
  }

  void compile_expr(const NodePtr& n) {
    if (!n) return;
    if (!beliefs_.empty() && !in_belief_) {
      std::string key = belief_key(n);
      for (auto it = beliefs_.rbegin(); it != beliefs_.rend(); ++it) {
        if (belief_key(it->first) == key) {
          in_belief_ = true;
          compile_expr(it->second);
          in_belief_ = false;
          return;
        }
      }
    }
    current_span_ = n->span;
    const std::string& k = n->kind;
    const Annotation* a = ann(n);

    if (k == "IntLit") { push_const("int", literal_value(n)); return; }
    if (k == "LongLit") {
      const NodeValue* v = node_field(n, "value");
      std::string dec = (v && v->kind == NodeValue::Kind::RawNumber) ? v->s : "0";
      push_const("long", Json::string(dec));
      return;
    }
    if (k == "FloatLit") { push_const("float", literal_value(n)); return; }
    if (k == "BoolLit") {
      push_const("bool", Json::boolean(node_bool(n, "value")));
      return;
    }
    if (k == "CharLit") { push_const("char", literal_value(n)); return; }
    if (k == "StrLit") { push_const("str", Json::string(node_str(n, "value"))); return; }
    if (k == "NilLit") { emit(NIL, {}, n->span); return; }
    if (k == "Var") {
      std::string kind = a ? a->binding_kind : "local";
      if (kind == "error_kind") {
        push_const("str", Json::string(a && !a->fn_name.empty()
                                       ? a->fn_name : node_str(n, "name")));
        return;
      }
      if (kind == "local") {
        int slot = lookup(node_str(n, "name"));
        if (slot < 0) { unsupported("unresolved local"); return; }
        emit(LOAD_LOCAL, {Json::integer(slot)}, n->span);
      } else if (kind == "global") {
        auto it = check_.globals.find(a->global_name);
        bool lazy = it != check_.globals.end() && it->second.lazy;
        if (lazy) {
          emit(LAZY_GET, {Json::string(a->global_name),
                          Json::string(it->second.thunk)}, n->span);
        } else {
          emit(GLOBAL_GET, {Json::string(a->global_name)}, n->span);
        }
      } else {
        std::string target = a && !a->fn_name.empty() ? a->fn_name : node_str(n, "name");
        if (kind == "builtin" && target.rfind("builtin::", 0) != 0)
          target = "builtin::" + target;
        push_const("fn", Json::string(target));
      }
      return;
    }
    if (k == "Call") {
      std::string kind = a ? a->call_kind : "fn";
      auto args = children(n, "args");
      if (kind == "enum_variant") {
        for (const auto& arg : args) compile_expr(arg);
        emit(MAKE_ENUM, {Json::string(a ? a->enum_type_name : ""),
                         Json::integer(a ? a->variant_tag : 0),
                         Json::integer(static_cast<int>(args.size()))}, n->span);
      } else if (kind == "construct") {
        // NEW_CLASS leaves the object on the stack; the init method then
        // receives it as the implicit `self` (argc + 1).
        emit(NEW_CLASS, {Json::string(a ? a->target_name : "")}, n->span);
        if (a && !a->method_owner.empty()) {
          emit(DUP, {}, n->span);
          for (const auto& arg : args) compile_expr(arg);
          emit(CALL, {Json::string(a->method_owner),
                      Json::integer(static_cast<int>(args.size()) + 1)}, n->span);
          emit(POP, {}, n->span);
        }
      } else if (kind == "newtype") {
        for (const auto& arg : args) compile_expr(arg);
      } else if (kind == "team") {
        emit(NIL, {}, n->span);  // implicit receiver
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL, {Json::string(a ? a->target_name : ""),
                    Json::integer(static_cast<int>(args.size()) + 1)}, n->span);
      } else if (kind == "impl_static") {
        NodePtr callee = first(n, "callee");
        compile_expr(first(callee, "obj"));
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL, {Json::string(a ? a->target_name : ""),
                    Json::integer(static_cast<int>(args.size()) + 1)}, n->span);
      } else if (kind == "method") {
        NodePtr callee = first(n, "callee");
        compile_expr(first(callee, "obj"));
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL_METHOD, {Json::string(a ? a->target_name : ""),
                           Json::integer(static_cast<int>(args.size()))}, n->span);
      } else if (kind == "builtin") {
        std::string name = a ? a->target_name : "";
        if (name.rfind("builtin::", 0) != 0) name = "builtin::" + name;
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL, {Json::string(name), Json::integer(args.size())}, n->span);
      } else if (kind == "fn" || kind == "extern_c") {
        std::string target = a ? a->target_name : "";
        if (kind == "extern_c") target = "extern::" + target;
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL, {Json::string(target), Json::integer(args.size())}, n->span);
      } else {
        compile_expr(first(n, "callee"));
        for (const auto& arg : args) compile_expr(arg);
        emit(CALL_VALUE, {Json::integer(args.size())}, n->span);
      }
      return;
    }
    if (k == "Path") {
      const Annotation* pa = ann(n);
      if (pa && pa->binding_kind == "enum_variant") {
        emit(MAKE_ENUM, {Json::string(pa->enum_type_name),
                         Json::integer(pa->variant_tag),
                         Json::integer(0)}, n->span);
      } else {
        auto segs = node_str_list(n, "segments");
        std::string joined;
        for (const auto& s2 : segs) {
          if (!joined.empty()) joined += "::";
          joined += s2;
        }
        push_const("fn", Json::string(joined));
      }
      return;
    }
    if (k == "StructLit") {
      const Annotation* a = ann(n);
      std::vector<std::string> order;
      if (a && !a->field_order.empty()) {
        std::string cur;
        for (char c : a->field_order) {
          if (c == ',') { order.push_back(cur); cur.clear(); }
          else cur += c;
        }
        if (!cur.empty()) order.push_back(cur);
      }
      std::map<std::string, NodePtr> by_name;
      for (const NodePtr& f : children(n, "fields"))
        by_name[node_str(f, "name")] = f;
      if (order.empty())
        for (const auto& kv : by_name) order.push_back(kv.first);
      for (const std::string& fname : order) {
        auto it = by_name.find(fname);
        if (it == by_name.end()) { unsupported("missing struct field " + fname);
                                   return; }
        compile_expr(first(it->second, "value"));
      }
      std::string type = module_path_ + "::" + type_name_of(first(n, "type_expr"));
      emit(MAKE_STRUCT, {Json::string(type), Json::integer(order.size())},
           n->span);
      return;
    }
    if (k == "FieldAccess") {
      const Annotation* a = ann(n);
      if (a && !a->error_field.empty()) {
        compile_expr(first(n, "obj"));
        emit(ERROR_FIELD, {Json::string(a->error_field)}, n->span);
        return;
      }
      int idx = a ? a->field_index : -1;
      if (idx < 0) { unsupported("unresolved field access"); return; }
      compile_expr(first(n, "obj"));
      emit(a && a->tuple_field ? TUPLE_GET : FIELD_GET,
           {Json::integer(idx)}, n->span);
      return;
    }
    if (k == "ArrayLit") {
      auto items = children(n, "items");
      for (const auto& item : items) compile_expr(item);
      emit(MAKE_ARRAY, {Json::integer(items.size())}, n->span);
      return;
    }
    if (k == "TupleLit") {
      auto items = children(n, "items");
      for (const auto& item : items) compile_expr(item);
      emit(MAKE_TUPLE, {Json::integer(items.size())}, n->span);
      return;
    }
    if (k == "AsyncExpr") {
      // 1:1 with larkin/codegen.py::_gen_AsyncExpr: spawn takes the
      // function name and an argument array.
      NodePtr operand = first(n, "operand");
      std::string name = a ? a->target_name : "";
      if (name.empty() || !operand || operand->kind != "Call") {
        unsupported("unresolved async task"); return;
      }
      push_const("str", Json::string(name));
      auto args = children(operand, "args");
      for (const auto& arg : args) compile_expr(arg);
      emit(MAKE_ARRAY, {Json::integer(static_cast<int>(args.size()))}, n->span);
      emit(CALL, {Json::string("builtin::_async_spawn"),
                  Json::integer(2)}, n->span);
      return;
    }
    if (k == "AwaitExpr") {
      compile_expr(first(n, "operand"));
      emit(CALL, {Json::string("builtin::_async_await"),
                  Json::integer(1)}, n->span);
      return;
    }
    if (k == "TogetherExpr") {
      auto shares = children(n, "shares");
      for (const auto& share : shares) compile_expr(share);
      emit(MAKE_TUPLE, {Json::integer(shares.size())}, n->span);
      return;
    }
    if (k == "Index") {
      compile_expr(first(n, "obj"));
      compile_expr(first(n, "index"));
      emit(INDEX, {}, n->span);
      return;
    }
    if (k == "Slice") {
      compile_expr(first(n, "obj"));
      int flags = 0;
      if (NodePtr s = first(n, "start")) { compile_expr(s); flags |= 1; }
      if (NodePtr e = first(n, "end")) { compile_expr(e); flags |= 2; }
      emit(SLICE, {Json::integer(flags)}, n->span);
      return;
    }
    if (k == "ContractAssert") {
      // 1:1 with larkin/codegen.py::_gen_ContractAssert (enforce/observe;
      // the "ignore" level is a compiler-wide switch on the Python side).
      NodePtr cond = first(n, "cond");
      compile_expr(cond);
      // Python's _emit_contract_check records condition.span on ASSERT.
      emit(ASSERT, {Json::string(node_str(n, "label"))}, cond->span);
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "Unwrap") {
      compile_expr(first(n, "operand"));
      emit(UNWRAP, {}, n->span);
      return;
    }
    if (k == "RangeExpr") {
      compile_expr(first(n, "start"));
      compile_expr(first(n, "end"));
      emit(MAKE_RANGE, {}, n->span);
      return;
    }
    if (k == "ShareExpr" || k == "MoveExpr") {
      compile_expr(first(n, k == "ShareExpr" ? "value" : "operand"));
      return;
    }
    if (k == "Unary") {
      std::string op = node_str(n, "op");
      // 1:1 with larkin/codegen.py::_gen_Unary: address-of and dereference
      // produce the ISA's managed-pointer opcodes (PtrVal semantics in the VM).
      NodePtr operand = first(n, "operand");
      if (op == "&" || op == "&mut") {
        if (operand && operand->kind == "Var") {
          const Annotation* t = ann(operand);
          if (t && t->binding_kind == "global")
            emit(ADDR_GLOBAL, {Json::string(t->global_name)}, n->span);
          else
            emit(ADDR_LOCAL, {Json::integer(lookup(node_str(operand, "name")))},
                 n->span);
          return;
        }
        if (operand && operand->kind == "FieldAccess") {
          const Annotation* t = ann(operand);
          int idx = t ? t->field_index : -1;
          if (idx < 0) { unsupported("address of unresolved field"); return; }
          compile_expr(first(operand, "obj"));
          emit(ADDR_FIELD, {Json::integer(idx)}, n->span);
          return;
        }
        unsupported("address-of target");
        return;
      }
      if (op == "*") {
        compile_expr(operand);
        emit(LOAD_PTR, {}, n->span);
        return;
      }
      bool is_long = a && a->type_name == "Long";
      auto& table = is_long ? long_unary_ops() : unary_ops();
      auto it = table.find(op);
      if (it == table.end()) { unsupported("unary " + op); return; }
      compile_expr(first(n, "operand"));
      emit(it->second, {}, n->span);
      return;
    }
    if (k == "Binary") {
      std::string op = node_str(n, "op");
      if (op == "&&" || op == "and" || op == "||" || op == "or") {
        bool is_and = op == "&&" || op == "and";
        compile_expr(first(n, "left"));
        int jump = emit_jump(is_and ? JUMP_IF_FALSE : JUMP_IF_TRUE);
        compile_expr(first(n, "right"));
        int end = emit_jump(JUMP);
        patch(jump);
        push_const("bool", Json::boolean(!is_and));
        patch(end);
        return;
      }
      bool is_long = a && a->type_name == "Long";
      int opcode = -1;
      if (is_long) {
        auto it = long_binary_ops().find(op);
        if (it != long_binary_ops().end()) opcode = it->second;
      }
      if (opcode < 0) {
        auto it = binary_ops().find(op);
        if (it != binary_ops().end()) opcode = it->second;
      }
      if (opcode < 0) { unsupported("binary " + op); return; }
      compile_expr(first(n, "left"));
      compile_expr(first(n, "right"));
      emit(opcode, {}, n->span);
      return;
    }
    if (k == "TypeTest") {
      if (!a || a->test_desc.empty()) { unsupported("codegen for TypeTest [a=" +
          std::string(a ? a->test_desc : "NOANN") + "]"); return; }
      bool ok = false;
      Json desc = parse_json(a->test_desc, ok);
      if (!ok) { unsupported("codegen for TypeTest"); return; }
      compile_expr(first(n, "value"));
      emit(TYPE_IS, {desc}, n->span);
      if (node_bool(n, "negated")) emit(NOT, {}, n->span);
      return;
    }
    if (k == "Cast") {
      if (node_bool(n, "safe")) {
        if (!a || a->test_desc.empty()) { unsupported("safe cast"); return; }
        bool ok = false;
        Json desc = parse_json(a->test_desc, ok);
        if (!ok) { unsupported("safe cast"); return; }
        compile_expr(first(n, "value"));
        emit(SAFE_CAST, {desc}, n->span);
        return;
      }
      int code = a ? cast_code(a->cast_kind) : -1;
      if (code < 0) { unsupported("cast " + (a ? a->cast_kind : "")); return; }
      compile_expr(first(n, "value"));
      emit(CAST, {Json::integer(code)}, n->span);
      return;
    }
    if (k == "Assign") {
      compile_assign(n);
      return;
    }
    if (k == "Block") { compile_block(n, true); return; }
    if (k == "IfExpr") {
      compile_expr(first(n, "cond"));
      int else_jump = emit_jump(JUMP_IF_FALSE);
      // Phase 6: `[condition] statement` stores a *statement* node in `then`,
      // not a Block. Compiling it as a block silently dropped the statement.
      NodePtr then = first(n, "then");
      if (then && then->kind == "Block") compile_block(then, true);
      else compile_expr(then);
      int end_jump = emit_jump(JUMP);
      patch(else_jump);
      NodePtr else_ = first(n, "else_");
      if (!else_) emit(NIL, {}, n->span);
      else if (else_->kind == "IfExpr") compile_expr(else_);
      else if (else_->kind == "Block") compile_block(else_, true);
      else compile_expr(else_);
      patch(end_jump);
      return;
    }
    if (k == "WhileExpr") {
      int start = static_cast<int>(code_.size());
      compile_expr(first(n, "cond"));
      int exit_jump = emit_jump(JUMP_IF_FALSE);
      LoopInfo loop;
      loop.continue_jump = start;
      loops_.push_back(loop);
      scopes_.emplace_back();
      compile_block(first(n, "body"), true);
      scopes_.pop_back();
      emit(POP, {}, n->span);
      emit(JUMP, {Json::integer(start)}, n->span);
      patch(exit_jump);
      // break_jumps live on the vector's LoopInfo (BreakExpr writes there).
      std::vector<int> breaks = loops_.back().break_jumps;
      loops_.pop_back();
      emit(NIL, {}, n->span);
      for (int j : breaks) patch_to(j, static_cast<int>(code_.size()) - 1);
      return;
    }
    if (k == "ForExpr") { compile_for(n); return; }
    if (k == "ReturnExpr") {
      if (NodePtr v = first(n, "value")) compile_expr(v);
      else emit(NIL, {}, n->span);
      emit(RETURN, {}, n->span);
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "BreakExpr") {
      if (!loops_.empty()) loops_.back().break_jumps.push_back(emit_jump(JUMP));
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "ContinueExpr") {
      if (!loops_.empty()) {
        LoopInfo& li = loops_.back();
        if (li.continue_jump >= 0)
          emit(JUMP, {Json::integer(li.continue_jump)}, n->span);
        else li.continue_jumps.push_back(emit_jump(JUMP));
      }
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "BelieveExpr") {
      // Beliefs are compile-time only; they produce no runtime code, but
      // rewrite structurally identical expressions to the believed value.
      const NodeValue* bl = node_field(n, "beliefs");
      if (bl && bl->kind == NodeValue::Kind::List)
        for (const auto& x : bl->list)
          if (x.kind == NodeValue::Kind::Node && x.node)
            beliefs_.emplace_back(first(x.node, "lhs"), first(x.node, "rhs"));
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "RaiseExpr") {
      compile_expr(first(n, "error"));
      emit(55 /*RAISE*/, {}, n->span);
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "LoopExpr") {
      int start = static_cast<int>(code_.size());
      LoopInfo loop;
      loop.continue_jump = start;
      loops_.push_back(loop);
      compile_expr(first(n, "body"));
      emit(POP, {}, n->span);
      emit(JUMP, {Json::integer(start)}, n->span);
      std::vector<int> breaks = loops_.back().break_jumps;
      loops_.pop_back();
      emit(NIL, {}, n->span);
      for (int j : breaks)
        patch_to(j, static_cast<int>(code_.size()) - 1);
      return;
    }
    if (k == "DeferStmt") {
      // 1:1 with larkin/codegen.py::_gen_DeferStmt (lowered by _lower_defers).
      emit(NIL, {}, n->span);
      return;
    }
    if (k == "SuperExpr") {
      int slot = lookup("self");
      if (slot < 0) { unsupported("codegen for SuperExpr"); return; }
      emit(LOAD_LOCAL, {Json::integer(slot)}, n->span);
      return;
    }
    if (k == "DoWhileExpr") {
      LoopInfo loop;  // continue_jump stays -1 until the condition label
      loops_.push_back(loop);
      int body_start = static_cast<int>(code_.size());
      scopes_.emplace_back();
      compile_block(first(n, "body"), true);
      scopes_.pop_back();
      emit(POP, {}, n->span);
      int cond_label = static_cast<int>(code_.size());
      for (int j : loops_.back().continue_jumps) patch_to(j, cond_label);
      compile_expr(first(n, "cond"));
      int exit_jump = emit_jump(node_bool(n, "until") ? JUMP_IF_TRUE
                                                     : JUMP_IF_FALSE);
      emit(JUMP, {Json::integer(body_start)}, n->span);
      patch(exit_jump);
      std::vector<int> breaks = loops_.back().break_jumps;
      loops_.pop_back();
      emit(NIL, {}, n->span);
      for (int j : breaks) patch_to(j, static_cast<int>(code_.size()) - 1);
      return;
    }
    if (k == "LambdaExpr") {
      // 1:1 with larkin/codegen.py::_gen_LambdaExpr: lift the body into a
      // synthetic function whose leading params are the ordered captures,
      // then emit MAKE_CLOSURE with those values on the stack.
      const Annotation* la = ann(n);
      std::string name = la ? la->lambda_name : "";
      if (name.empty()) { unsupported("codegen for LambdaExpr"); return; }
      std::vector<std::string> caps;
      std::string cur;
      for (char c : la->lambda_captures) {
        if (c == ',') { if (!cur.empty()) caps.push_back(cur); cur.clear(); }
        else cur += c;
      }
      if (!cur.empty()) caps.push_back(cur);
      std::vector<NodePtr> params;
      for (const auto& c : caps)
        params.push_back(make_node("Param", n->span,
                                  {{"name", NodeValue::str(c)}}));
      for (const NodePtr& p : children(n, "params")) params.push_back(p);
      NodePtr synthetic = make_node("FnDecl", n->span,
          {{"name", NodeValue::str(name)},
           {"params", NodeValue::nodes(params)},
           {"body", NodeValue::nd(first(n, "body"))},
           {"ret", NodeValue::nd(first(n, "ret"))},
           {"exported", NodeValue::boolean(false)},
           {"bounds", NodeValue::values({})},
           {"pre", NodeValue::values({})}, {"post", NodeValue::values({})}});
      FunctionCompiler fc(synthetic, name, module_path_, check_, out_);
      out_.functions.push_back(fc.compile());
      for (const auto& c : caps)
        emit(LOAD_LOCAL, {Json::integer(lookup(c))}, n->span);
      emit(MAKE_CLOSURE, {Json::string(name),
                          Json::integer(static_cast<int>(caps.size()))}, n->span);
      return;
    }
    if (k == "TryExpr") {
      // 1:1 with larkin/codegen.py::_gen_TryExpr: normal body -> handler
      // dispatch -> finally (or RAISE) -> result load, plus handler ranges.
      NodePtr fin = first(n, "finally_body");
      auto hs = children(n, "handlers");
      int entry_depth = 0;
      int result_slot = new_temp();
      int body_start = static_cast<int>(code_.size());
      compile_block(first(n, "body"), false);
      emit(STORE_LOCAL, {Json::integer(result_slot)}, n->span);
      int body_end = static_cast<int>(code_.size());
      std::vector<int> normal_jumps{emit_jump(JUMP)};

      int dispatch_start = static_cast<int>(code_.size());
      std::vector<int> fail_jumps;
      for (const NodePtr& h : hs) {
        NodePtr pat = first(h, "pattern");
        if (!pat) continue;
        std::string kind = node_str(pat, "kind");
        if (!kind.empty()) {
          emit(DUP, {}, pat->span);
          emit(ERROR_KIND, {}, pat->span);
          push_const("str", Json::string(kind));
          emit(EQ, {}, pat->span);
          fail_jumps.push_back(emit_jump(JUMP_IF_FALSE));
        }
        NodePtr code = first(pat, "code");
        if (code) {
          emit(DUP, {}, pat->span);
          emit(ERROR_CODE, {}, pat->span);
          const std::string& ck = code->kind;
          std::string tag = ck == "IntLit" ? "int" :
                            ck == "StrLit" ? "str" : "nil";
          push_const(tag, tag == "nil" ? Json::null() : literal_value(code));
          emit(EQ, {}, pat->span);
          fail_jumps.push_back(emit_jump(JUMP_IF_FALSE));
        }
        std::string name = node_str(pat, "name");
        if (!name.empty()) emit(STORE_LOCAL, {Json::integer(declare(name))},
                                pat->span);
        else emit(POP, {}, pat->span);
        compile_block(first(h, "body"), false);
        emit(STORE_LOCAL, {Json::integer(result_slot)}, h->span);
        normal_jumps.push_back(emit_jump(JUMP));
        int target = static_cast<int>(code_.size());
        for (int j : fail_jumps) patch_to(j, target);
        fail_jumps.clear();
      }
      int error_slot = -1, raise_jump = -1;
      if (fin) {
        error_slot = new_temp();
        emit(STORE_LOCAL, {Json::integer(error_slot)}, n->span);
        raise_jump = emit_jump(JUMP);
      } else {
        emit(RAISE, {}, n->span);
      }
      int dispatch_end = static_cast<int>(code_.size());

      int finally_normal = static_cast<int>(code_.size());
      if (fin) {
        compile_block(fin, false);
        emit(POP, {}, fin->span);
      }
      emit(LOAD_LOCAL, {Json::integer(result_slot)}, n->span);
      if (fin) current_span_ = finally_body_first_span(fin);
      int end_jump = emit_jump(JUMP);

      int finally_raise = -1;
      if (fin) {
        finally_raise = static_cast<int>(code_.size());
        compile_block(fin, false);
        emit(POP, {}, fin->span);
        emit(LOAD_LOCAL, {Json::integer(error_slot)}, n->span);
        emit(RAISE, {}, n->span);
        patch_to(raise_jump, finally_raise);
        handlers_.push_back({body_start, body_end, dispatch_start, entry_depth});
        handlers_.push_back({dispatch_start, dispatch_end, finally_raise,
                             entry_depth});
      } else {
        handlers_.push_back({body_start, body_end, dispatch_start, entry_depth});
      }
      int end = static_cast<int>(code_.size());
      for (int j : normal_jumps) patch_to(j, finally_normal);
      patch_to(end_jump, end);
      return;
    }
    if (k == "MatchExpr") {
      compile_expr(first(n, "subject"));
      int slot = new_temp();
      emit(STORE_LOCAL, {Json::integer(slot)}, n->span);
      std::vector<int> end_jumps, arm_fail_jumps;
      for (const NodePtr& arm : children(n, "arms")) {
        for (int j : arm_fail_jumps) patch_to(j, static_cast<int>(code_.size()));
        arm_fail_jumps.clear();
        pattern_fail_jumps_ = &arm_fail_jumps;
        scopes_.emplace_back();
        test_pattern(first(arm, "pattern"), slot);
        if (NodePtr g = first(arm, "guard")) {
          compile_expr(g);
          arm_fail_jumps.push_back(emit_jump(JUMP_IF_FALSE));
        }
        compile_expr(first(arm, "body"));
        end_jumps.push_back(emit_jump(JUMP));
        scopes_.pop_back();
        pattern_fail_jumps_ = nullptr;
      }
      for (int j : arm_fail_jumps) patch_to(j, static_cast<int>(code_.size()));
      emit(NIL, {}, n->span);
      int end = static_cast<int>(code_.size());
      for (int j : end_jumps) patch_to(j, end);
      return;
    }
    if (k == "GuardStmt") { compile_guard(n); return; }
    unsupported("codegen for " + k);
  }

  int enum_tag_of(const NodePtr& p) {
    std::string key = node_str(p, "qualifier");
    if (!key.empty()) key += "::";
    key += node_str(p, "name");
    auto it = check_.enum_variant_tags.find(key);
    if (it != check_.enum_variant_tags.end()) return it->second;
    return 0;
  }

  // 1:1 with larkin/codegen.py::_test_pattern (stack-neutral tests).
  void test_pattern(const NodePtr& p, int slot) {
    if (!p) return;
    const std::string& k = p->kind;
    auto fail = [&]() {
      if (pattern_fail_jumps_)
        pattern_fail_jumps_->push_back(emit_jump(JUMP_IF_FALSE));
    };
    if (k == "WildcardPat") return;
    if (k == "BindingPat") {
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      int binding = declare(node_str(p, "name"));
      emit(STORE_LOCAL, {Json::integer(binding)}, p->span);
      return;
    }
    if (k == "NilPat") {
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      push_const("nil", Json::null());
      emit(EQ, {}, p->span);
      fail();
      return;
    }
    if (k == "LitPat") {
      // Python uses push_const (not compile_expr) so the inherited
      // current_span_ — the last compiled expression — stays unchanged.
      NodePtr lit = first(p, "lit");
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      if (lit) {
        const std::string& lk = lit->kind;
        std::string tag = lk == "IntLit" ? "int" :
                          lk == "FloatLit" ? "float" :
                          lk == "StrLit" ? "str" :
                          lk == "CharLit" ? "char" :
                          lk == "BoolLit" ? "bool" : "nil";
        push_const(tag, tag == "nil" ? Json::null() : literal_value(lit));
      } else push_const("nil", Json::null());
      emit(EQ, {}, p->span);
      fail();
      return;
    }
    if (k == "RangePat") {
      const NodeValue* lo = node_field(p, "lo");
      const NodeValue* hi = node_field(p, "hi");
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      push_const("int", Json::integer(lo && lo->kind == NodeValue::Kind::Int
                                      ? lo->i : 0));
      emit(GE, {}, p->span);
      fail();
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      push_const("int", Json::integer(hi && hi->kind == NodeValue::Kind::Int
                                      ? hi->i : 0));
      emit(LE, {}, p->span);
      fail();
      return;
    }
    if (k == "TuplePat") {
      int idx = 0;
      for (const NodePtr& item : children(p, "items")) {
        emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
        emit(TUPLE_GET, {Json::integer(idx++)}, p->span);
        int item_slot = new_temp();
        emit(STORE_LOCAL, {Json::integer(item_slot)}, p->span);
        test_pattern(item, item_slot);
      }
      return;
    }
    if (k == "EnumPat") {
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      emit(ENUM_TAG, {}, p->span);
      push_const("int", Json::integer(enum_tag_of(p)));
      emit(EQ, {}, p->span);
      fail();
      int idx = 0;
      for (const NodePtr& item : children(p, "payload")) {
        emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
        emit(ENUM_GET, {Json::integer(idx++)}, p->span);
        int item_slot = new_temp();
        emit(STORE_LOCAL, {Json::integer(item_slot)}, p->span);
        test_pattern(item, item_slot);
      }
      return;
    }
    unsupported("codegen for pattern " + k);
  }

  static Json literal_value(const NodePtr& n) {
    const NodeValue* v = node_field(n, "value");
    if (!v) return Json::integer(0);
    if (v->kind == NodeValue::Kind::RawNumber) return Json::raw_number(v->s);
    if (v->kind == NodeValue::Kind::Int) return Json::integer(v->i);
    if (v->kind == NodeValue::Kind::Float) return Json::floating(v->f);
    if (v->kind == NodeValue::Kind::Str) return Json::string(v->s);
    return Json::integer(0);
  }

  // 1:1 with larkin/codegen.py::_bind_destructure_pattern.
  void bind_destructure_pattern(const NodePtr& p, int slot, const Span& span) {
    if (!p) return;
    if (p->kind == "BindingPat") {
      std::string name = node_str(p, "name");
      if (name == "_" || name.empty()) return;
      emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
      int target = declare(name);
      emit(STORE_LOCAL, {Json::integer(target)}, p->span);
      return;
    }
    if (p->kind == "WildcardPat" || p->kind == "NilPat") return;
    if (p->kind == "TuplePat") {
      auto items = children(p, "items");
      for (size_t i = 0; i < items.size(); ++i) {
        emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
        emit(TUPLE_GET, {Json::integer(static_cast<int>(i))}, p->span);
        int temp = new_temp();
        emit(STORE_LOCAL, {Json::integer(temp)}, p->span);
        bind_destructure_pattern(items[i], temp, p->span);
      }
      return;
    }
    if (p->kind == "StructPat") {
      auto fields = children(p, "fields");
      for (size_t i = 0; i < fields.size(); ++i) {
        emit(LOAD_LOCAL, {Json::integer(slot)}, p->span);
        emit(FIELD_GET, {Json::integer(static_cast<int>(i))}, p->span);
        int temp = new_temp();
        emit(STORE_LOCAL, {Json::integer(temp)}, p->span);
        bind_destructure_pattern(first(fields[i], "pattern"), temp, p->span);
      }
      return;
    }
    unsupported("destructuring pattern " + p->kind);
  }

  void compile_destructure(const NodePtr& n) {
    if (NodePtr init = first(n, "init")) compile_expr(init);
    else emit(NIL, {}, n->span);
    int root = new_temp();
    emit(STORE_LOCAL, {Json::integer(root)}, n->span);
    bind_destructure_pattern(first(n, "pattern"), root, n->span);
  }

  // 1:1 with larkin/codegen.py::compile_guard.
  void compile_guard(const NodePtr& n) {
    compile_expr(first(n, "cond"));
    int else_jump = emit_jump(JUMP_IF_FALSE);
    int end_jump = emit_jump(JUMP);
    patch(else_jump);
    NodePtr else_ = first(n, "else_");
    if (else_ && else_->kind == "Block") compile_block(else_, true);
    else compile_expr(else_);
    emit(POP, {}, else_ ? else_->span : n->span);
    patch(end_jump);
  }

  void compile_let(const NodePtr& n) {
    if (NodePtr init = first(n, "init")) compile_expr(init);
    else emit(NIL, {}, n->span);
    int slot = declare(node_str(n, "name"));
    emit(STORE_LOCAL, {Json::integer(slot)}, n->span);
  }

  static Span finally_body_first_span(const NodePtr& fin) {
    // Python's compile_expr sets _current_span = node.span for every
    // sub-expression, so after compile_block(finally_body) returns it holds
    // the deepest last sub-expression of the body's last item (e.g. the
    // `self.handle` argument of the deferred call).
    NodePtr n = fin;
    if (!n) return Span{};
    for (int guard = 0; guard < 32; ++guard) {
      NodePtr last;
      for (const auto& f : n->fields) {
        if (f.second.kind == NodeValue::Kind::Node && f.second.node)
          last = f.second.node;
        else if (f.second.kind == NodeValue::Kind::List)
          for (const auto& it : f.second.list)
            if (it.kind == NodeValue::Kind::Node && it.node) last = it.node;
      }
      if (!last) break;
      n = last;
    }
    return n->span;
  }

  void compile_block(const NodePtr& block, bool scoped) {
    if (!block) return;
    if (scoped) scopes_.emplace_back();
    std::vector<NodePtr> items = children(block, "items");
    // 1:1 with larkin/codegen.py::_lower_defers: a defer wraps the rest of
    // the block in a nested try/finally (LIFO exit semantics, no runtime
    // defer stack). Reusing the original node pointers keeps checker
    // annotations valid for the synthesised try body.
    for (size_t i = 0; i < items.size(); ++i) {
      if (items[i]->kind != "DeferStmt") continue;
      NodePtr fin = first(items[i], "body");
      std::vector<NodePtr> rest(items.begin() + static_cast<long>(i) + 1,
                                items.end());
      NodePtr inner = make_node("Block", fin ? fin->span : block->span,
                                {{"items", NodeValue::nodes(rest)}});
      NodePtr tr = make_node("TryExpr", items[i]->span,
          {{"body", NodeValue::nd(inner)},
           {"handlers", NodeValue::nodes({})},
           {"finally_body", NodeValue::nd(fin)}});
      items.erase(items.begin() + static_cast<long>(i) + 1, items.end());
      items[i] = tr;
      break;
    }
    for (size_t i = 0; i + 1 < items.size(); ++i) {
      const NodePtr& item = items[i];
      if (item->kind == "LetStmt") compile_let(item);
      else if (item->kind == "DestructureStmt") compile_destructure(item);
      else if (item->kind == "GuardStmt") compile_guard(item);
      else {
        compile_expr(item);
        emit(POP, {}, item->span);
      }
    }
    if (items.empty()) {
      emit(NIL, {}, block->span);
    } else {
      const NodePtr& last = items.back();
      if (last->kind == "LetStmt") {
        compile_let(last);
        emit(NIL, {}, last->span);
      } else if (last->kind == "DestructureStmt") {
        compile_destructure(last);
        emit(NIL, {}, last->span);
      } else if (last->kind == "GuardStmt") {
        compile_guard(last);
        emit(NIL, {}, last->span);
      } else {
        compile_expr(last);
      }
    }
    if (scoped) scopes_.pop_back();
  }

  void compile_assign(const NodePtr& n) {
    NodePtr target = first(n, "target");
    NodePtr value = first(n, "value");
    std::string op = node_str(n, "op");
    if (op == "=") {
      if (target && target->kind == "Var") {
        compile_expr(value);
        emit(DUP, {}, n->span);
        const Annotation* a = ann(target);
        if (a && a->binding_kind == "global")
          emit(GLOBAL_SET, {Json::string(a->global_name)}, n->span);
        else {
          int slot = lookup(node_str(target, "name"));
          emit(STORE_LOCAL, {Json::integer(slot)}, n->span);
        }
      } else if (target && target->kind == "Unary" &&
                 node_str(target, "op") == "*") {
        // 1:1 with _assign_value's pointer lvalue: spill the address and the
        // value to temporaries, STORE_PTR, then leave the value on the stack.
        int temp = new_temp();
        compile_expr(first(target, "operand"));
        int ptr = new_temp();
        emit(STORE_LOCAL, {Json::integer(ptr)}, n->span);
        compile_expr(value);
        emit(STORE_LOCAL, {Json::integer(temp)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(ptr)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
        emit(STORE_PTR, {}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
      } else if (target && target->kind == "Index") {
        int temp = new_temp();
        compile_expr(first(target, "obj"));
        int obj = new_temp();
        emit(STORE_LOCAL, {Json::integer(obj)}, n->span);
        compile_expr(first(target, "index"));
        int idx = new_temp();
        emit(STORE_LOCAL, {Json::integer(idx)}, n->span);
        compile_expr(value);
        emit(STORE_LOCAL, {Json::integer(temp)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(obj)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(idx)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
        emit(INDEX_SET, {}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
      } else if (target && target->kind == "FieldAccess") {
        const Annotation* a = ann(target);
        int idx = a ? a->field_index : -1;
        if (idx < 0 || (a && a->tuple_field)) {
          unsupported("assignment target"); return;
        }
        int temp = new_temp();
        compile_expr(first(target, "obj"));
        int obj = new_temp();
        emit(STORE_LOCAL, {Json::integer(obj)}, n->span);
        compile_expr(value);
        emit(STORE_LOCAL, {Json::integer(temp)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(obj)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
        emit(FIELD_SET, {Json::integer(idx)}, n->span);
        emit(LOAD_LOCAL, {Json::integer(temp)}, n->span);
      } else unsupported("assignment target");
      return;
    }
    // compound assignment
    std::string bare = op.substr(0, op.size() - 1);
    auto it = binary_ops().find(bare);
    if (it == binary_ops().end()) { unsupported("compound " + op); return; }
    if (target && target->kind == "Var") {
      int slot = lookup(node_str(target, "name"));
      emit(LOAD_LOCAL, {Json::integer(slot)}, n->span);
      compile_expr(value);
      emit(it->second, {}, n->span);
      emit(DUP, {}, n->span);
      emit(STORE_LOCAL, {Json::integer(slot)}, n->span);
    } else unsupported("compound target");
  }

  void compile_for(const NodePtr& n) {
    compile_expr(first(n, "iterable"));
    emit(ITER_NEW, {}, n->span);
    int iter = new_temp();
    emit(STORE_LOCAL, {Json::integer(iter)}, n->span);
    int start = static_cast<int>(code_.size());
    emit(LOAD_LOCAL, {Json::integer(iter)}, n->span);
    int iter_next = static_cast<int>(code_.size());
    emit(ITER_NEXT, {Json::integer(-1)}, n->span);
    emit(SWAP, {}, n->span);
    emit(POP, {}, n->span);
    scopes_.emplace_back();
    if (NodePtr pat = first(n, "pattern")) {
      int root = new_temp();
      emit(STORE_LOCAL, {Json::integer(root)}, n->span);
      bind_destructure_pattern(pat, root, n->span);
    } else {
      int slot = declare(node_str(n, "name"));
      emit(STORE_LOCAL, {Json::integer(slot)}, n->span);
    }
    LoopInfo loop;
    loop.continue_jump = start;
    loops_.push_back(loop);
    compile_block(first(n, "body"), false);
    std::vector<int> breaks = loops_.back().break_jumps;
    loops_.pop_back();
    scopes_.pop_back();
    emit(POP, {}, n->span);
    emit(JUMP, {Json::integer(start)}, n->span);
    patch_to(iter_next, static_cast<int>(code_.size()));
    emit(NIL, {}, n->span);
    for (int j : breaks) patch_to(j, static_cast<int>(code_.size()) - 1);
  }
};

}  // namespace

UnitResult compile_unit(const NodePtr& module, const std::string& module_path,
                        const CheckResult& check) {
  UnitResult out;
  if (!check.unsupported.empty()) {
    out.unsupported = check.unsupported;
    return out;
  }
  for (const NodePtr& decl : node_list(module, "decls")) {
    if (decl->kind == "ClassDecl" || decl->kind == "ImplDecl" ||
        decl->kind == "TraitDecl") {
      // 1:1 with larkin/codegen.py::ModuleCompiler.compile: lift each method
      // into its own bytecode function named module::Class::method (or the
      // fallback name derived from the impl's type).
      std::string owner;
      if (decl->kind == "ClassDecl") owner = node_str(decl, "name");
      else if (decl->kind == "ImplDecl") {
        owner = node_str(first(decl, "type"), "name");
        if (owner.empty()) owner = node_str(decl, "type_name");
        auto quals = node_str_list(first(decl, "type"), "qualifier");
        if (!quals.empty()) {
          std::string full;
          for (const auto& q : quals) {
            if (!full.empty()) full += "::";
            full += q;
          }
          owner = full + "::" + owner;
        }
      } else owner = node_str(decl, "name");
      for (const NodePtr& m : node_list(decl, "methods")) {
        if (!node_field(m, "body")) continue;
        std::string name = module_path + "::" + owner + "::"
                           + node_str(m, "name");
        FunctionCompiler fc(m, name, module_path, check, out);
        out.functions.push_back(fc.compile());
        if (!out.unsupported.empty()) {
          out.functions.clear();
          return out;
        }
      }
      continue;
    }
    if (decl->kind == "EnumDecl" || decl->kind == "StructDecl" ||
        decl->kind == "TypeAliasDecl" || decl->kind == "ImportDecl" ||
        decl->kind == "TeamDecl") {
      // Python emits no functions for these declarations.
      continue;
    }
    if (decl->kind == "FnDecl") {
      if (!node_field(decl, "body")) continue;
      std::string name = module_path + "::" + node_str(decl, "name");
      FunctionCompiler fc(decl, name, module_path, check, out);
      out.functions.push_back(fc.compile());
      if (!out.unsupported.empty()) {
        out.functions.clear();
        return out;
      }
    } else if (decl->kind == "GlobalDecl") {
      NodePtr init = first(decl, "init");
      if (!init) continue;
      auto it = check.globals.find(module_path + "::" + node_str(decl, "name"));
      if (it == check.globals.end()) continue;
      NodePtr block = make_node("Block", decl->span,
                                {{"items", NodeValue::nodes({init})}});
      NodePtr synthetic = make_node("FnDecl", decl->span,
          {{"name", NodeValue::str(it->second.thunk)},
           {"params", NodeValue::values({})},
           {"body", NodeValue::nd(block)},
           {"exported", NodeValue::boolean(false)},
           {"bounds", NodeValue::values({})},
           {"pre", NodeValue::values({})}, {"post", NodeValue::values({})}});
      FunctionCompiler fc(synthetic, it->second.thunk, module_path, check, out);
      fc.set_thunk(true);
      out.functions.push_back(fc.compile());
      if (!out.unsupported.empty()) {
        out.functions.clear();
        return out;
      }
    }
  }
  return out;
}

}  // namespace larkin

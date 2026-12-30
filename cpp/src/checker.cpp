// C++ semantic-annotation subset — Phase 2 of the 0.3.1 line.
// Mirrors the checker→codegen annotation contract documented in
// docs/ARCHITECTURE.md §3 (binding_kind, call_kind, type, cast_kind).
#include "larkin/checker.hpp"
#include "larkin/imports.hpp"

#include <algorithm>
#include <set>

namespace larkin {

const NodeValue* node_field(const NodePtr& node, const std::string& key) {
  if (!node) return nullptr;
  for (const auto& f : node->fields)
    if (f.first == key) return &f.second;
  for (const auto& e : node->extras)
    if (e.first == key) return &e.second;
  return nullptr;
}

std::string node_str(const NodePtr& node, const std::string& key) {
  const NodeValue* v = node_field(node, key);
  return (v && v->kind == NodeValue::Kind::Str) ? v->s : std::string();
}

bool node_bool(const NodePtr& node, const std::string& key, bool fallback) {
  const NodeValue* v = node_field(node, key);
  return (v && v->kind == NodeValue::Kind::Bool) ? v->b : fallback;
}

std::vector<NodePtr> node_list(const NodePtr& node, const std::string& key) {
  std::vector<NodePtr> out;
  const NodeValue* v = node_field(node, key);
  if (!v || v->kind != NodeValue::Kind::List) return out;
  for (const auto& item : v->list)
    if (item.kind == NodeValue::Kind::Node && item.node) out.push_back(item.node);
  return out;
}

std::vector<std::string> node_str_list(const NodePtr& node,
                                      const std::string& key) {
  std::vector<std::string> out;
  const NodeValue* v = node_field(node, key);
  if (!v || v->kind != NodeValue::Kind::List) return out;
  for (const auto& item : v->list)
    if (item.kind == NodeValue::Kind::Str) out.push_back(item.s);
  return out;
}

NodePtr first_node_ptr(const NodePtr& n, const std::string& key) {
  const NodeValue* v = node_field(n, key);
  return (v && v->kind == NodeValue::Kind::Node) ? v->node : NodePtr();
}

// 1:1 with larkin/typesys.py::mangle_type (subset used by call sites).
std::string mangle_type(const NodePtr& t) {
  if (!t) return "";
  std::string kind = t->kind;
  if (kind == "TypeName") {
    std::string name = node_str(t, "name");
    const NodeValue* args = node_field(t, "args");
    std::string out = name;
    if (args && args->kind == NodeValue::Kind::List && !args->list.empty()) {
      out += "_";
      bool first = true;
      for (const auto& a : args->list) {
        if (a.kind != NodeValue::Kind::Node) continue;
        if (!first) out += "_";
        out += mangle_type(a.node);
        first = false;
      }
    }
    return out;
  }
  if (kind == "TypeArray") return "Arr" + mangle_type(first_node_ptr(t, "elem"));
  if (kind == "TypeOptional") return "Opt" + mangle_type(first_node_ptr(t, "inner"));
  if (kind == "TypePtr") return "Ptr" + mangle_type(first_node_ptr(t, "inner"));
  if (kind == "TypeTuple") {
    std::string out = "Tup";
    const NodeValue* items = node_field(t, "items");
    if (items && items->kind == NodeValue::Kind::List)
      for (const auto& a : items->list)
        if (a.kind == NodeValue::Kind::Node) out += "_" + mangle_type(a.node);
    return out;
  }
  return "";
}

const Annotation* annotation(const AnnotationMap& map, const NodePtr& node) {
  auto it = map.find(node.get());
  return it == map.end() ? nullptr : &it->second;
}

namespace {
const std::set<std::string>& builtins() {
  static const std::set<std::string> names = {
      "CustomError", "__with_enter", "__with_exit", "_argv", "_ast_diagnostics",
      "_ast_dump", "_ast_format", "_ast_symbols", "_ast_tokens", "_ast_validate",
      "_async_all", "_async_await", "_async_await_timeout", "_async_cancel",
      "_async_count", "_async_pending", "_async_poll", "_async_race",
      "_async_run", "_async_sleep", "_async_spawn", "_async_state",
      "_async_stats", "_atomic_add", "_atomic_load", "_atomic_new",
      "_atomic_store", "_base64_decode", "_base64_encode", "_channel_close",
      "_channel_new", "_channel_recv", "_channel_send", "_channel_size",
      "_channel_try_recv", "_chdir", "_cwd", "_env", "_exit", "_fs_close",
      "_fs_exists", "_fs_listdir", "_fs_mkdir", "_fs_open", "_fs_read",
      "_fs_readline", "_fs_remove", "_fs_write", "_hash_crc32", "_hash_md5",
      "_hash_sha1", "_hash_sha256", "_http", "_http_bytes", "_http_timeout",
      "_isyu_capture", "_isyu_capture_code", "_isyu_run", "_isyu_run_code",
      "_json_array_get", "_json_array_len", "_json_get", "_json_parse",
      "_json_stringify", "_mutex_lock", "_mutex_new", "_mutex_try_lock",
      "_mutex_unlock", "_net_accept", "_net_available", "_net_close",
      "_net_connect", "_net_listen", "_net_local", "_net_peer", "_net_port",
      "_net_recv", "_net_recv_b64", "_net_resolve", "_net_send",
      "_net_send_b64", "_net_settimeout", "_net_try_accept", "_net_udp_listen",
      "_net_udp_recv", "_net_udp_recv_b64", "_net_udp_send",
      "_net_udp_send_b64", "_path_abspath", "_path_basename", "_path_dirname",
      "_path_exists", "_path_extname", "_path_join", "_path_normpath",
      "_py_call", "_py_call_value", "_py_eval", "_py_exec", "_py_getattr",
      "_osdev_arch", "_osdev_boot", "_osdev_exceptions_init", "_osdev_fb_init",
      "_osdev_fb_put", "_osdev_halt", "_osdev_mmio_read", "_osdev_mmio_write",
      "_osdev_mmu_init", "_osdev_panic", "_osdev_pmm_alloc",
      "_osdev_uart_init", "_osdev_uart_putc", "_osdev_vmm_map",
      "_py_import", "_py_is_none", "_py_setattr", "_py_to_bool",
      "_py_to_float", "_py_to_int", "_py_to_str", "_py_type", "_random_choice",
      "_random_float", "_random_int", "_random_seed", "_random_shuffle",
      "_sched_block", "_sched_close", "_sched_create", "_sched_current",
      "_sched_finish", "_sched_grant", "_sched_priority", "_sched_quantum",
      "_sched_run", "_sched_set_priority", "_sched_spawn", "_sched_state",
      "_sched_stats", "_sched_task_stats", "_sched_tick", "_sched_wake",
      "_sched_yield", "_setenv", "_str_index", "_str_split", "_thread_alive",
      "_thread_count", "_thread_current_id", "_thread_detach", "_thread_join",
      "_thread_join_timeout", "_thread_result", "_thread_sleep",
      "_thread_spawn", "_thread_yield", "_time_format", "_time_iso8601",
      "_time_now", "_time_sleep", "_time_unix_ms", "_tls_get", "_tls_set",
      "_url_decode", "_url_encode", "_yml_array_get", "_yml_array_len",
      "_yml_get", "_yml_keys", "_yml_parse", "_yml_stringify", "_yml_type",
      "_vas_assemble", "_vas_call_larkin", "_vas_configure",
      "_vas_disassemble", "_vas_export", "_vas_get_pc", "_vas_get_sp",
      "_vas_halt", "_vas_halted", "_vas_if_enabled",
      "_vas_inject_interrupt", "_vas_is_privileged", "_vas_load",
      "_vas_mem_read", "_vas_mem_write", "_vas_memory_size", "_vas_pc",
      "_vas_privileged", "_vas_program_ops", "_vas_program_size",
      "_vas_reg_read", "_vas_reg_write", "_vas_register_count",
      "_vas_resume", "_vas_run", "_vas_set_interrupt_handler",
      "_vas_set_pc", "_vas_set_privileged", "_vas_set_sp", "_vas_step",
      "_vas_step_limit", "_vas_steps",
      "_zip_add_file", "_zip_entries", "_zip_extract", "_zip_has", "_zip_read",
      "_zip_read_b64", "_zip_write", "_zip_write_b64", "assert", "eprintln",
      "float", "input", "int", "len", "mem_alloc", "mem_free", "mem_len",
      "mem_read", "mem_write", "panic", "print", "println", "push", "str",
  };
  return names;
}

const std::map<std::string, int>& cast_codes() {
  static const std::map<std::string, int> codes = {
      {"int_float", 0}, {"float_int", 1}, {"int_char", 2}, {"char_int", 3},
      {"int_int", 4}, {"float_float", 5}, {"subtype", 6}, {"long_int", 7},
      {"int_long", 8}, {"long_long", 9}, {"float_long", 10},
      {"long_float", 11}, {"newtype", 12},
  };
  return codes;
}

NodePtr first_child(const NodePtr& n, const std::string& key) {
  const NodeValue* v = node_field(n, key);
  return (v && v->kind == NodeValue::Kind::Node) ? v->node : nullptr;
}

std::string type_expr_name(const NodePtr& n) {
  if (!n) return "Any";
  if (n->kind == "TypeName") {
    // Type subcategories (Int::Signed, Foo::Bar) keep their full path so
    // impl/method lookup and casts stay distinguishable from the base type.
    std::string name = node_str(n, "name");
    auto quals = node_str_list(n, "qualifier");
    if (!quals.empty()) {
      std::string full;
      for (const auto& q : quals) {
        if (!full.empty()) full += "::";
        full += q;
      }
      return full + "::" + name;
    }
    return name;
  }
  if (n->kind == "TypeOptional" || n->kind == "TypePtr")
    return type_expr_name(first_child(n, "inner"));
  if (n->kind == "TypeArray") return "Array";
  return "Any";
}

std::string builtin_return(const std::string& name) {
  if (name == "_osdev_arch" || name == "_osdev_uart_init" ||
      name == "_osdev_uart_putc" || name == "_osdev_pmm_alloc" ||
      name == "_osdev_vmm_map" || name == "_osdev_mmu_init" ||
      name == "_osdev_exceptions_init" || name == "_osdev_panic" ||
      name == "_osdev_halt" || name == "_osdev_boot" ||
      name == "_osdev_mmio_write" || name == "_osdev_mmio_read" ||
      name == "_osdev_fb_init" || name == "_osdev_fb_put") {
    if (name == "_osdev_arch") return "Str";
    if (name == "_osdev_pmm_alloc" || name == "_osdev_mmio_read") return "Int";
    return "Void";
  }
  if (name == "str" || name == "input" || name == "_fs_read" ||
      name == "_fs_readline" || name == "_py_to_str" || name == "_json_stringify")
    return "Str";
  if (name == "int" || name == "len" || name == "_py_to_int" ||
      name == "_str_index" || name == "_json_array_len")
    return "Int";
  if (name == "float" || name == "_random_float" || name == "_py_to_float")
    return "Float";
  if (name == "print" || name == "println" || name == "eprintln") return "Void";
  return "Any";
}

// 1:1 with stdlib/std/osdev.lk's exported surface. Each hook maps to the
// builtin the AOT backend lowers per target; `serial` is the host-neutral
// println alias used for the boot console.
static const char* osdev_builtin(const std::string& name) {
  if (name == "boot") return "_osdev_boot";
  if (name == "arch") return "_osdev_arch";
  if (name == "halt") return "_osdev_halt";
  if (name == "serial") return "println";
  // osdev/<arch> component surface: one interface for all four targets.
  if (name == "uart_init") return "_osdev_uart_init";
  if (name == "uart_putc") return "_osdev_uart_putc";
  if (name == "pmm_alloc") return "_osdev_pmm_alloc";
  if (name == "vmm_map") return "_osdev_vmm_map";
  if (name == "mmu_init") return "_osdev_mmu_init";
  if (name == "exceptions_init") return "_osdev_exceptions_init";
  if (name == "panic") return "_osdev_panic";
  if (name == "mmio_write") return "_osdev_mmio_write";
  if (name == "mmio_read") return "_osdev_mmio_read";
  if (name == "fb_init") return "_osdev_fb_init";
  if (name == "fb_put") return "_osdev_fb_put";
  return nullptr;
}

// `import std::osdev` binds `osdev`; `import std::osdev::arm64` binds the
// subpackage name. Both are lowered straight to builtins on the AOT line so
// a freestanding OS needs no second compiled unit and no linker.
static bool is_osdev_namespace(const std::string& head) {
  return head == "osdev" || head == "amd64" || head == "amd32" ||
         head == "arm64" || head == "arm32";
}

class Checker {
 public:
  Checker(const NodePtr& module, const std::string& path)
      : module_(module), path_(path), result_{} {}

  CheckResult run() {
    load_imports();
    collect_decls();
    for (const NodePtr& decl : node_list(module_, "decls")) {
      if (decl->kind == "FnDecl" && node_field(decl, "body")) {
        check_function(decl);
      } else if (decl->kind == "ClassDecl" || decl->kind == "ImplDecl" ||
                 decl->kind == "TraitDecl") {
        // Python compiles class/impl methods as their own bytecode functions;
        // annotate their bodies with the same contract as top-level functions.
        for (const NodePtr& m : node_list(decl, "methods")) {
          if (!node_field(m, "body")) continue;
          std::string owner;
          if (decl->kind == "ClassDecl") owner = node_str(decl, "name");
          else if (decl->kind == "ImplDecl") {
            NodePtr t = first_node(decl, "type");
            auto quals = node_str_list(t, "qualifier");
            owner = quals.empty() ? node_str(t, "name") : quals.front();
            if (owner.empty()) owner = node_str(decl, "type_name");
          }
          check_function(m, owner);
        }
      } else if (decl->kind == "GlobalDecl") {
        const NodeValue* v = node_field(decl, "init");
        if (v && v->kind == NodeValue::Kind::Node && v->node) {
          scopes_.clear();
          scopes_.emplace_back();
          annotate(v->node);
          scopes_.pop_back();
        }
      }
    }
    emit_warnings();
    return std::move(result_);
  }

 private:
  const NodePtr& module_;
  std::string path_;
  CheckResult result_;
  std::map<std::string, std::string> fn_types_;
  std::map<std::string, std::vector<std::string>> struct_fields_;   // short name -> fields
  std::map<std::string, std::string> decl_kinds_;  // short name -> struct|class|enum
  std::map<std::string, std::vector<std::string>> enum_variants_;
  std::map<std::string, std::vector<std::string>> fn_type_params_;
  std::map<std::string, std::vector<NodePtr>> fn_param_types_;
  std::map<std::string, std::string> binding_type_args_;
  std::map<std::string, std::set<std::string>> class_methods_;
  std::map<std::string, std::string> class_base_;
  std::string current_class_;
  std::map<std::string, std::string> team_methods_;
  int lambda_counter_ = 0;
  std::map<std::string, std::set<std::string>> impl_methods_;
  std::map<std::string, std::string> method_ret_;   // Type::method -> ret
  std::map<std::string, std::string> import_bindings_;
  std::set<std::string> import_modules_;
  std::set<std::string> qualified_modules_;
  std::set<std::string> newtype_aliases_;
  std::map<std::string, std::map<std::string, std::string>> struct_field_types_;
  std::vector<std::string> fn_names_;
  std::set<std::string> extern_fns_;    // Phase 5: `extern "C" fn` names
  std::map<std::string, GlobalMeta> globals_;
  std::vector<std::map<std::string, std::string>> scopes_;

  void collect_bindings(const NodePtr& p) {
    if (!p) return;
    if (p->kind == "BindingPat" && !scopes_.empty())
      scopes_.back()[node_str(p, "name")] = "Any";
    for (const auto& f : p->fields) {
      if (f.second.kind == NodeValue::Kind::Node) collect_bindings(f.second.node);
      else if (f.second.kind == NodeValue::Kind::List)
        for (const auto& it : f.second.list)
          if (it.kind == NodeValue::Kind::Node) collect_bindings(it.node);
    }
  }

  bool is_subtype_expr(const NodePtr& t) {
    if (!t || t->kind != "TypeName") return false;
    const NodeValue* q = node_field(t, "qualifier");
    if (q && q->kind == NodeValue::Kind::List && !q->list.empty()) return true;
    // `Int::Signed` may also arrive as a Path-like TypeName with args.
    const NodeValue* a = node_field(t, "args");
    return a && a->kind == NodeValue::Kind::List && !a->list.empty();
  }

  // 1:1 (subset) with larkin/checker.py::_finalize_mono: infer concrete
  // type arguments from the call's annotated arguments and unify them with
  // the callee's declared parameter types.
  std::string infer_mono(const std::string& fn, const std::vector<NodePtr>& args) {
    auto tp = fn_type_params_.find(fn);
    if (tp == fn_type_params_.end() || tp->second.empty()) return "";
    auto pit = fn_param_types_.find(fn);
    if (pit == fn_param_types_.end()) return "";
    std::map<std::string, std::string> mapping;
    auto arg_type = [&](size_t i) -> std::string {
      if (i >= args.size() || !args[i]) return "Any";
      const Annotation* a = annotation(result_.annotations, args[i]);
      return a && !a->type_name.empty() ? a->type_name : "Any";
    };
    auto arg_type_args = [&](size_t i) -> std::vector<std::string> {
      std::vector<std::string> out;
      if (i < args.size() && args[i]) {
        const Annotation* a = annotation(result_.annotations, args[i]);
        if (a && !a->type_args.empty()) {
          std::string cur;
          for (char c : a->type_args) {
            if (c == ',') { out.push_back(cur); cur.clear(); }
            else cur += c;
          }
          if (!cur.empty()) out.push_back(cur);
        }
      }
      return out;
    };
    for (size_t i = 0; i < pit->second.size() && i < args.size(); ++i) {
      NodePtr pt = pit->second[i];
      if (!pt || pt->kind != "TypeName") continue;
      const std::string& pname = node_str(pt, "name");
      bool is_tvar = std::find(tp->second.begin(), tp->second.end(), pname)
                     != tp->second.end();
      if (is_tvar) {
        std::string t = arg_type(i);
        if (t != "Any" && t != "Void") mapping[pname] = t;
      } else {
        auto ptypes = node_list(pt, "args");
        auto atypes = arg_type_args(i);
        for (size_t j = 0; j < ptypes.size() && j < atypes.size(); ++j) {
          std::string tv = node_str(ptypes[j], "name");
          if (!tv.empty() && atypes[j] != "Any") mapping[tv] = atypes[j];
        }
      }
    }
    std::string suffix;
    for (const auto& tv : tp->second) {
      auto it = mapping.find(tv);
      if (it == mapping.end()) return "";  // not concrete
      if (!suffix.empty()) suffix += "$";
      suffix += it->second;
    }
    return suffix;
  }

  // 1:1 with larkin/checker.py::_type_test_descriptor (subset).
  // Returns a JSON array as text, or "" when not runtime-testable.
  std::string descriptor(const NodePtr& t) {
    if (!t) return "";
    const std::string& k = t->kind;
    if (k == "TypeName") {
      std::string name = node_str(t, "name");
      if (name == "Any") return "[\"any\"]";
      if (name == "Int") return "[\"int\"]";
      if (name == "Float") return "[\"float\"]";
      if (name == "Bool") return "[\"bool\"]";
      if (name == "Str") return "[\"str\"]";
      if (name == "Error") return "[\"error\"]";
      std::string kind = decl_kinds_.count(name) ? decl_kinds_[name] : "";
      if (kind.empty()) {
        // Qualified name (module::Type): match on the short suffix.
        size_t pos = name.rfind("::");
        std::string short_name = pos == std::string::npos
            ? name : name.substr(pos + 2);
        auto it = decl_kinds_.find(short_name);
        if (it != decl_kinds_.end()) kind = it->second;
      }
      if (kind.empty()) return "";
      return "[\"" + kind + "\",\"" + name + "\"]";
    }
    if (k == "TypeOptional") {
      std::string inner = descriptor(first_node(t, "inner"));
      if (inner.empty()) return "";
      return "[\"optional\"," + inner + "]";
    }
    if (k == "TypeArray") {
      std::string inner = descriptor(first_node(t, "elem"));
      if (inner.empty()) return "";
      return "[\"array\"," + inner + "]";
    }
    if (k == "TypeTuple") {
      std::string items;
      for (const NodePtr& it : node_list(t, "items")) {
        std::string d = descriptor(it);
        if (d.empty()) return "";
        if (!items.empty()) items += ",";
        items += d;
      }
      return "[\"tuple\",[" + items + "]]";
    }
    return "";
  }

  void unsupported(const std::string& reason) {
    if (result_.unsupported.empty()) result_.unsupported = reason;
  }

  // Load interfaces of imported modules and bind their names. 1:1 subset of
  // the Python checker's module-table / import resolution.
  void load_imports() {
    ImportedInterface ext = resolve_imports(module_, module_->span.file);
    for (const auto& kv : ext.fn_types) fn_types_[kv.first] = kv.second;
    for (const auto& kv : ext.struct_fields) {
      if (!struct_fields_.count(kv.first)) struct_fields_[kv.first] = kv.second;
    }
    for (const auto& kv : ext.struct_field_types) {
      if (!struct_field_types_.count(kv.first))
        struct_field_types_[kv.first] = kv.second;
    }
    for (const auto& kv : ext.decl_kinds)
      if (!decl_kinds_.count(kv.first)) decl_kinds_[kv.first] = kv.second;
    for (const auto& kv : ext.enum_variants)
      if (!enum_variants_.count(kv.first)) enum_variants_[kv.first] = kv.second;
    for (const auto& kv : ext.class_methods)
      class_methods_[kv.first].insert(kv.second.begin(), kv.second.end());
    for (const auto& kv : ext.class_base)
      if (!class_base_.count(kv.first)) class_base_[kv.first] = kv.second;
    for (const auto& kv : ext.method_ret)
      if (!method_ret_.count(kv.first)) method_ret_[kv.first] = kv.second;
    for (const auto& kv : ext.team_methods)
      if (!team_methods_.count(kv.first)) team_methods_[kv.first] = kv.second;
    for (const auto& kv : ext.impl_methods)
      impl_methods_[kv.first].insert(kv.second.begin(), kv.second.end());
    import_bindings_ = std::move(ext.bindings);
    import_modules_ = std::move(ext.modules);
    qualified_modules_ = std::move(ext.qualified_modules);
  }

  void collect_decls() {
    for (const NodePtr& decl : node_list(module_, "decls")) {
      if (decl->kind == "FnDecl") {
        std::string name = node_str(decl, "name");
        fn_names_.push_back(name);
        fn_types_[name] = type_expr_name(first_node(decl, "ret"));
        fn_type_params_[name] = node_str_list(decl, "type_params");
        for (const NodePtr& p : node_list(decl, "params"))
          fn_param_types_[name].push_back(first_node(p, "type"));
        if (node_str(decl, "abi") == "C") extern_fns_.insert(name);
      } else if (decl->kind == "GlobalDecl") {
        std::string name = node_str(decl, "name");
        GlobalMeta meta;
        meta.name = path_ + "::" + name;
        meta.lazy = node_bool(decl, "lazy");
        meta.thunk = path_ + "::" + (meta.lazy ? "__lazy_" : "__init_") + name;
        globals_[name] = meta;
        result_.globals[meta.name] = meta;
      } else if (decl->kind == "StructDecl") {
        std::vector<std::string> fields;
        for (const NodePtr& f : node_list(decl, "fields")) {
          std::string fn = node_str(f, "name");
          fields.push_back(fn);
          struct_field_types_[node_str(decl, "name")][fn] =
              type_expr_name(first_node(f, "type"));
        }
        struct_fields_[node_str(decl, "name")] = fields;
        decl_kinds_[node_str(decl, "name")] = "struct";
      } else if (decl->kind == "ImportDecl" ||
                 decl->kind == "TypeAliasDecl") {
        // `newtype Meters = Int` introduces a nominal wrapper; casting it
        // back to its base uses the "newtype" cast code (1:1 with
        // larkin/checker.py::_check_cast).
        if (decl->kind == "TypeAliasDecl" && node_bool(decl, "newtype"))
          newtype_aliases_.insert(node_str(decl, "name"));
      } else if (decl->kind == "EnumDecl" || decl->kind == "TraitDecl" ||
                 decl->kind == "ImplDecl" || decl->kind == "ClassDecl") {
        // 0.2.5 declaration surface: register the declared names so calls
        // and struct literals resolve like the Python checker. Methods are
        // annotated by their own bodies in a later phase.
        std::string dname = node_str(decl, "name");
        if (decl->kind == "ClassDecl") {
          decl_kinds_[node_str(decl, "name")] = "class";
          const std::string& cname = node_str(decl, "name");
          bool is_team = node_bool(decl, "is_team");
          for (const NodePtr& m : node_list(decl, "methods")) {
            std::string mn = node_str(m, "name");
            class_methods_[cname].insert(mn);
            method_ret_[cname + "::" + mn] =
                type_expr_name(first_node(m, "ret"));
            if (is_team)
              team_methods_[mn] = path_ + "::" + cname + "::" + mn;
          }
          if (NodePtr b = first_node(decl, "base"))
            class_base_[cname] = node_str(b, "name");
          std::vector<std::string> fields;
          // Python's class layout includes inherited fields first, so
          // FIELD_GET/FIELD_SET indices are stable across the hierarchy.
          if (NodePtr b = first_node(decl, "base")) {
            auto bit = struct_fields_.find(node_str(b, "name"));
            if (bit != struct_fields_.end()) fields = bit->second;
            auto bt = struct_field_types_.find(node_str(b, "name"));
            if (bt != struct_field_types_.end())
              struct_field_types_[cname] = bt->second;
          }
          for (const NodePtr& f : node_list(decl, "fields")) {
            std::string fn = node_str(f, "name");
            fields.push_back(fn);
            struct_field_types_[cname][fn] =
                type_expr_name(first_node(f, "type"));
          }
          struct_fields_[dname] = fields;
          for (const NodePtr& m : node_list(decl, "methods"))
            fn_types_[node_str(m, "name")] =
                type_expr_name(first_node(m, "ret"));
        } else if (decl->kind == "ImplDecl" || decl->kind == "TraitDecl") {
          std::string target;
          if (decl->kind == "ImplDecl") {
            NodePtr t = first_node(decl, "type");
            target = node_str(t, "name");
            auto quals = node_str_list(t, "qualifier");
            if (!quals.empty()) {
              std::string full;
              for (const auto& q : quals) {
                if (!full.empty()) full += "::";
                full += q;
              }
              full += "::" + target;
              target = full;  // e.g. impl Foo::Bar -> "Foo::Bar"
            }
          }
          for (const NodePtr& m : node_list(decl, "methods")) {
            std::string mn = node_str(m, "name");
            fn_types_[mn] = type_expr_name(first_node(m, "ret"));
            if (!target.empty()) {
              impl_methods_[target].insert(mn);
              method_ret_[target + "::" + mn] =
                  type_expr_name(first_node(m, "ret"));
            }
          }
        }
        if (decl->kind == "EnumDecl") {
          decl_kinds_[node_str(decl, "name")] = "enum";
          std::vector<std::string> vs;
          for (const NodePtr& v : node_list(decl, "variants"))
            vs.push_back(node_str(v, "name"));
          enum_variants_[node_str(decl, "name")] = vs;
          for (size_t i = 0; i < vs.size(); ++i)
            result_.enum_variant_tags[node_str(decl, "name") + "::" + vs[i]] =
                static_cast<int>(i);
        }
        (void)dname;
      } else {
        unsupported("declaration " + decl->kind);
      }
    }
  }

  static NodePtr first_node(const NodePtr& node, const std::string& key) {
    const NodeValue* v = node_field(node, key);
    return (v && v->kind == NodeValue::Kind::Node) ? v->node : nullptr;
  }

  std::string lookup_local(const std::string& name) const {
    for (auto it = scopes_.rbegin(); it != scopes_.rend(); ++it) {
      auto f = it->find(name);
      if (f != it->end()) return f->second;
    }
    return {};
  }

  // 1:1 (subset) with larkin/checker.py::_lambda_free_names.
  std::vector<std::string> lambda_captures(const NodePtr& body,
                                           const NodePtr& lam) {
    std::vector<std::string> params;
    for (const NodePtr& p : node_list(lam, "params"))
      params.push_back(node_str(p, "name"));
    std::set<std::string> excluded(params.begin(), params.end());
    // Names bound inside the lambda body are not captures.
    std::vector<std::string> bound;
    collect_bound_names(body, bound);
    excluded.insert(bound.begin(), bound.end());
    std::vector<std::string> out;
    std::set<std::string> seen;
    std::vector<NodePtr> stack{body};
    while (!stack.empty()) {
      NodePtr n = stack.back();
      stack.pop_back();
      if (!n) continue;
      if (n->kind == "Var") {
        std::string name = node_str(n, "name");
        if (excluded.count(name) || seen.count(name)) continue;
        if (is_builtin_name(name) || fn_types_.count(name) ||
            extern_fns_.count(name) || globals_.count(name) ||
            name == "self" || name == "E" || name == "W" || name == "R")
          continue;
        seen.insert(name);
        out.push_back(name);
        continue;
      }
      for (const auto& f : n->fields) {
        if (f.second.kind == NodeValue::Kind::Node) stack.push_back(f.second.node);
        else if (f.second.kind == NodeValue::Kind::List)
          for (const auto& it : f.second.list)
            if (it.kind == NodeValue::Kind::Node) stack.push_back(it.node);
      }
    }
    return out;
  }

  static void collect_bound_names(const NodePtr& n,
                                  std::vector<std::string>& out) {
    if (!n) return;
    if (n->kind == "LetStmt") out.push_back(node_str(n, "name"));
    if (n->kind == "ForExpr") out.push_back(node_str(n, "name"));
    if (n->kind == "BindingPat") out.push_back(node_str(n, "name"));
    for (const auto& f : n->fields) {
      if (f.second.kind == NodeValue::Kind::Node)
        collect_bound_names(f.second.node, out);
      else if (f.second.kind == NodeValue::Kind::List)
        for (const auto& it : f.second.list)
          if (it.kind == NodeValue::Kind::Node)
            collect_bound_names(it.node, out);
    }
  }

  // Record lifted names/captures on LambdaExpr annotations before annotating.
  void lift_lambdas(const NodePtr& n) {
    if (!n) return;
    if (n->kind == "LambdaExpr") {
      auto caps = lambda_captures(first_node(n, "body"), n);
      ++lambda_counter_;
      Annotation& a = result_.annotations[n.get()];
      a.lambda_name = path_ + "::__lambda" + std::to_string(lambda_counter_);
      std::string joined;
      for (const auto& c : caps) {
        if (!joined.empty()) joined += ",";
        joined += c;
      }
      a.lambda_captures = joined;
    }
    for (const auto& f : n->fields) {
      if (f.second.kind == NodeValue::Kind::Node) lift_lambdas(f.second.node);
      else if (f.second.kind == NodeValue::Kind::List)
        for (const auto& it : f.second.list)
          if (it.kind == NodeValue::Kind::Node) lift_lambdas(it.node);
    }
  }

  void check_function(const NodePtr& decl, const std::string& owner = "") {
    scopes_.clear();
    scopes_.emplace_back();
    current_class_ = owner;
    for (const NodePtr& p : node_list(decl, "params")) {
      std::string name = node_str(p, "name");
      scopes_.back()[name] = (name == "self" && !owner.empty())
          ? owner : type_expr_name(first_node(p, "type"));
    }
    NodePtr body = first_node(decl, "body");
    lift_lambdas(body);
    annotate(body);
    scopes_.pop_back();
    current_class_.clear();
  }

  std::string infer(const NodePtr& n) {
    if (!n) return "Any";
    const Annotation* a = annotation(result_.annotations, n);
    if (a && !a->type_name.empty()) return a->type_name;
    return "Any";
  }

  // Walk the AST and attach the annotations codegen needs.
  std::string annotate(const NodePtr& n) {
    if (!n) return "Any";
    Annotation ann;
    const std::string& k = n->kind;

    if (k == "IntLit") ann.type_name = "Int";
    else if (k == "LongLit") ann.type_name = "Long";
    else if (k == "FloatLit") ann.type_name = "Float";
    else if (k == "BoolLit") ann.type_name = "Bool";
    else if (k == "CharLit") ann.type_name = "Char";
    else if (k == "StrLit") ann.type_name = "Str";
    else if (k == "NilLit") ann.type_name = "Any";
    else if (k == "ArrayLit") {
      for (const auto& item : node_list(n, "items")) annotate(item);
      ann.type_name = "Array";
    } else if (k == "TupleLit") {
      for (const auto& item : node_list(n, "items")) annotate(item);
      ann.type_name = "Tuple";
    } else if (k == "Var") {
      std::string name = node_str(n, "name");
      if (name == "E" || name == "W" || name == "R") {
        ann.binding_kind = "error_kind";
        ann.fn_name = name;
        ann.type_name = "Str";
      } else {
      std::string local = lookup_local(name);
      if (!local.empty()) {
        ann.binding_kind = "local";
        ann.type_name = local;
        auto ta = binding_type_args_.find(name);
        if (ta != binding_type_args_.end()) ann.type_args = ta->second;
      } else if (import_bindings_.count(name)) {
        ann.binding_kind = "fn";
        ann.fn_name = import_bindings_[name];
        ann.type_name = "Any";
      } else if (is_builtin_name(name)) {
        ann.binding_kind = "builtin";
        ann.fn_name = name;
        ann.type_name = "Any";
      } else if (fn_types_.count(name)) {
        ann.binding_kind = "fn";
        ann.fn_name = path_ + "::" + name;
        ann.type_name = "Any";
      } else if (globals_.count(name)) {
        ann.binding_kind = "global";
        ann.global_name = globals_[name].name;
        ann.type_name = "Any";
      } else {
        unsupported("unresolved name " + name);
        ann.binding_kind = "local";
        ann.type_name = "Any";
      }
      }
    } else if (k == "Call") {
      NodePtr callee = first_node(n, "callee");
      std::string cname;
      if (callee && callee->kind == "Var") cname = node_str(callee, "name");
      else if (callee && callee->kind == "Path") {
        auto segs = node_str_list(callee, "segments");
        if (!segs.empty()) cname = segs.back();
        // Enum variant construction: module::Enum::Variant(args...).
        if (segs.size() >= 2 && enum_variants_.count(segs[segs.size() - 2])) {
          const std::string& ename = segs[segs.size() - 2];
          const auto& vs = enum_variants_[ename];
          int tag = -1;
          for (size_t i = 0; i < vs.size(); ++i)
            if (vs[i] == cname) tag = static_cast<int>(i);
          if (tag >= 0) {
            ann.call_kind = "enum_variant";
            ann.enum_type_name = path_ + "::" + ename;
            ann.variant_tag = tag;
            ann.type_name = ename;
          } else unsupported("unknown enum variant " + cname);
        } else if (segs.size() >= 2 && is_osdev_namespace(segs[0]) &&
                   osdev_builtin(segs[1]) != nullptr) {
          // `import std::osdev`: the module is a thin Larkin wrapper around
          // architecture-neutral bootstrap hooks. On the AOT line these
          // calls are lowered straight to builtins so no second compiled
          // unit (and no linker) is needed for a freestanding OS.
          ann.call_kind = "builtin";
          ann.target_name = osdev_builtin(segs[1]);
          ann.type_name = builtin_return(ann.target_name);
        } else if (!segs.empty()) {
          ann.call_kind = "fn";
          // `math::abs` where `math` is an imported module namespace becomes
          // the qualified `util::math::abs`.
          if (import_modules_.count(segs[0]) && import_bindings_.count(segs[0]))
            segs[0] = import_bindings_[segs[0]];
          std::string joined;
          for (const auto& s2 : segs) {
            if (!joined.empty()) joined += "::";
            joined += s2;
          }
          ann.target_name = joined;
          // Imported function interfaces carry their declared return type,
          // which is what makes `thread::atomic(0).handle` and
          // `network::get(url).body` resolve to the imported class.
          auto ft = fn_types_.find(joined);
          ann.type_name = ft != fn_types_.end() ? ft->second : "Any";
        } else unsupported("qualified call");
      } else if (callee && callee->kind == "FieldAccess") {
        // obj.method(args): impl methods are statically dispatched by the
        // Python checker; class methods use virtual CALL_METHOD.
        NodePtr obj = first_node(callee, "obj");
        cname = node_str(callee, "name");
        // `::` / `.` path equivalence: `network.get(url)` is the same as
        // `network::get(url)` when `network` is an imported module namespace.
        if (obj && obj->kind == "Var" && import_modules_.count(node_str(obj, "name"))) {
          std::string mod = import_bindings_[node_str(obj, "name")];
          ann.call_kind = "fn";
          ann.target_name = mod + "::" + cname;
          auto ft = fn_types_.find(ann.target_name);
          ann.type_name = ft != fn_types_.end() ? ft->second : "Any";
          for (const auto& arg : node_list(n, "args")) annotate(arg);
          // Skip the method-dispatch tail of this branch.
          Annotation& done = result_.annotations[n.get()];
          done = ann;
          return ann.type_name;
        }
        std::string objtype = annotate(obj);
        auto im = impl_methods_.find(objtype);
        bool is_super = obj && obj->kind == "SuperExpr";
        if ((im != impl_methods_.end() && im->second.count(cname)) ||
            is_super) {
          ann.call_kind = "impl_static";
          ann.target_name = path_ + "::" + objtype + "::" + cname;
          const NodeValue* ta = node_field(n, "type_args");
          if (ta && ta->kind == NodeValue::Kind::List && !ta->list.empty()) {
            std::string suffix;
            for (const auto& it2 : ta->list) {
              if (it2.kind != NodeValue::Kind::Node || !it2.node) continue;
              if (!suffix.empty()) suffix += "$";
              suffix += mangle_type(it2.node);
            }
            if (!suffix.empty()) ann.target_name += "$" + suffix;
          }
        } else {
          ann.call_kind = "method";
          ann.target_name = cname;
        }
        auto mr = method_ret_.find(objtype + "::" + cname);
        ann.type_name = mr != method_ret_.end() ? mr->second : "Any";
      } else {
        annotate(callee);
      }
      for (const auto& arg : node_list(n, "args")) annotate(arg);
      if (ann.call_kind == "enum_variant" || ann.call_kind == "method" ||
          ann.call_kind == "impl_static") {
        // Already resolved above; keep the annotation.
      } else if (newtype_aliases_.count(cname)) {
        // `newtype Meters = Int`: the constructor is transparent at runtime;
        // only its single argument is evaluated (1:1 with
        // larkin/checker.py::_check_call and codegen's "newtype" call kind).
        ann.call_kind = "newtype";
        ann.target_name = path_ + "::" + cname;
        ann.type_name = cname;
      } else if (team_methods_.count(cname)) {
        // Team methods are a function namespace: calls pass an implicit
        // NIL receiver and address module::Team::method.
        ann.call_kind = "team";
        ann.target_name = team_methods_[cname];
        ann.type_name = "Any";
      } else if (decl_kinds_.count(cname) && decl_kinds_[cname] == "class") {
        ann.call_kind = "construct";
        ann.target_name = path_ + "::" + cname;
        ann.type_name = cname;
        // init may live on a base class (1:1 with Python's virtual init).
        std::string owner = cname;
        while (!class_methods_[owner].count("init") &&
               class_base_.count(owner)) owner = class_base_[owner];
        if (class_methods_[owner].count("init"))
          ann.method_owner = path_ + "::" + owner + "::init";
      } else if (is_builtin_name(cname)) {
        ann.call_kind = "builtin";
        ann.target_name = cname;
        ann.type_name = builtin_return(cname);
      } else if (extern_fns_.count(cname)) {
        // Phase 5: C ABI symbol, resolved by the system linker.
        ann.call_kind = "extern_c";
        ann.target_name = cname;
        ann.type_name = fn_types_[cname];
      } else if (import_bindings_.count(cname) &&
                 !import_modules_.count(cname)) {
        // Named import (`import { repeat }`) or an aliased item.
        ann.call_kind = "fn";
        ann.target_name = import_bindings_[cname];
        ann.type_name = "Any";
      } else if (fn_types_.count(cname)) {
        ann.call_kind = "fn";
        ann.target_name = path_ + "::" + cname;
        // 1:1 with larkin/checker.py::_finalize_mono: explicit type
        // arguments on a generic call select a monomorphised function.
        const NodeValue* ta = node_field(n, "type_args");
        if (ta && ta->kind == NodeValue::Kind::List && !ta->list.empty()) {
          std::string suffix;
          for (const auto& item : ta->list) {
            if (item.kind != NodeValue::Kind::Node || !item.node) continue;
            if (!suffix.empty()) suffix += "$";
            suffix += mangle_type(item.node);
          }
          if (!suffix.empty()) ann.target_name += "$" + suffix;
        } else {
          std::string suffix = infer_mono(cname, node_list(n, "args"));
          if (!suffix.empty()) ann.target_name += "$" + suffix;
        }
        ann.type_name = fn_types_[cname];
      } else if (ann.call_kind.empty()) {
        ann.call_kind = "value";
        ann.type_name = "Any";
      }
    } else if (k == "Path") {
      // Qualified references: enum variants without a payload (Path, not
      // Call) become a zero-argument MAKE_ENUM; everything else is a
      // callable placeholder resolved at its call site.
      auto segs = node_str_list(n, "segments");
      std::string joined;
      for (const auto& s2 : segs) {
        if (!joined.empty()) joined += "::";
        joined += s2;
      }
      bool variant = false;
      if (segs.size() >= 2) {
        const std::string& ename = segs[segs.size() - 2];
        auto ev = enum_variants_.find(ename);
        if (ev != enum_variants_.end()) {
          for (size_t i = 0; i < ev->second.size(); ++i)
            if (ev->second[i] == segs.back()) {
              ann.binding_kind = "enum_variant";
              ann.enum_type_name = path_ + "::" + ename;
              ann.variant_tag = static_cast<int>(i);
              ann.type_name = ename;
              variant = true;
              break;
            }
        }
      }
      if (!variant) {
        ann.binding_kind = "fn";
        ann.fn_name = joined;
        ann.type_name = "Any";
      }
    } else if (k == "Binary") {
      std::string op = node_str(n, "op");
      std::string l = annotate(first_node(n, "left"));
      std::string r = annotate(first_node(n, "right"));
      if (op == "==" || op == "!=" || op == "<" || op == "<=" ||
          op == ">" || op == ">=" || op == "and" || op == "or" ||
          op == "&&" || op == "||") ann.type_name = "Bool";
      else if (l == "Long" || r == "Long") ann.type_name = "Long";
      else ann.type_name = l != "Any" ? l : r;
    } else if (k == "Unary") {
      std::string op = node_str(n, "op");
      std::string t = annotate(first_node(n, "operand"));
      ann.type_name = (op == "!" || op == "not") ? "Bool" : t;
    } else if (k == "TypeTest") {
      annotate(first_node(n, "value"));
      ann.test_desc = descriptor(first_node(n, "target"));
      ann.type_name = "Bool";
      if (ann.test_desc.empty()) unsupported("annotation for TypeTest");
    } else if (k == "Cast") {
      std::string from = annotate(first_node(n, "value"));
      std::string to = type_expr_name(first_node(n, "target"));
      ann.type_name = to;
      if (node_bool(n, "safe")) {
        ann.test_desc = descriptor(first_node(n, "target"));
        if (ann.test_desc.empty()) unsupported("safe cast descriptor");
      } else if (is_subtype_expr(first_node(n, "target")) ||
                 is_subtype_expr(first_node(n, "value")) ||
                 (from != "Int" && from != "Float" && from != "Long" &&
                  from != "Str" && from != "Bool" && from != "Char" &&
                  from != "Any" && from != "Void" &&
                  (to == "Int" || to == "Float" || to == "Long" ||
                   to == "Str" || to == "Bool" || to == "Char")) ||
                 (to != "Int" && to != "Float" && to != "Long" &&
                  to != "Str" && to != "Bool" && to != "Char" &&
                  to != "Any" && to != "Void")) {
        ann.cast_kind = "subtype";
      } else {
        NodePtr src = first_node(n, "value");
        NodePtr callee = src ? first_node(src, "callee") : nullptr;
        if (src && src->kind == "Call" && callee && callee->kind == "Var" &&
            newtype_aliases_.count(node_str(callee, "name"))) {
          ann.cast_kind = "newtype";
        } else {
          ann.cast_kind = cast_pair(from, to);
          if (ann.cast_kind.empty()) { unsupported("cast " + from + " to " + to); }
        }
      }
    } else if (k == "Assign") {
      annotate(first_node(n, "target"));
      std::string t = annotate(first_node(n, "value"));
      ann.type_name = t;
    } else if (k == "LetStmt") {
      std::string t = "Any";
      if (NodePtr init = first_node(n, "init")) t = annotate(init);
      if (NodePtr ty = first_node(n, "type")) t = type_expr_name(ty);
      std::string name = node_str(n, "name");
      if (!scopes_.empty()) scopes_.back()[name] = t;
      ann.type_name = t;
      NodePtr init = first_node(n, "init");
      if (init && init->kind == "StructLit") {
        const Annotation* ia = annotation(result_.annotations, init);
        std::vector<std::string> order;
        if (ia) {
          std::string cur;
          for (char c : ia->field_order) {
            if (c == ',') { order.push_back(cur); cur.clear(); }
            else cur += c;
          }
          if (!cur.empty()) order.push_back(cur);
        }
        std::map<std::string, NodePtr> by_name;
        for (const NodePtr& f : node_list(init, "fields"))
          by_name[node_str(f, "name")] = f;
        std::string joined;
        for (const auto& fn : order) {
          auto it = by_name.find(fn);
          NodePtr val = it == by_name.end() ? nullptr
                        : first_node(it->second, "value");
          const Annotation* va = annotation(result_.annotations, val);
          std::string vt = va && !va->type_name.empty() ? va->type_name : "Any";
          if (!joined.empty()) joined += ",";
          joined += vt;
        }
        if (!joined.empty()) binding_type_args_[name] = joined;
      }
    } else if (k == "Block") {
      scopes_.emplace_back();
      auto items = node_list(n, "items");
      std::string last = "Void";
      for (const auto& item : items) last = annotate(item);
      scopes_.pop_back();
      ann.type_name = last;
    } else if (k == "IfExpr") {
      annotate(first_node(n, "cond"));
      annotate(first_node(n, "then"));
      annotate(first_node(n, "else_"));
      ann.type_name = "Any";
    } else if (k == "WhileExpr" || k == "ForExpr") {
      NodePtr for_pattern;
      if (k == "ForExpr") {
        std::string name = node_str(n, "name");
        std::string iterable = annotate(first_node(n, "iterable"));
        if (!scopes_.empty())
          scopes_.back()[name] = iterable == "Str" ? "Char" : "Int";
        for_pattern = first_node(n, "pattern");
      } else annotate(first_node(n, "cond"));
      scopes_.emplace_back();
      if (for_pattern) collect_bindings(for_pattern);
      annotate(first_node(n, "body"));
      scopes_.pop_back();
      ann.type_name = "Void";
    } else if (k == "Index") {
      annotate(first_node(n, "obj"));
      annotate(first_node(n, "index"));
      ann.type_name = "Any";
    } else if (k == "Slice") {
      annotate(first_node(n, "obj"));
      annotate(first_node(n, "start"));
      annotate(first_node(n, "end"));
      ann.type_name = "Any";
    } else if (k == "StructLit") {
      std::string type = type_expr_name(first_node(n, "type_expr"));
      auto fit = struct_fields_.find(type);
      std::vector<std::string> order;
      if (fit != struct_fields_.end()) order = fit->second;
      else for (const NodePtr& f : node_list(n, "fields"))
             order.push_back(node_str(f, "name"));
      std::map<std::string, NodePtr> by_name;
      for (const NodePtr& f : node_list(n, "fields"))
        by_name[node_str(f, "name")] = f;
      for (const std::string& fname : order) {
        auto it = by_name.find(fname);
        if (it == by_name.end()) { unsupported("missing struct field " + fname);
                                   break; }
        annotate(first_node(it->second, "value"));
      }
      std::string joined;
      for (size_t i = 0; i < order.size(); ++i) {
        if (i) joined += ",";
        joined += order[i];
      }
      ann.field_order = joined;
      ann.type_name = type;
    } else if (k == "FieldAccess") {
      std::string obj = annotate(first_node(n, "obj"));
      std::string field = node_str(n, "name");
      bool numeric = !field.empty();
      for (char c : field) if (c < '0' || c > '9') numeric = false;
      if (numeric) {
        ann.tuple_field = true;
        ann.field_index = std::atoi(field.c_str());
      } else {
        auto it = struct_fields_.find(obj);
        if (it == struct_fields_.end()) {
          if (field == "message" || field == "code" || field == "kind") {
            ann.error_field = field;  // ERROR_FIELD on an error value
          } else if (decl_kinds_.count(obj) && class_methods_[obj].count(field)) {
            ann.field_index = -1;  // method reference, resolved by Call
          } else unsupported("unresolved field " + field);
        } else {
          int idx = -1;
          for (size_t i = 0; i < it->second.size(); ++i)
            if (it->second[i] == field) idx = static_cast<int>(i);
          if (idx < 0) {
            if (class_methods_[obj].count(field)) ann.field_index = -1;
            else unsupported("unknown field " + field);
          }
          ann.field_index = idx;
        }
      }
      auto sft = struct_field_types_.find(obj);
      if (sft != struct_field_types_.end()) {
        auto fit = sft->second.find(field);
        if (fit != sft->second.end()) ann.type_name = fit->second;
        else ann.type_name = "Any";
      } else ann.type_name = "Any";
    } else if (k == "LambdaExpr") {
      const Annotation* lifted = annotation(result_.annotations, n);
      std::string caps = lifted ? lifted->lambda_captures : "";
      scopes_.emplace_back();
      std::string cur;
      for (char c : caps) {
        if (c == ',') {
          if (!cur.empty()) scopes_.back()[cur] = "Any";
          cur.clear();
        } else cur += c;
      }
      if (!cur.empty()) scopes_.back()[cur] = "Any";
      for (const NodePtr& p : node_list(n, "params"))
        scopes_.back()[node_str(p, "name")] =
            type_expr_name(first_node(p, "type"));
      annotate(first_node(n, "body"));
      scopes_.pop_back();
      ann.lambda_name = lifted ? lifted->lambda_name : "";
      ann.lambda_captures = caps;
      ann.type_name = "Any";
    } else if (k == "SuperExpr") {
      auto b = class_base_.find(current_class_);
      ann.type_name = b != class_base_.end() ? b->second : current_class_;
    } else if (k == "RangeExpr") {
      annotate(first_node(n, "start"));
      annotate(first_node(n, "end"));
      ann.type_name = "Range";
    } else if (k == "Unwrap" || k == "ShareExpr" || k == "MoveExpr") {
      ann.type_name = annotate(first_node(n, k == "ShareExpr" ? "value" : "operand"));
    } else if (k == "ReturnExpr") {
      annotate(first_node(n, "value"));
      ann.type_name = "Void";
    } else if (k == "BreakExpr" || k == "ContinueExpr") {
      ann.type_name = "Void";
    } else if (k == "ContractAssert") {
      annotate(first_node(n, "cond"));
      ann.type_name = "Void";
    } else if (k == "MatchExpr") {
      // Arms hold real expressions: annotate bodies and guards so codegen
      // sees the same call/field annotations as any other expression.
      // Pattern bindings are locals inside their arm (1:1 with the Python
      // checker's scoped declare in _test_pattern).
      annotate(first_node(n, "subject"));
      for (const NodePtr& arm : node_list(n, "arms")) {
        scopes_.emplace_back();
        collect_bindings(first_node(arm, "pattern"));
        if (NodePtr g = first_node(arm, "guard")) annotate(g);
        annotate(first_node(arm, "body"));
        scopes_.pop_back();
      }
      ann.type_name = "Any";
    } else if (k == "TryExpr") {
      // Handler bodies see the bound error name as a local (1:1 with the
      // checker's _check_try / _gen_TryExpr declare + STORE_LOCAL).
      annotate(first_node(n, "body"));
      for (const NodePtr& h : node_list(n, "handlers")) {
        scopes_.emplace_back();
        NodePtr pat = first_node(h, "pattern");
        std::string name = node_str(pat, "name");
        if (!name.empty()) scopes_.back()[name] = "Any";
        annotate(first_node(h, "body"));
        scopes_.pop_back();
      }
      if (NodePtr fin = first_node(n, "finally_body")) annotate(fin);
      ann.type_name = "Any";
    } else if (k == "DestructureStmt") {
      // `let (a, b) = pair`: initializer is evaluated once into a temp slot,
      // then each binding in the pattern receives its element/field. The
      // checker only needs to publish the bound names in the current scope.
      std::string t = "Any";
      if (NodePtr init = first_node(n, "init")) t = annotate(init);
      if (NodePtr ty = first_node(n, "type")) t = type_expr_name(ty);
      if (NodePtr pat = first_node(n, "pattern")) collect_bindings(pat);
      ann.type_name = t;
    } else if (k == "AsyncExpr") {
      NodePtr operand = first_node(n, "operand");
      annotate(operand);
      std::string name;
      if (operand && operand->kind == "Call") {
        NodePtr callee = first_node(operand, "callee");
        if (callee && callee->kind == "Var") name = node_str(callee, "name");
      }
      if (!name.empty() && fn_types_.count(name)) name = path_ + "::" + name;
      ann.target_name = name;
      ann.type_name = "Any";
    } else if (k == "BelieveExpr" || k == "LoopExpr" || k == "RaiseExpr" ||
               k == "MatchExpr" || k == "DeferStmt" || k == "GuardStmt" ||
               k == "DoWhileExpr" || k == "LambdaExpr" ||
               k == "TogetherExpr" || k == "WithExpr" ||
               k == "ErrorKindLit" ||
               k == "TuplePat" || k == "StructPat" || k == "BindingPat" ||
               k == "WildcardPat" || k == "LitPat" || k == "RangePat" ||
               k == "EnumPat" || k == "ErrorPat" || k == "AsyncExpr" ||
               k == "AwaitExpr" || k == "YieldExpr") {
      // 0.2.5 expression surface: still annotate the sub-expressions so
      // diagnostics/local resolution stay in sync; code generation for the
      // constructs without a C++ backend is reported honestly as a skip.
      for (const char* key : {"body", "cond", "else_", "beliefs", "shares",
                              "subject", "arms", "error", "handlers",
                              "finally_body", "init", "value", "pattern",
                              "manager", "managers", "lhs", "rhs",
                              "start", "end", "operand", "params",
                              "ret", "iterable"})
        annotate(first_node(n, key));
      ann.type_name = "Any";
    } else {
      // Traverse children but flag constructs without a codegen rule.
      unsupported("annotation for " + k);
      for (const auto& f : n->fields) {
        if (f.second.kind == NodeValue::Kind::Node) annotate(f.second.node);
        else if (f.second.kind == NodeValue::Kind::List)
          for (const auto& item : f.second.list)
            if (item.kind == NodeValue::Kind::Node) annotate(item.node);
      }
      ann.type_name = "Any";
    }
    result_.annotations[n.get()] = std::move(ann);
    return result_.annotations[n.get()].type_name;
  }

  // W0001 unused binding — mirrors larkin/checker.py::_emit_unused_locals.
  // Collects `let` declarations and every Var/Path reference, then emits a
  // full Diagnostic (span + name argument) so the Rust-style renderer can
  // show a source excerpt, explanation, help and a note.
  void collect_uses(const NodePtr& n, std::set<std::string>& uses) {
    if (!n) return;
    if (n->kind == "Var" || n->kind == "Path") uses.insert(node_str(n, "name"));
    for (const auto& f : n->fields) {
      if (f.second.kind == NodeValue::Kind::Node) collect_uses(f.second.node, uses);
      else if (f.second.kind == NodeValue::Kind::List)
        for (const auto& item : f.second.list)
          if (item.kind == NodeValue::Kind::Node) collect_uses(item.node, uses);
    }
  }
  void collect_lets(const NodePtr& n, std::vector<std::pair<std::string, Span>>& out) {
    if (!n) return;
    if (n->kind == "LetStmt") {
      std::string name = node_str(n, "name");
      if (!name.empty() && name[0] != '_') out.push_back({name, n->span});
    }
    for (const auto& f : n->fields) {
      if (f.second.kind == NodeValue::Kind::Node) collect_lets(f.second.node, out);
      else if (f.second.kind == NodeValue::Kind::List)
        for (const auto& item : f.second.list)
          if (item.kind == NodeValue::Kind::Node) collect_lets(item.node, out);
    }
  }
  void emit_warnings() {
    std::set<std::string> uses;
    std::vector<std::pair<std::string, Span>> lets;
    collect_uses(module_, uses);
    collect_lets(module_, lets);
    for (const auto& b : lets)
      if (!uses.count(b.first))
        result_.diagnostics.push_back(larkin::Diagnostic{
            "W0001", b.second, {{"name", Json::string(b.first)}}});
  }

  static std::string cast_pair(const std::string& from, const std::string& to) {
    std::string f = from, t = to;
    static const std::map<std::string, std::string> lower = {
        {"Int", "int"}, {"Long", "long"}, {"Float", "float"},
        {"Char", "char"}, {"Str", "str"}, {"Bool", "bool"},
    };
    auto a = lower.find(f), b = lower.find(t);
    if (a == lower.end() || b == lower.end()) return "";
    return a->second + "_" + b->second;
  }
};

}  // namespace

bool is_builtin_name(const std::string& name) {
  return builtins().count(name) != 0;
}

int cast_code(const std::string& kind) {
  auto it = cast_codes().find(kind);
  return it == cast_codes().end() ? -1 : it->second;
}

CheckResult check_module(const NodePtr& module, const std::string& module_path) {
  return Checker(module, module_path).run();
}

}  // namespace larkin

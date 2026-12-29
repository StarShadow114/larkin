// Import-interface resolution: 1:1 subset of the Python module-table scan.
#include "larkin/imports.hpp"

#include <sys/stat.h>
#include <unistd.h>

#include "larkin/checker.hpp"
#include "larkin/lexer.hpp"
#include "larkin/macros.hpp"
#include "larkin/parser.hpp"

namespace larkin {

NodePtr node_field_ptr(const NodePtr& node, const std::string& key);

namespace {

bool exists_file(const std::string& p) {
  struct stat st;
  return stat(p.c_str(), &st) == 0 && S_ISREG(st.st_mode);
}

std::string dirname(const std::string& p) {
  size_t pos = p.find_last_of('/');
  return pos == std::string::npos ? "." : p.substr(0, pos);
}

std::string join(const std::vector<std::string>& v, const std::string& sep) {
  std::string out;
  for (const auto& s : v) {
    if (!out.empty()) out += sep;
    out += s;
  }
  return out;
}

// Walk up from `start` looking for a directory that contains `marker`.
std::string find_root(const std::string& start, const std::string& marker) {
  std::string dir = start;
  for (int i = 0; i < 12; ++i) {
    if (exists_file(dir + "/" + marker)) return dir;
    size_t pos = dir.find_last_of('/');
    if (pos == std::string::npos || pos == 0) break;
    dir = dir.substr(0, pos);
  }
  return "";
}

std::vector<std::string> locate(const std::vector<std::string>& segs,
                                 const std::string& current_file) {
  std::vector<std::string> out;
  if (segs.empty()) return out;
  std::string base = dirname(current_file);
  std::string rest = join(std::vector<std::string>(segs.begin() + 1, segs.end()), "/");
  // std::* resolves against the bundled standard library.
  std::string repo = find_root(base, "stdlib/std/network.lk");
  if (segs[0] == "std" && !repo.empty()) {
    std::string tail = rest.empty() ? "" : "/" + rest;
    out.push_back(repo + "/stdlib/std" + tail + ".lk");
    out.push_back(repo + "/stdlib/std" + tail + "/mod.lk");
  }
  // Project-root resolution: relative to the importing file's directory,
  // then relative to the nearest `src/` directory.
  std::string path = join(segs, "/");
  out.push_back(base + "/" + path + ".lk");
  out.push_back(base + "/" + path + "/mod.lk");
  std::string src = dirname(base);  // e.g. examples/modules
  std::string src_dir = find_root(base, "project.yml");
  if (!src_dir.empty()) {
    out.push_back(src_dir + "/src/" + path + ".lk");
    out.push_back(src_dir + "/src/" + path + "/mod.lk");
  }
  // Installed third-party packages (.larkin-venv).
  if (!repo.empty()) {
    out.push_back(repo + "/.larkin-venv/packages/" + segs[0] + "/src/" +
                  rest + ".lk");
    out.push_back(repo + "/.larkin-venv/packages/" + segs[0] + "/src/mod.lk");
  }
  return out;
}

NodePtr load_module(const std::string& file, const std::vector<std::string>& segs) {
  bool ok = false;
  std::string source = read_file(file, ok);
  if (!ok) return nullptr;
  DiagnosticBag bag;
  MacroTable macros;
  std::string cleaned = preprocess(source, file, macros);
  std::vector<Token> tokens = expand_tokens(tokenize(cleaned, file, bag), macros);
  // Only the declaration surface is needed: the imported module is never
  // compiled here, so diagnostics/unsupported constructs in its bodies are
  // irrelevant to interface collection.
  ParseResult parsed = parse_source(tokens, file, join(segs, "::"));
  return parsed.module;
}

std::string type_name_of(const NodePtr& t) {
  if (!t) return "Any";
  if (t->kind == "TypeName") {
    std::string name = node_str(t, "name");
    auto quals = node_str_list(t, "qualifier");
    if (quals.empty()) return name;
    std::string full = join(quals, "::");
    return full + "::" + name;
  }
  return "Any";
}

void collect_exports(const NodePtr& module, const std::vector<std::string>& segs,
                     ImportedInterface& out, std::vector<std::string>& exports) {
  const std::string qualified = join(segs, "::");
  for (const NodePtr& d : node_list(module, "decls")) {
    const std::string& kind = d->kind;
    std::string name = node_str(d, "name");
    if (kind == "FnDecl" && !name.empty()) {
      exports.push_back(name);
      out.fn_types[qualified + "::" + name] = type_name_of(node_field_ptr(d, "ret"));
    } else if (kind == "ClassDecl" || kind == "StructDecl") {
      if (name.empty()) continue;
      exports.push_back(name);
      out.decl_kinds[name] = kind == "ClassDecl" ? "class" : "struct";
      std::vector<std::string> fields;
      if (NodePtr b = node_field_ptr(d, "base")) {
        auto it = out.struct_fields.find(node_str(b, "name"));
        if (it != out.struct_fields.end()) fields = it->second;
      }
      for (const NodePtr& f : node_list(d, "fields")) {
        std::string fn = node_str(f, "name");
        fields.push_back(fn);
        out.struct_field_types[name][fn] = type_name_of(node_field_ptr(f, "type"));
      }
      out.struct_fields[name] = fields;
      if (kind == "ClassDecl") {
        for (const NodePtr& m : node_list(d, "methods")) {
          std::string mn = node_str(m, "name");
          out.class_methods[name].insert(mn);
          out.method_ret[name + "::" + mn] = type_name_of(node_field_ptr(m, "ret"));
          if (node_bool(d, "is_team"))
            out.team_methods[mn] = qualified + "::" + name + "::" + mn;
        }
        if (NodePtr b = node_field_ptr(d, "base"))
          out.class_base[name] = node_str(b, "name");
      }
    } else if (kind == "EnumDecl") {
      if (name.empty()) continue;
      exports.push_back(name);
      out.decl_kinds[name] = "enum";
      std::vector<std::string> variants;
      for (const NodePtr& v : node_list(d, "variants"))
        variants.push_back(node_str(v, "name"));
      out.enum_variants[name] = variants;
      for (const NodePtr& m : node_list(d, "methods"))
        out.method_ret[name + "::" + node_str(m, "name")] =
            type_name_of(node_field_ptr(m, "ret"));
    } else if (kind == "ImplDecl") {
      NodePtr t = node_field_ptr(d, "type");
      std::string target = node_str(t, "name");
      auto quals = node_str_list(t, "qualifier");
      if (!quals.empty()) target = join(quals, "::") + "::" + target;
      for (const NodePtr& m : node_list(d, "methods")) {
        std::string mn = node_str(m, "name");
        out.impl_methods[target].insert(mn);
        out.method_ret[target + "::" + mn] = type_name_of(node_field_ptr(m, "ret"));
      }
    } else if (kind == "GlobalDecl") {
      exports.push_back(name);
    }
  }
}

}  // namespace

// Helper shared with checker.cpp: node_field returns NodeValue*, this unwraps
// a Node-typed field into its NodePtr.
NodePtr node_field_ptr(const NodePtr& node, const std::string& key) {
  const NodeValue* v = node_field(node, key);
  return v && v->kind == NodeValue::Kind::Node ? v->node : nullptr;
}

ImportedInterface resolve_imports(const NodePtr& module,
                                  const std::string& current_file) {
  ImportedInterface out;
  if (!module) return out;
  // The oracle passes relative file names; resolution needs an absolute
  // starting point to walk up to the repository / stdlib root.
  std::string abs_file = current_file;
  if (!abs_file.empty() && abs_file[0] != '/') {
    char cwd[4096];
    if (getcwd(cwd, sizeof(cwd))) abs_file = std::string(cwd) + "/" + abs_file;
  }
  for (const NodePtr& d : node_list(module, "decls")) {
    if (d->kind != "ImportDecl") continue;
    auto segs = node_str_list(d, "path");
    if (segs.empty()) continue;
    std::string qualified = join(segs, "::");
    std::string alias = node_str(d, "alias");
    // parser.cpp stores the flavour in the "kind" field; astdump renames it
    // to "import_kind" when serialising (Node::kind is already "ImportDecl").
    std::string kind = node_str(d, "kind");
    // Load the imported module once; keep its exported names for binding.
    std::string found;
    NodePtr imported;
    for (const auto& candidate : locate(segs, abs_file)) {
      if (!exists_file(candidate)) continue;
      NodePtr m = load_module(candidate, segs);
      if (m) { found = candidate; imported = m; break; }
    }
    std::vector<std::string> exports;
    if (imported) {
      out.qualified_modules.insert(qualified);
      collect_exports(imported, segs, out, exports);
    }
    if (imported) {
      // Module-namespace binding: `import util::math` -> `math::abs`.
      std::string module_name = alias.empty() ? segs.back() : alias;
      out.modules.insert(module_name);
      out.bindings[module_name] = qualified;
      out.qualified_modules.insert(qualified);
    } else if (!alias.empty()) {
      // `import util::text::greet as greeting` binds the item itself.
      out.bindings[alias] = qualified;
    }
    if (kind == "names" || kind == "from") {
      for (const NodePtr& item : node_list(d, "names")) {
        std::string n = node_str(item, "name");
        std::string a = node_str(item, "alias");
        std::string local = a.empty() ? n : a;
        out.bindings[local] = qualified + "::" + n;
      }
    } else if (kind == "all") {
      for (const auto& n : exports) out.bindings[n] = qualified + "::" + n;
    }
  }
  return out;
}

}  // namespace larkin

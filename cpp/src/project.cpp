// 1:1 C++ port (Phase 8 follow-up) of the project discovery and `.config.lk`
// task/entry surface from larkin/project.py and larkin/config_dsl.py.
#include "larkin/project.hpp"

#include <algorithm>
#include <cctype>
#include <dirent.h>
#include <cstdio>
#include <fstream>
#include <sstream>
#include <sys/stat.h>
#include <vector>

namespace larkin {
namespace {

bool exists(const std::string& p) {
  struct stat st {};
  return stat(p.c_str(), &st) == 0;
}
bool is_dir(const std::string& p) {
  struct stat st {};
  return stat(p.c_str(), &st) == 0 && S_ISDIR(st.st_mode);
}
std::string dirname_of(const std::string& p) {
  size_t s = p.find_last_of('/');
  if (s == std::string::npos) return ".";
  if (s == 0) return "/";
  return p.substr(0, s);
}
std::string join(const std::string& a, const std::string& b) {
  if (a.empty() || a == ".") return b;
  if (a.back() == '/') return a + b;
  return a + "/" + b;
}
std::string trim(const std::string& s) {
  size_t a = 0, b = s.size();
  while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
  while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
  return s.substr(a, b - a);
}
std::string unquote(std::string v) {
  v = trim(v);
  if (v.size() >= 2 && (v.front() == '"' || v.front() == '\'') &&
      v.back() == v.front())
    return v.substr(1, v.size() - 2);
  // Arrays and other non-scalar values are not needed by the CLI subset.
  if (!v.empty() && v.front() == '[') return "";
  return v;
}

// Minimal declarative-config reader: `key = value` / `key: value`,
// `section { ... }`, and `task { name { command = "..." } }` / `name = "cmd"`.
// It deliberately mirrors the Python DSL's accepted spellings, not its full
// type checker: the CLI only needs name/version/entry/output/tasks.
struct ConfigReader {
  std::string section;
  std::string subsection;   // task name while inside a named task block
  ProjectConfig& out;

  explicit ConfigReader(ProjectConfig& c) : out(c) {}

  void line(const std::string& raw) {
    std::string s = trim(raw);
    // Strip line comments (doc comments included) and separators.
    size_t c = s.find("//");
    if (c != std::string::npos) s = trim(s.substr(0, c));
    if (s.empty()) return;
    while (!s.empty() && (s.back() == ',' || s.back() == ';'))
      s = trim(s.substr(0, s.size() - 1));
    if (s.empty()) return;

    if (s == "}") {
      if (!subsection.empty()) subsection.clear();
      else section.clear();
      return;
    }
    size_t eq = s.find('=');
    if (eq == std::string::npos) eq = s.find(':');
    std::string key = eq == std::string::npos ? s : trim(s.substr(0, eq));
    std::string value = eq == std::string::npos ? "" : trim(s.substr(eq + 1));
    size_t brace = key.find('{');
    bool opens = brace != std::string::npos || s.back() == '{';
    if (brace != std::string::npos) key = trim(key.substr(0, brace));

    if (opens && key == "config") return;         // optional wrapper
    if (opens && !key.empty()) {
      if (section == "task" && subsection.empty()) {
        subsection = key;
        out.tasks[key] = TaskDef{};
      } else if (section.empty()) {
        section = key;
      }
      return;
    }
    if (eq == std::string::npos) return;

    if (section == "incremental") {
      if (key == "enabled") out.incremental_enabled = value == "true";
      else if (key == "cache_dir") out.cache_dir = unquote(value);
      return;
    }
    if (section == "compiler") {
      if (key == "target") out.compiler_target = unquote(value);
      return;
    }
    if (section == "bare") {
      if (key == "target") out.bare_target = unquote(value);
      else if (key == "qemu") out.bare_qemu = unquote(value);
      else if (key == "serial") out.bare_serial = unquote(value);
      return;
    }
    if (!subsection.empty()) {
      TaskDef& t = out.tasks[subsection];
      if (key == "command") t.command = unquote(value);
      else if (key == "description") t.description = unquote(value);
      return;
    }
    if (section == "task") {
      if (!key.empty() && !value.empty())
        out.tasks[key].command = unquote(value);
      return;
    }
    if (!section.empty()) return;   // compiler/format/test/... sections
    if (key == "name") out.name = unquote(value);
    else if (key == "version") out.version = unquote(value);
    else if (key == "entry") out.entry = unquote(value);
    else if (key == "output") out.output = unquote(value);
  }
};

void read_config(const std::string& path, ProjectConfig& out) {
  std::ifstream in(path);
  if (!in) { out.error = "cannot read " + path; return; }
  ConfigReader reader(out);
  std::string line;
  while (std::getline(in, line)) reader.line(line);
  out.config_path = path;
  out.found = true;
}

// project.yml compatibility view: only the flat `key: value` head is needed.
void read_yaml(const std::string& path, ProjectConfig& out) {
  std::ifstream in(path);
  if (!in) { out.error = "cannot read " + path; return; }
  std::string line;
  while (std::getline(in, line)) {
    std::string s = trim(line);
    if (s.empty() || s[0] == '#') continue;
    size_t c = s.find(':');
    if (c == std::string::npos) continue;
    std::string key = trim(s.substr(0, c));
    std::string value = unquote(s.substr(c + 1));
    if (key == "name") out.name = value;
    else if (key == "version") out.version = value;
    else if (key == "entry") out.entry = value;
    else if (key == "output") out.output = value;
  }
  out.config_path = path;
  out.found = true;
}

}  // namespace

bool is_dir_path(const std::string& path) {
  if (path.empty()) return true;
  if (path.back() == '/') return true;
  if (path == "." || path == "..") return true;
  return is_dir(path);
}

ProjectConfig load_project(const std::string& start) {
  ProjectConfig out;
  std::string dir = start.empty() ? "." : start;
  if (!is_dir(dir)) dir = dirname_of(dir);
  // Walk upwards, mirroring project.find_project's parent-chain search.
  for (int i = 0; i < 64; ++i) {
    // `.config.lk` is a suffix, not a filename: pick the first matching
    // file in name order, exactly like larkin/config_dsl.py.
    std::vector<std::string> cfgs;
    if (DIR* dp = opendir(dir.c_str())) {
      while (struct dirent* de = readdir(dp)) {
        std::string n = de->d_name;
        if (n.size() >= 10 &&
            n.compare(n.size() - 10, 10, ".config.lk") == 0)
          cfgs.push_back(join(dir, n));
      }
      closedir(dp);
    }
    std::sort(cfgs.begin(), cfgs.end());
    std::string cfg = cfgs.empty() ? "" : cfgs.front();
    std::string yml = join(dir, "project.yml");
    std::string main = join(dir, "src/main.lk");
    if (!cfg.empty() && exists(cfg)) { read_config(cfg, out); out.root = dir; break; }
    if (exists(yml)) { read_yaml(yml, out); out.root = dir; break; }
    if (exists(main)) {
      out.root = dir;
      out.config_path = main;
      out.found = true;
      break;
    }
    std::string parent = dirname_of(dir);
    if (parent == dir || parent.empty()) break;
    dir = parent;
  }
  if (!out.found) { out.error = "no project config found"; return out; }
  if (out.name.empty()) out.name = "larkin";
  if (out.entry.empty()) out.entry = "src/main.lk";
  if (out.output.empty()) out.output = "build/" + out.name;
  return out;
}

}  // namespace larkin

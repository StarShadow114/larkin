// 1:1 C++ port (Phase 8 follow-up) of larkin/project.py + config_dsl.py's
// project-discovery / task surface. Reads the authoritative `.config.lk`,
// with `project.yml` as the generated compatibility view, and resolves the
// project entry point for build / run / compile / task CLI commands.
#ifndef LARKIN_PROJECT_HPP
#define LARKIN_PROJECT_HPP

#include <map>
#include <string>

namespace larkin {

struct TaskDef {
  std::string command;
  std::string description;
};

struct ProjectConfig {
  std::string root;          // absolute-ish project root (as discovered)
  std::string config_path;   // which file was loaded
  std::string name;
  std::string version;
  std::string entry;         // config entry, or the discovered src/main.lk
  std::string output;        // config output, or build/<name>
  // Phase 9: incremental cache + bare-metal target surface of .config.lk.
  bool incremental_enabled = true;
  std::string cache_dir = ".larkin-cache";
  std::string compiler_target = "native";
  std::string bare_target = "bare-amd64";
  std::string bare_qemu;     // QEMU command with an {elf} placeholder
  std::string bare_serial = "com1";
  std::map<std::string, TaskDef> tasks;
  bool found = false;
  std::string error;
};

// Walk from `start` (file or directory) upwards looking for `.config.lk`,
// then `project.yml`, then `src/main.lk`. When `start` is empty, use cwd.
ProjectConfig load_project(const std::string& start);

// True when the path is a directory (or "." / ".." / ends with '/').
bool is_dir_path(const std::string& path);

}  // namespace larkin
#endif  // LARKIN_PROJECT_HPP

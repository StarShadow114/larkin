// 1:1 C++ port (Phase 9) of larkin/incremental.py::BuildCache and
// larkin/modules.py::source_hash.
//
// The C++ line keeps its own cache domain (compiler version string differs
// from the Python line) but mirrors the Python surface exactly: SHA-256 of
// raw source bytes, a manifest with format/compiler/units, per-unit records
// with key/source_hash/deps, and objects/<key>.json holding the compiled
// unit. W0611/W0612-style warnings are returned as reason strings.
#ifndef LARKIN_INCREMENTAL_HPP
#define LARKIN_INCREMENTAL_HPP

#include <map>
#include <string>
#include <vector>

#include "larkin/core.hpp"
#include "larkin/project.hpp"

namespace larkin {

std::string sha256_hex(const std::string& bytes);
std::string sha256_file(const std::string& path, bool& ok);

struct CacheStatus {
  std::string module;
  std::string key;
  std::string reason;  // "cache hit" / "no cached entry" / "source changed" ...
  bool hit = false;
  bool enabled = false;
};

class BuildCache {
 public:
  BuildCache(const ProjectConfig& config, std::string compiler_version);

  bool enabled() const { return enabled_; }
  const std::string& dir() const { return dir_; }

  std::string compute_key(
      const std::string& module, const std::string& source_hash,
      const std::map<std::string, std::string>& dep_interfaces) const;

  // Returns a W0611/W0612-style warning when the manifest is corrupt or
  // belongs to another compiler version; the caller prints it verbosely.
  std::string load_manifest();
  void save_manifest();

  const Json* unit_record(const std::string& module) const;
  void set_unit_record(const std::string& module, const std::string& key,
                       const std::string& source_hash,
                       const std::map<std::string, std::string>& deps);

  // Object files: {"format":1,"compiler":...,"unit":{"functions":[...]}}
  bool load_object(const std::string& key, std::vector<Json>& functions,
                   std::string& warning);
  void store_object(const std::string& key,
                    const std::vector<Json>& functions);

 private:
  std::string dir_;
  std::string manifest_path_;
  std::string compiler_version_;
  bool enabled_ = false;
  bool dirty_ = false;
  Json manifest_;
};

}  // namespace larkin
#endif  // LARKIN_INCREMENTAL_HPP

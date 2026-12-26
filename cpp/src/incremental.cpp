// 1:1 C++ port (Phase 9) of larkin/incremental.py::BuildCache.
#include "larkin/incremental.hpp"

#include <cstdio>
#include <cstring>
#include <fstream>
#include <sstream>
#include <sys/stat.h>

namespace larkin {
namespace {

constexpr int kCacheFormat = 1;

// ---- Minimal SHA-256 (FIPS 180-4), no third-party dependency -------------
struct Sha256 {
  uint32_t h[8] = {0x6a09e667u, 0xbb67ae85u, 0x3c6ef372u, 0xa54ff53au,
                   0x510e527fu, 0x9b05688cu, 0x1f83d9abu, 0x5be0cd19u};
  uint8_t buf[64] = {};
  size_t len = 0;
  uint64_t total = 0;

  static uint32_t rotr(uint32_t x, int n) { return (x >> n) | (x << (32 - n)); }
  void block(const uint8_t* p) {
    static const uint32_t k[64] = {
        0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,
        0x923f82a4u,0xab1c5ed5u,0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,
        0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,0xe49b69c1u,0xefbe4786u,
        0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
        0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,
        0x06ca6351u,0x14292967u,0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,
        0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,0xa2bfe8a1u,0xa81a664bu,
        0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
        0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,
        0x5b9cca4fu,0x682e6ff3u,0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,
        0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u};
    uint32_t w[64];
    for (int i = 0; i < 16; ++i)
      w[i] = (static_cast<uint32_t>(p[4*i]) << 24) |
             (static_cast<uint32_t>(p[4*i+1]) << 16) |
             (static_cast<uint32_t>(p[4*i+2]) << 8) |
             static_cast<uint32_t>(p[4*i+3]);
    for (int i = 16; i < 64; ++i) {
      uint32_t s0 = rotr(w[i-15],7) ^ rotr(w[i-15],18) ^ (w[i-15] >> 3);
      uint32_t s1 = rotr(w[i-2],17) ^ rotr(w[i-2],19) ^ (w[i-2] >> 10);
      w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    uint32_t a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],hh=h[7];
    for (int i = 0; i < 64; ++i) {
      uint32_t S1 = rotr(e,6) ^ rotr(e,11) ^ rotr(e,25);
      uint32_t ch = (e & f) ^ (~e & g);
      uint32_t t1 = hh + S1 + ch + k[i] + w[i];
      uint32_t S0 = rotr(a,2) ^ rotr(a,13) ^ rotr(a,22);
      uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
      uint32_t t2 = S0 + maj;
      hh=g; g=f; f=e; e=d+t1; d=c; c=b; b=a; a=t1+t2;
    }
    h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d;
    h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=hh;
  }
  void update(const uint8_t* data, size_t n) {
    total += n;
    while (n > 0) {
      size_t take = 64 - len < n ? 64 - len : n;
      std::memcpy(buf + len, data, take);
      len += take; data += take; n -= take;
      if (len == 64) { block(buf); len = 0; }
    }
  }
  std::string hex() {
    uint64_t bits = total * 8;
    uint8_t pad = 0x80;
    update(&pad, 1);
    uint8_t zero = 0;
    while (len != 56) update(&zero, 1);
    uint8_t tail[8];
    for (int i = 0; i < 8; ++i)
      tail[i] = static_cast<uint8_t>(bits >> (56 - 8 * i));
    update(tail, 8);
    static const char* digits = "0123456789abcdef";
    std::string out;
    for (int i = 0; i < 8; ++i)
      for (int b = 3; b >= 0; --b) {
        uint8_t byte = static_cast<uint8_t>(h[i] >> (8 * b));
        out += digits[byte >> 4];
        out += digits[byte & 15];
      }
    return out;
  }
};

std::string read_bytes(const std::string& path, bool& ok) {
  std::ifstream in(path, std::ios::binary);
  if (!in) { ok = false; return ""; }
  std::ostringstream ss;
  ss << in.rdbuf();
  ok = true;
  return ss.str();
}
void mkdir_p(const std::string& dir) {
  // `_atomic_write` in larkin/incremental.py uses mkdir(parents=True).
  for (size_t i = 1; i <= dir.size(); ++i)
    if (i == dir.size() || dir[i] == '/')
      mkdir(dir.substr(0, i).c_str(), 0755);
}
bool write_bytes(const std::string& path, const std::string& data) {
  size_t slash = path.find_last_of('/');
  if (slash != std::string::npos) mkdir_p(path.substr(0, slash));
  std::ofstream out(path, std::ios::binary | std::ios::trunc);
  if (!out) return false;
  out.write(data.data(), static_cast<std::streamsize>(data.size()));
  return out.good();
}
std::string join(const std::string& a, const std::string& b) {
  if (a.empty()) return b;
  if (a.back() == '/') return a + b;
  return a + "/" + b;
}
std::string json_str(const Json& j, const std::string& key,
                     const std::string& fallback = "") {
  const Json* v = j.get(key);
  return v && v->kind == Json::Kind::Str ? v->s : fallback;
}

}  // namespace

std::string sha256_hex(const std::string& bytes) {
  Sha256 s;
  s.update(reinterpret_cast<const uint8_t*>(bytes.data()), bytes.size());
  return s.hex();
}
std::string sha256_file(const std::string& path, bool& ok) {
  std::string raw = read_bytes(path, ok);
  if (!ok) return "";
  return sha256_hex(raw);
}

BuildCache::BuildCache(const ProjectConfig& config, std::string compiler_version)
    : compiler_version_(std::move(compiler_version)), enabled_(config.incremental_enabled) {
  std::string base = config.cache_dir.empty() ? ".larkin-cache" : config.cache_dir;
  if (!base.empty() && base[0] != '/' && config.root != ".")
    base = join(config.root, base);
  // The C++ line keeps a separate cache domain so its manifest never
  // overwrites the Python line's (one language, two compilers, one oracle).
  dir_ = join(base, "cpp");
  manifest_path_ = join(dir_, "manifest.json");
  manifest_ = Json::object();
  manifest_.add("format", Json::integer(kCacheFormat));
  manifest_.add("compiler", Json::string(compiler_version_));
  manifest_.add("units", Json::object());
}

std::string BuildCache::compute_key(
    const std::string& module, const std::string& source_hash,
    const std::map<std::string, std::string>& dep_interfaces) const {
  std::string payload = "larkin-cache-cpp-v1\n" + module + "\n" +
                        compiler_version_ + "\n" + source_hash;
  for (const auto& kv : dep_interfaces)
    payload += "\n" + kv.first + "=" + kv.second;
  return sha256_hex(payload);
}

std::string BuildCache::load_manifest() {
  if (!enabled_) return "";
  std::ifstream in(manifest_path_);
  if (!in) return "";
  bool ok = false;
  Json raw = parse_json(std::string(std::istreambuf_iterator<char>(in),
                                    std::istreambuf_iterator<char>()), ok);
  if (!ok || raw.kind != Json::Kind::Object) {
    std::remove(manifest_path_.c_str());
    return "W0611: manifest.json corrupt";
  }
  const Json* fmt = raw.get("format");
  if (!fmt || fmt->kind != Json::Kind::Int || fmt->i != kCacheFormat)
    return "W0612: cache format changed; full rebuild";
  if (json_str(raw, "compiler") != compiler_version_)
    return "W0612: compiler version changed; full rebuild";
  const Json* units = raw.get("units");
  if (!units || units->kind != Json::Kind::Object)
    return "W0611: manifest units corrupt";
  // Keep our own header, adopt the unit records (same as Python's loader).
  Json fresh = Json::object();
  fresh.add("format", Json::integer(kCacheFormat));
  fresh.add("compiler", Json::string(compiler_version_));
  fresh.add("units", *units);
  manifest_ = std::move(fresh);
  return "";
}

void BuildCache::save_manifest() {
  if (!enabled_ || !dirty_) return;
  write_bytes(manifest_path_, manifest_.dump(2) + "\n");
  dirty_ = false;
}

const Json* BuildCache::unit_record(const std::string& module) const {
  const Json* units = manifest_.get("units");
  if (!units || units->kind != Json::Kind::Object) return nullptr;
  for (const auto& kv : units->obj)
    if (kv.first == module && kv.second.kind == Json::Kind::Object)
      return &kv.second;
  return nullptr;
}

void BuildCache::set_unit_record(
    const std::string& module, const std::string& key,
    const std::string& source_hash,
    const std::map<std::string, std::string>& deps) {
  Json rec = Json::object();
  rec.add("key", Json::string(key));
  rec.add("source_hash", Json::string(source_hash));
  Json d = Json::object();
  for (const auto& kv : deps) d.add(kv.first, Json::string(kv.second));
  rec.add("deps", std::move(d));
  Json units = *manifest_.get("units");
  Json next = Json::object();
  for (const auto& kv : units.obj)
    if (kv.first != module) next.add(kv.first, kv.second);
  next.add(module, std::move(rec));
  Json fresh = Json::object();
  fresh.add("format", Json::integer(kCacheFormat));
  fresh.add("compiler", Json::string(compiler_version_));
  fresh.add("units", std::move(next));
  manifest_ = std::move(fresh);
  dirty_ = true;
}

bool BuildCache::load_object(const std::string& key,
                             std::vector<Json>& functions,
                             std::string& warning) {
  if (!enabled_) return false;
  std::string path = join(join(dir_, "objects"), key + ".json");
  bool ok = false;
  std::string raw = read_bytes(path, ok);
  if (!ok) return false;
  bool parsed = false;
  Json j = parse_json(raw, parsed);
  if (!parsed || j.kind != Json::Kind::Object ||
      json_str(j, "compiler") != compiler_version_) {
    std::remove(path.c_str());
    warning = "W0611: cached object missing or corrupt";
    return false;
  }
  const Json* unit = j.get("unit");
  if (!unit || unit->kind != Json::Kind::Object) {
    std::remove(path.c_str());
    warning = "W0611: cached object missing or corrupt";
    return false;
  }
  const Json* arr = unit->get("functions");
  if (!arr || arr->kind != Json::Kind::Array) {
    std::remove(path.c_str());
    warning = "W0611: cached object missing or corrupt";
    return false;
  }
  functions = arr->arr;
  return true;
}

void BuildCache::store_object(const std::string& key,
                              const std::vector<Json>& functions) {
  if (!enabled_) return;
  Json unit = Json::object();
  Json arr = Json::array();
  for (const Json& f : functions) arr.push(f);
  unit.add("functions", std::move(arr));
  Json j = Json::object();
  j.add("format", Json::integer(kCacheFormat));
  j.add("compiler", Json::string(compiler_version_));
  j.add("unit", std::move(unit));
  write_bytes(join(join(dir_, "objects"), key + ".json"), j.dump(2) + "\n");
}

}  // namespace larkin

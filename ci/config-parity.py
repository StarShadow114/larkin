#!/usr/bin/env python3
"""Configuration single-source parity gate (Phase 7).

`.config.lk` is the project's authoritative config; `spec/config-schema.yml`
is the authoritative key set. `project.yml` and `larkin/config_keys_gen.py`
are derived files. This script fails if any of them drift, or if the config
uses a key the schema does not declare.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

_gen_path = ROOT / "tools" / "gen-config-spec.py"
_spec = importlib.util.spec_from_file_location("gen_config_spec", _gen_path)
gen = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(gen)


def main() -> int:
    outputs = {gen.KEYS: gen.gen_keys(), gen.YAML: gen.gen_yaml()}
    stale = [p.relative_to(ROOT).as_posix() for p, text in outputs.items()
             if not p.exists() or p.read_text(encoding="utf-8") != text]
    if stale:
        print("FAIL derived config files are stale: " + ", ".join(stale),
              file=sys.stderr)
        print("Run python3 tools/gen-config-spec.py", file=sys.stderr)
        return 1

    from larkin import config_dsl
    from larkin.yamlparse import parse_yaml
    schema = parse_yaml((ROOT / "spec" / "config-schema.yml").read_text(
        encoding="utf-8"))
    known = {k["name"] for k in schema["keys"]}
    sections = set(schema["sections"])
    data, issues = config_dsl.parse_lkc((ROOT / "larkin.config.lk").read_text(
        encoding="utf-8"))
    if issues:
        print(f"FAIL *.config.lk: {issues[0].message}", file=sys.stderr)
        return 1
    unknown = sorted(set(data) - known)
    if unknown:
        print("FAIL *.config.lk uses undeclared keys: " + ", ".join(unknown),
              file=sys.stderr)
        return 1
    for name, body in data.items():
        if isinstance(body, dict) and name in sections:
            extra = sorted(set(body) - set(schema["sections"][name]))
            # `task` entries are named tasks, not section keys.
            if name != "task" and extra:
                print(f"FAIL *.config.lk section `{name}` has undeclared "
                      "keys: " + ", ".join(extra), file=sys.stderr)
                return 1

    # The DSL must consume the generated key table, not a hand-written copy.
    dsl_src = (ROOT / "larkin" / "config_dsl.py").read_text(encoding="utf-8")
    if "from .config_keys_gen import" not in dsl_src:
        print("FAIL config_dsl.py no longer imports the generated key table",
              file=sys.stderr)
        return 1

    # Loading the project must pick a `*.config.lk` file as the authoritative path.
    from larkin import project
    from larkin.diag import DiagnosticBag
    cfg = project.load_project(ROOT, DiagnosticBag())
    if cfg.config_path is None or not cfg.config_path.name.endswith(".config.lk"):
        print(f"FAIL project loader chose {cfg.config_path}, expected a *.config.lk suffix",
              file=sys.stderr)
        return 1
    if cfg.name != "larkin" or cfg.compiler.optimization != 2:
        print("FAIL *.config.lk did not load with the expected values",
              file=sys.stderr)
        return 1

    print(f"config parity: {len(known)} schema keys, {len(sections)} sections, "
          f"{len(data)} keys in the *.config.lk config, project.yml generated")
    print("config parity check passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

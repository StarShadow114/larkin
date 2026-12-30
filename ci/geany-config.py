#!/usr/bin/env python3
"""Verify the Geany integration against the authoritative keyword table.

Checks that the custom filetypes, geany-lsp configuration and snippets are
internally consistent, that keywords come from the VSCode grammar (the single
source of truth for the 0.2.5 syntax surface), and that install.sh produces a
working configuration in an isolated config directory.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GEANY = ROOT / "editors/geany"
GRAMMAR = ROOT / "editors/vscode/syntaxes/larkin.tmLanguage.json"

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    if not condition:
        failures.append(message)


def raw(path: Path) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser()
    parser.optionxform = str  # snippets keys are case-sensitive-ish
    parser.read(path, encoding="utf-8")
    return parser


def keyword_groups() -> dict[str, set[str]]:
    data = json.loads(GRAMMAR.read_text(encoding="utf-8"))
    groups: dict[str, set[str]] = {}
    for rule in data["repository"].values():
        for pattern in rule.get("patterns", []):
            name = pattern.get("name", "")
            match = re.search(r"\(\?:([^()]+)\)\\b", pattern.get("match", ""))
            if "keyword" in name and match:
                groups[name] = set(match.group(1).split("|"))
    required = {
        "keyword.declaration.larkin", "keyword.control.larkin",
        "keyword.control.async.larkin", "keyword.operator.word.larkin",
        "keyword.operator.bounds.larkin",
    }
    check(required <= set(groups), f"grammar keyword groups missing: {required - set(groups)}")
    return groups


def main() -> int:
    groups = keyword_groups()
    primary_expected = (groups.get("keyword.declaration.larkin", set())
                        | groups.get("keyword.control.larkin", set()))
    secondary_expected = (groups.get("keyword.control.async.larkin", set())
                          | groups.get("keyword.operator.word.larkin", set())
                          | groups.get("keyword.operator.bounds.larkin", set()))

    # --- filetype registration -------------------------------------------
    ext = raw(GEANY / "filetype_extensions.conf")
    check(ext.has_section("Extensions"), "filetype_extensions.conf: [Extensions] missing")
    patterns = ext.get("Extensions", "Larkin", fallback="")
    for suffix in ("*.lk", "*.lks", "*.config.lk"):
        check(suffix in patterns, f"Larkin extension binding missing {suffix}")
    check(ext.get("Extensions", "LarkinHeader", fallback="").find("*.lki") >= 0,
          "LarkinHeader extension binding missing *.lki")
    check("Larkin" in ext.get("Groups", "Programming", fallback=""),
          "Larkin not listed in the Programming group")

    # --- custom filetype --------------------------------------------------
    ft = raw(GEANY / "filedefs/filetypes.Larkin.conf")
    check(ft.has_section("styling=C"), "filetypes.Larkin.conf: [styling=C] missing")
    check(ft.get("settings", "lexer_filetype", fallback="") == "C",
          "filetypes.Larkin.conf: lexer_filetype must be C")
    check(ft.get("settings", "extension", fallback="") == "lk",
          "filetypes.Larkin.conf: default extension must be lk")
    check(ft.get("settings", "comment_single", fallback="") == "//",
          "filetypes.Larkin.conf: comment_single must be //")
    for section in ("keywords", "settings", "indentation", "build_settings"):
        check(ft.has_section(section), f"filetypes.Larkin.conf: [{section}] missing")

    primary = set(ft.get("keywords", "primary", fallback="").split())
    secondary = set(ft.get("keywords", "secondary", fallback="").split())
    types = set(ft.get("keywords", "typedefs", fallback="").split())
    check(primary == primary_expected,
          f"primary keywords differ from grammar: extra={primary - primary_expected}, "
          f"missing={primary_expected - primary}")
    check(secondary == secondary_expected,
          f"secondary keywords differ from grammar: extra={secondary - secondary_expected}, "
          f"missing={secondary_expected - secondary}")
    for builtin in ("Int", "Str", "Bool", "Float", "Void", "Any"):
        check(builtin in types, f"typedefs missing builtin type {builtin}")

    header = raw(GEANY / "filedefs/filetypes.LarkinHeader.conf")
    check(header.has_section("styling=C"), "filetypes.LarkinHeader.conf: [styling=C] missing")
    check(header.get("settings", "lexer_filetype", fallback="") == "C",
          "filetypes.LarkinHeader.conf: lexer_filetype must be C")

    # --- LSP client -------------------------------------------------------
    lsp = raw(GEANY / "plugins/lsp/lsp.conf")
    for section in ("all", "Larkin", "LarkinHeader"):
        check(lsp.has_section(section), f"lsp.conf: [{section}] missing")
    check(lsp.get("all", "enable_by_default", fallback="") == "true",
          "lsp.conf: [all] enable_by_default must be true")
    check(lsp.get("all", "autocomplete_enable", fallback="") == "true",
          "lsp.conf: [all] autocomplete_enable must be true")
    cmd = lsp.get("Larkin", "cmd", fallback="")
    check(cmd == "@LARKIN_REPO@/tools/larkin-lsp",
          f"lsp.conf: [Larkin] cmd must use the @LARKIN_REPO@ template, got {cmd!r}")
    check(lsp.get("Larkin", "use_without_project", fallback="") == "true",
          "lsp.conf: [Larkin] use_without_project must be true")
    check(lsp.get("Larkin", "autocomplete_enable", fallback="") == "true",
          "lsp.conf: [Larkin] autocomplete_enable must be true")
    check(lsp.get("LarkinHeader", "cmd", fallback="").endswith("tools/larkin-lsp"),
          "lsp.conf: [LarkinHeader] cmd must start the Larkin language server")
    check((ROOT / "tools/larkin-lsp").is_file(), "tools/larkin-lsp launcher missing")

    # --- snippets ---------------------------------------------------------
    snippets = raw(GEANY / "snippets.conf")
    check(snippets.has_section("Larkin"), "snippets.conf: [Larkin] missing")
    keys = snippets.options("Larkin") if snippets.has_section("Larkin") else []
    check(len(keys) >= 10, f"snippets.conf: expected >= 10 snippets, got {len(keys)}")
    for key in keys:
        value = snippets.get("Larkin", key)
        check(value.strip() != "", f"snippets.conf: empty snippet {key}")
        check(not value.startswith(" "), f"snippets.conf: {key} starts with a space")
    for keyword in ("fn", "let", "match", "class", "struct", "impl", "config"):
        check(keyword in keys, f"snippets.conf: missing snippet for {keyword}")

    # --- install.sh in an isolated config dir -----------------------------
    with tempfile.TemporaryDirectory() as tmp:
        dest = Path(tmp) / "geany"
        env = dict(os.environ, GEANY_CONFIG_DIR=str(dest))
        result = subprocess.run(["sh", str(GEANY / "install.sh")],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        check(result.returncode == 0,
              f"install.sh failed: {result.stderr.strip()}")
        installed = dest / "plugins/lsp/lsp.conf"
        check(installed.is_file(), "install.sh did not create plugins/lsp/lsp.conf")
        if installed.is_file():
            text = installed.read_text(encoding="utf-8")
            check("@LARKIN_REPO@" not in text,
                  "install.sh left an unresolved @LARKIN_REPO@ placeholder")
            conf = configparser.RawConfigParser()
            conf.read(installed, encoding="utf-8")
            resolved = conf.get("Larkin", "cmd", fallback="")
            check(resolved == f"{ROOT}/tools/larkin-lsp",
                  f"install.sh resolved cmd incorrectly: {resolved!r}")
            check(Path(resolved).is_file(), "resolved LSP launcher does not exist")
        for rel in ("filetype_extensions.conf", "filedefs/filetypes.Larkin.conf",
                    "filedefs/filetypes.LarkinHeader.conf", "snippets.conf"):
            check((dest / rel).is_file(), f"install.sh did not create {rel}")
            if (dest / rel).is_file():
                check((dest / rel).read_bytes() == (GEANY / rel).read_bytes(),
                      f"install.sh altered {rel}")
        # Idempotency: a second run must not produce backup files.
        subprocess.run(["sh", str(GEANY / "install.sh")], cwd=ROOT, env=env,
                       capture_output=True, text=True, check=True)
        backups = list(dest.rglob("*.larkin-backup"))
        check(not backups, f"install.sh is not idempotent: {backups}")

    if failures:
        for failure in failures:
            print(f"  FAIL {failure}", file=sys.stderr)
        print(f"Geany configuration check failed ({len(failures)} problem(s))",
              file=sys.stderr)
        return 1
    print(f"Geany configuration ok ({len(primary)} primary + {len(secondary)} "
          f"secondary keywords, {len(types)} types, {len(keys)} snippets, "
          f"LSP + install verified)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Nestle — the official Larkin bytecode obfuscator (v0.2.2).

Nestle is a *deterrence* layer, not cryptography.  It:

* strips debug information (source paths, line tables and local names),
* mangles every user function name consistently (calls, function constants,
  class method tables, initializers and the entry point),
* optionally appends dead junk functions, and
* asks :mod:`larkin.lko` to encrypt the compressed payload.

FlowerLarkin (``larkin decompile``) can read Nestle containers because the
container must remain executable; the symbol map is stored in the header so a
decompiler can restore readable names.  Never use Nestle to protect secrets.
"""

from __future__ import annotations

import copy
from typing import Any, Mapping

from . import bytecode

__all__ = ["nestle_bundle"]

_JUNK_BODY = [
    [bytecode.OP_NIL],
    [bytecode.OP_POP],
    [bytecode.OP_RETURN],
]


def _rename_function_refs(unit: dict[str, Any], mapping: Mapping[str, str]) -> None:
    for function in unit.get("functions") or []:
        name = function.get("name")
        if name in mapping:
            function["name"] = mapping[name]
        for const in function.get("consts") or []:
            if const.get("t") == "fn" and const.get("v") in mapping:
                const["v"] = mapping[const["v"]]
        for instruction in function.get("code") or []:
            if instruction and instruction[0] == bytecode.OP_CALL:
                target = instruction[1]
                if target in mapping:
                    instruction[1] = mapping[target]
    init_function = unit.get("init_function")
    if init_function in mapping:
        unit["init_function"] = mapping[init_function]
    for layout in (unit.get("classes") or {}).values():
        methods = layout.get("methods") or {}
        for method_name, target in list(methods.items()):
            if target in mapping:
                methods[method_name] = mapping[target]
    for entry in unit.get("globals") or []:
        thunk = entry.get("thunk")
        if thunk in mapping:
            entry["thunk"] = mapping[thunk]


def nestle_bundle(
    bundle: Mapping[str, Any],
    *,
    strip_debug: bool = True,
    mangle: bool = True,
    junk: bool = True,
    junk_count: int = 1,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return ``(obfuscated_bundle, symbols)``.

    ``symbols`` maps each mangled function name back to its original name and is
    stored in the LKO header by the caller.
    """
    new = copy.deepcopy(dict(bundle))
    modules = new.get("modules") or []
    user_functions = sorted(
        function.get("name")
        for module in modules
        for function in (module.get("functions") or [])
        if isinstance(function.get("name"), str) and function["name"]
    )
    def _mangled(name: str, index: int) -> str:
        module, sep, _short = name.rpartition("::")
        opaque = f"_n{index:04x}"
        return f"{module}{sep}{opaque}" if sep else opaque

    mapping = {
        name: _mangled(name, index)
        for index, name in enumerate(user_functions)
    } if mangle else {name: name for name in user_functions}
    symbols = {mangled: original for original, mangled in mapping.items()}

    for module in modules:
        _rename_function_refs(module, mapping)
        for function in module.get("functions") or []:
            if strip_debug:
                function["file"] = ""
                function["lines"] = [[0, 0] for _ in function.get("code") or []]
                function["local_names"] = []
    entry_function = new.get("entry_function")
    entry_module = str(new.get("entry") or "")
    entry_qualified = (
        f"{entry_module}::{entry_function}"
        if entry_module and entry_function
        else str(entry_function or "")
    )
    if entry_qualified in mapping:
        new["entry_function"] = mapping[entry_qualified].rpartition("::")[2]
    new["init_functions"] = [
        mapping.get(name, name) for name in (new.get("init_functions") or [])
    ]
    for layout in (new.get("classes") or {}).values():
        methods = layout.get("methods") or {}
        for method_name, target in list(methods.items()):
            if target in mapping:
                methods[method_name] = mapping[target]
    for entry in new.get("globals") or []:
        thunk = entry.get("thunk")
        if thunk in mapping:
            entry["thunk"] = mapping[thunk]

    if junk and modules:
        target = modules[0]
        existing = {function.get("name") for function in target.get("functions") or []}
        module_name = str(target.get("module") or "")
        for _ in range(max(0, junk_count)):
            suffix = 0
            candidate_prefix = f"{module_name}::" if module_name else ""
            while f"{candidate_prefix}_j{suffix:04x}" in existing:
                suffix += 1
            junk_name = (
                f"{module_name}::_j{suffix:04x}"
                if module_name
                else f"_j{suffix:04x}"
            )
            existing.add(junk_name)
            target.setdefault("functions", []).append(
                {
                    "name": junk_name,
                    "file": "",
                    "params": 0,
                    "locals": 0,
                    "consts": [],
                    "code": [list(instruction) for instruction in _JUNK_BODY],
                    "lines": [[0, 0] for _ in _JUNK_BODY],
                    "handlers": [],
                    "local_names": [],
                }
            )
            symbols[junk_name] = "<nestle junk>"
    bytecode.validate_bundle(new)
    return new, symbols

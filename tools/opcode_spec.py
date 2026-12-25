#!/usr/bin/env python3
"""Shared reader for the single-source-of-truth bytecode ISA.

``spec/opcodes.yml`` declares the instruction set. This module loads it and
*derives* everything else by inspecting the actual implementations:

* the Python VM's ``OPCODE_NAMES`` / ``OPCODE_OPERANDS`` tables;
* the C++ code generator's ``enum Op``;
* the ``case N:`` labels of ``cpp/src/elf.cpp``'s ``Translator::run``.

Nothing about "what the AOT supports" is hand-maintained: ``coverage()``
computes the gap from source text, so adding an opcode to the spec or a case
to the translator updates the report automatically.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SPEC = ROOT / "spec" / "opcodes.yml"
VM_BYTECODE = ROOT / "larkin" / "bytecode.py"
CPP_CODEGEN = ROOT / "cpp" / "src" / "codegen.cpp"
CPP_HEADER = ROOT / "cpp" / "include" / "larkin" / "opcodes_gen.hpp"
CPP_ELF = ROOT / "cpp" / "src" / "elf.cpp"

LAYERS = ("L0", "L1", "L2")
LAYER_TITLE = {
    "L0": ("Integer, control flow and calls", "整数、控制流与调用"),
    "L1": ("Aggregates, globals and allocation", "聚合类型、全局量与分配"),
    "L2": ("Runtime services (traits, closures, exceptions, async)",
           "运行时服务（trait、闭包、异常、async）"),
}


def load_spec() -> dict:
    from larkin.yamlparse import parse_yaml
    data = parse_yaml(SPEC.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "opcodes" not in data:
        raise ValueError("spec/opcodes.yml: expected a top-level `opcodes` list")
    entries = data["opcodes"]
    ids: set[int] = set()
    names: set[str] = set()
    for op in entries:
        if op["id"] in ids:
            raise ValueError(f"duplicate opcode id {op['id']}")
        if op["name"] in names:
            raise ValueError(f"duplicate opcode name {op['name']}")
        if op["layer"] not in LAYERS:
            raise ValueError(f"bad layer {op['layer']} for {op['name']}")
        ids.add(op["id"])
        names.add(op["name"])
    return {"version": data.get("version", 1), "opcodes": entries}


def by_name(spec: dict) -> dict[str, dict]:
    return {o["name"]: o for o in spec["opcodes"]}


def vm_tables() -> tuple[dict[int, str], dict[int, tuple[str, ...]]]:
    """Import the real VM module; never parse its constants by hand."""
    from larkin import bytecode as b
    return dict(b.OPCODE_NAMES), dict(b.OPCODE_OPERANDS)


_CASE_RE = re.compile(r"\bcase\s+(\d+)\s*:")
_ASSIGN_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=\s*(\d+)\s*,?")


def codegen_ops() -> dict[str, int]:
    """The C++ emitter's opcode enum.

    Since Phase 7 it comes from the generated header, so the emitter cannot
    drift from `spec/opcodes.yml`; older snapshots declared `enum Op` inside
    `codegen.cpp`, which is still accepted for comparison.
    """
    source = CPP_HEADER if CPP_HEADER.is_file() else CPP_CODEGEN
    text = source.read_text(encoding="utf-8")
    m = re.search(r"enum\s+Op(?:\s*:\s*int)?\s*\{(.*?)\};", text, re.S)
    if not m:
        raise ValueError(f"{source}: no `enum Op` found")
    out: dict[str, int] = {}
    for line in m.group(1).splitlines():
        for name, num in _ASSIGN_RE.findall(line):
            out[name] = int(num)
    return out


def translator_ops() -> set[int]:
    """Case labels inside `struct Translator` (the AOT opcode dispatcher)."""
    text = CPP_ELF.read_text(encoding="utf-8")
    m = re.search(r"struct Translator \{(.*?)\n\};", text, re.S)
    if not m:
        raise ValueError("cpp/src/elf.cpp: no `struct Translator` found")
    return {int(n) for n in _CASE_RE.findall(m.group(1))}


def coverage() -> dict:
    """Compute the VM ↔ spec ↔ AOT parity picture from source text."""
    spec = load_spec()
    names, operands = vm_tables()
    cg = codegen_ops()
    aot = translator_ops()
    spec_by_id = {o["id"]: o for o in spec["opcodes"]}
    return {
        "spec": spec,
        "vm_names": names,
        "vm_operands": operands,
        "codegen": cg,
        "aot": aot,
        "spec_by_id": spec_by_id,
    }


def check() -> list[str]:
    """Hard invariants. An empty list means the single source is in sync."""
    c = coverage()
    spec, names, operands = c["spec"], c["vm_names"], c["vm_operands"]
    cg, aot = c["codegen"], c["aot"]
    problems: list[str] = []
    spec_by_id = {o["id"]: o for o in spec["opcodes"]}
    spec_by_name = by_name(spec)

    if set(names) != set(spec_by_id):
        only_vm = sorted(set(names) - set(spec_by_id))
        only_spec = sorted(set(spec_by_id) - set(names))
        if only_vm:
            problems.append("VM has opcodes missing from spec/opcodes.yml: "
                            + ", ".join(f"{i}:{names[i]}" for i in only_vm))
        if only_spec:
            problems.append("spec/opcodes.yml has opcodes missing from the VM: "
                            + ", ".join(f"{i}:{spec_by_id[i]['name']}" for i in only_spec))
    for i, name in names.items():
        if i in spec_by_id and spec_by_id[i]["name"] != name:
            problems.append(f"opcode {i}: VM says {name}, spec says {spec_by_id[i]['name']}")
    for i, ops in operands.items():
        if i in spec_by_id:
            want = tuple(spec_by_id[i]["operands"])
            if tuple(ops) != want:
                problems.append(f"{name_of(spec_by_id, i)}: operands VM={ops} spec={want}")
    for name, num in cg.items():
        if name not in spec_by_name:
            problems.append(f"codegen.cpp enum has unknown opcode {name}={num}")
        elif spec_by_name[name]["id"] != num:
            problems.append(f"codegen.cpp {name}={num} but spec says "
                            f"{spec_by_name[name]['id']}")
    # AOT must never claim an opcode the spec does not declare.
    for i in sorted(aot - set(spec_by_id)):
        problems.append(f"Translator handles undeclared opcode {i}")
    # L0 is the contract: every required L0 opcode must be in the AOT dispatcher.
    for o in spec["opcodes"]:
        if o["aot_required"] and o["id"] not in aot:
            problems.append(f"required L0 opcode {o['name']}({o['id']}) "
                            "has no Translator case")
    return problems


def name_of(spec_by_id: dict, i: int) -> str:
    return spec_by_id.get(i, {}).get("name", f"opcode {i}")


def stats(c: dict | None = None) -> dict:
    c = c or coverage()
    ops = c["spec"]["opcodes"]
    return {
        "total": len(ops),
        "aot": len(c["aot"]),
        "gap": len(ops) - len(c["aot"]),
        "required": sum(1 for o in ops if o["aot_required"]),
        "l0": sum(1 for o in ops if o["layer"] == "L0"),
        "l1": sum(1 for o in ops if o["layer"] == "L1"),
        "l2": sum(1 for o in ops if o["layer"] == "L2"),
    }

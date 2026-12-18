"""FlowerLarkin — the official best-effort Larkin decompiler (v0.2.2).

Input is a linked program bundle (usually loaded from an ``.lko`` container).
Output is a readable pseudo-source reconstruction: symbolic expressions are
rebuilt from the stack machine, calls/globals/fields are named, and control
flow is shown with labels.  It is intentionally a *decompiler*, not a
round-trippable source generator: loops and pattern matches appear as labels and
branches because bytecode alone has no source structure.

``decompile_bundle(bundle, assembly=True)`` emits the exact bytecode listing
instead, which is useful when source-like output is not required.
"""

from __future__ import annotations

from typing import Any, Mapping

from . import __version__, bytecode
from .bytecode import Function

__all__ = ["decompile_bundle"]

_BINOPS = {
    bytecode.OP_ADD: "+",
    bytecode.OP_SUB: "-",
    bytecode.OP_MUL: "*",
    bytecode.OP_DIV: "/",
    bytecode.OP_MOD: "%",
    bytecode.OP_POW: "**",
    bytecode.OP_EQ: "==",
    bytecode.OP_NE: "!=",
    bytecode.OP_LT: "<",
    bytecode.OP_LE: "<=",
    bytecode.OP_GT: ">",
    bytecode.OP_GE: ">=",
    bytecode.OP_BITAND: "&",
    bytecode.OP_BITOR: "|",
    bytecode.OP_BITXOR: "^",
    bytecode.OP_SHL: "<<",
    bytecode.OP_SHR: ">>",
    bytecode.OP_LADD: "+",
    bytecode.OP_LSUB: "-",
    bytecode.OP_LMUL: "*",
    bytecode.OP_LDIV: "/",
    bytecode.OP_LMOD: "%",
    bytecode.OP_LPOW: "**",
    bytecode.OP_LBITAND: "&",
    bytecode.OP_LBITOR: "|",
    bytecode.OP_LBITXOR: "^",
    bytecode.OP_LSHL: "<<",
    bytecode.OP_LSHR: ">>",
}

_UNARY = {
    bytecode.OP_NEG: "-",
    bytecode.OP_LNEG: "-",
    bytecode.OP_NOT: "!",
    bytecode.OP_BITNOT: "~",
    bytecode.OP_LBITNOT: "~",
}

_VOID_BUILTINS = {
    "print", "println", "eprintln", "push", "panic", "assert",
    "__with_enter", "__with_exit", "mem_free", "mem_write",
    "_fs_write", "_fs_close", "_fs_remove", "_fs_mkdir", "_setenv",
    "_chdir", "_exit", "_py_exec", "_py_setattr",
}


def _const_text(const: Mapping[str, Any], names: Mapping[str, str]) -> str:
    kind = const.get("t")
    value = const.get("v")
    if kind == "str":
        escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    if kind == "char":
        return repr(chr(value)) if isinstance(value, int) else repr(value)
    if kind == "fn":
        return f"<fn {names.get(str(value), str(value))}>"
    if kind == "nil":
        return "nil"
    return repr(value)


def _short(name: str) -> str:
    return name.rpartition("::")[2]


def _decompile_function(
    function: Function,
    names: Mapping[str, str],
    indent: str = "    ",
) -> list[str]:
    local_names = list(function.local_names)
    params = [
        local_names[index] if index < len(local_names) else f"arg{index}"
        for index in range(function.params)
    ]
    for index in range(len(local_names), function.locals):
        local_names.append(
            params[index] if index < function.params else f"local{index}"
        )
    for index in range(function.params):
        if index < len(local_names) and not local_names[index]:
            local_names[index] = params[index]
    lines = [
        f"fn {names.get(function.name, _short(function.name))}"
        f"({', '.join(f'{name}: Any' for name in params)}) -> Any {{"
    ]
    stack: list[str] = []
    declared: set[int] = set()
    temp_index = 0
    emitted_return = False
    labels = {
        instruction[1]
        for instruction in function.code
        if instruction
        and instruction[0] in (
            bytecode.OP_JUMP,
            bytecode.OP_JUMP_IF_FALSE,
            bytecode.OP_JUMP_IF_TRUE,
            bytecode.OP_JUMP_IF_NOT_NIL,
            bytecode.OP_ITER_NEXT,
        )
        and len(instruction) > 1
    }

    def pop() -> str:
        return stack.pop() if stack else "?"

    def emit(text: str) -> None:
        lines.append(indent + text)

    for index, instruction in enumerate(function.code):
        if index in labels:
            lines.append(f"L{index}:")
        op = instruction[0]
        operands = instruction[1:]
        if op == bytecode.OP_CONST:
            stack.append(_const_text(function.consts[operands[0]], names))
        elif op == bytecode.OP_NIL:
            stack.append("nil")
        elif op == bytecode.OP_POP:
            value = pop()
            if value not in ("?", "nil"):
                emit(f"{value};")
        elif op == bytecode.OP_DUP:
            stack.append(stack[-1] if stack else "?")
        elif op == bytecode.OP_SWAP and len(stack) >= 2:
            stack[-1], stack[-2] = stack[-2], stack[-1]
        elif op == bytecode.OP_LOAD_LOCAL:
            slot = operands[0]
            stack.append(local_names[slot] if slot < len(local_names) else f"local{slot}")
        elif op == bytecode.OP_STORE_LOCAL:
            slot = operands[0]
            name = local_names[slot] if slot < len(local_names) else f"local{slot}"
            value = pop()
            if slot in declared:
                emit(f"{name} = {value};")
            else:
                emit(f"let {name} = {value};")
                declared.add(slot)
        elif op == bytecode.OP_GLOBAL_GET or op == bytecode.OP_LAZY_GET:
            stack.append(_short(str(operands[0])))
        elif op == bytecode.OP_GLOBAL_SET:
            emit(f"{_short(str(operands[0]))} = {pop()};")
        elif op in _BINOPS:
            right = pop()
            left = pop()
            stack.append(f"({left} {_BINOPS[op]} {right})")
        elif op in _UNARY:
            stack.append(f"{_UNARY[op]}{pop()}")
        elif op == bytecode.OP_CALL:
            target = str(operands[0])
            argc = int(operands[1])
            args = [pop() for _ in range(argc)][::-1]
            short = target[len(bytecode.BUILTIN_PREFIX):] if target.startswith(
                bytecode.BUILTIN_PREFIX
            ) else target
            call = f"{names.get(short, _short(short))}({', '.join(args)})"
            if short in _VOID_BUILTINS:
                emit(call + ";")
                stack.append("nil")
            else:
                temp = f"t{temp_index}"
                temp_index += 1
                emit(f"let {temp} = {call};")
                stack.append(temp)
        elif op == bytecode.OP_CALL_METHOD:
            target, argc = str(operands[0]), int(operands[1])
            args = [pop() for _ in range(argc)][::-1]
            receiver = pop()
            temp = f"t{temp_index}"
            temp_index += 1
            emit(f"let {temp} = {receiver}.{_short(target)}({', '.join(args)});")
            stack.append(temp)
        elif op == bytecode.OP_CALL_VALUE:
            argc = int(operands[0])
            args = [pop() for _ in range(argc)][::-1]
            callee = pop()
            temp = f"t{temp_index}"
            temp_index += 1
            emit(f"let {temp} = {callee}({', '.join(args)});")
            stack.append(temp)
        elif op == bytecode.OP_MAKE_ARRAY:
            count = int(operands[0])
            items = [pop() for _ in range(count)][::-1]
            stack.append("[" + ", ".join(items) + "]")
        elif op == bytecode.OP_MAKE_TUPLE:
            count = int(operands[0])
            items = [pop() for _ in range(count)][::-1]
            stack.append("(" + ", ".join(items) + (" ,)" if count == 1 else "") + ")")
        elif op == bytecode.OP_MAKE_STRUCT:
            type_name, count = str(operands[0]), int(operands[1])
            fields = [pop() for _ in range(count)][::-1]
            stack.append(f"{type_name} {{ {', '.join(fields)} }}")
        elif op == bytecode.OP_MAKE_ENUM:
            type_name, tag, count = str(operands[0]), int(operands[1]), int(operands[2])
            payload = [pop() for _ in range(count)][::-1]
            stack.append(f"{type_name}::#{tag}({', '.join(payload)})")
        elif op == bytecode.OP_INDEX:
            index = pop()
            target = pop()
            stack.append(f"{target}[{index}]")
        elif op == bytecode.OP_INDEX_SET:
            value, index, target = pop(), pop(), pop()
            emit(f"{target}[{index}] = {value};")
        elif op == bytecode.OP_FIELD_GET:
            target = pop()
            stack.append(f"{target}.field{operands[0]}")
        elif op == bytecode.OP_FIELD_SET:
            value, target = pop(), pop()
            emit(f"{target}.field{operands[0]} = {value};")
        elif op == bytecode.OP_SLICE:
            flags = int(operands[0])
            parts = []
            if flags & 2:
                parts.append(pop())
            if flags & 1:
                parts.insert(0, pop())
            target = pop()
            stack.append(f"{target}[{':'.join(parts)}]")
        elif op == bytecode.OP_CAST:
            stack.append(f"({pop()} as cast{operands[0]})")
        elif op == bytecode.OP_UNWRAP:
            stack.append(f"{pop()}!")
        elif op == bytecode.OP_JUMP:
            emit(f"goto L{operands[0]};")
        elif op == bytecode.OP_JUMP_IF_FALSE:
            emit(f"if (!{pop()}) goto L{operands[0]};")
        elif op == bytecode.OP_JUMP_IF_TRUE:
            emit(f"if ({pop()}) goto L{operands[0]};")
        elif op == bytecode.OP_JUMP_IF_NOT_NIL:
            emit(f"if ({pop()} != nil) goto L{operands[0]};")
        elif op == bytecode.OP_RETURN:
            if emitted_return and index not in labels:
                continue
            if stack:
                emit(f"return {pop()};")
            else:
                emit("return;")
            emitted_return = True
        elif op == bytecode.OP_HALT:
            emit("// halt")
        elif op == bytecode.OP_NEW_CLASS:
            stack.append(f"new {operands[0]}()")
        elif op == bytecode.OP_ERROR_KIND:
            stack.append("error.kind")
        elif op == bytecode.OP_ERROR_CODE:
            stack.append("error.code")
        elif op == bytecode.OP_RAISE:
            emit(f"raise {pop()};")
        elif op == bytecode.OP_MAKE_RANGE:
            end, start = pop(), pop()
            stack.append(f"{start}..{end}")
        elif op == bytecode.OP_ITER_NEW:
            stack.append(f"iter({pop()})")
        elif op == bytecode.OP_ITER_NEXT:
            stack.append("iter.next()")
        elif op == bytecode.OP_ENUM_TAG:
            stack.append(f"{pop()}.tag")
        elif op == bytecode.OP_ENUM_GET:
            stack.append(f"{pop()}.payload{operands[0]}")
        elif op == bytecode.OP_TUPLE_GET:
            stack.append(f"{pop()}.{operands[0]}")
        elif op == bytecode.OP_LOAD_PTR:
            stack.append(f"*{pop()}")
        elif op == bytecode.OP_STORE_PTR:
            value, target = pop(), pop()
            emit(f"*{target} = {value};")
        elif op == bytecode.OP_ADDR_LOCAL:
            stack.append(f"&{local_names[operands[0]]}")
        elif op == bytecode.OP_ADDR_GLOBAL:
            stack.append(f"&{_short(str(operands[0]))}")
        elif op == bytecode.OP_ADDR_FIELD:
            stack.append(f"&{pop()}.field{operands[0]}")
        else:
            emit(f"// {bytecode.opcode_name(op)} {' '.join(map(str, operands))}".rstrip())
    if not emitted_return:
        lines.append(indent + "return;")
    lines.append("}")
    return lines


def decompile_bundle(
    bundle: Mapping[str, Any],
    *,
    symbols: Mapping[str, str] | None = None,
    assembly: bool = False,
    source_name: str = "",
) -> str:
    """Render ``bundle`` as pseudo-source (or assembly when ``assembly=True``)."""
    names: dict[str, str] = {
        str(mangled): _short(str(original))
        for mangled, original in (symbols or {}).items()
    }
    out: list[str] = [
        f"// Decompiled by FlowerLarkin (Larkin v{__version__})",
        "// Best-effort structural reconstruction; labels/gotos preserve control flow.",
    ]
    if source_name:
        out.append(f"// Source container: {source_name}")
    out.append("")
    modules = bundle.get("modules") or []
    if assembly:
        for module in modules:
            for data in module.get("functions") or []:
                out.append(bytecode.disassemble(Function.from_json(data)))
                out.append("")
        return "\n".join(out).rstrip() + "\n"
    for module in modules:
        out.append(f"// module: {module.get('module', '<unknown>')}")
        for data in module.get("functions") or []:
            function = Function.from_json(data)
            if names.get(function.name) == "<nestle junk>":
                out.append("// (Nestle junk function omitted)")
                out.append("")
                continue
            out.extend(_decompile_function(function, names))
            out.append("")
    entry = bundle.get("entry", "")
    entry_function = bundle.get("entry_function", "main")
    out.append(f"// entry: {entry}::{entry_function}")
    return "\n".join(out).rstrip() + "\n"

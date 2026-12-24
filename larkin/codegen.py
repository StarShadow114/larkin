"""Bytecode generation: checker-annotated AST -> serialised compilation unit.

The compiler targets the stack VM described in ``docs/ARCHITECTURE.md`` §5.
Codegen relies exclusively on the semantic annotations documented in §3 of that
file; it never re-runs name resolution or type inference.

One unit == one module.  Generic functions are compiled once as *templates*
(named ``module::fn``); the linker clones a template for every concrete
instantiation (``module::fn$Int``) requested by any unit.  Generic functions
that call other generic functions still dispatch to the callee's template when
the type argument is itself a type parameter — documented in
``docs/{en,zh}/generics.md``.
"""

from __future__ import annotations

import copy
import dataclasses
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import ast, bytecode, typesys
from .span import Span, synthetic_span

__all__ = ["CodegenError", "compile_module", "link", "cfg_active"]


class CodegenError(Exception):
    """Internal compiler error: the AST violates the checker→codegen contract."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

_BINARY_OPS = {
    "+": bytecode.OP_ADD,
    "-": bytecode.OP_SUB,
    "*": bytecode.OP_MUL,
    "/": bytecode.OP_DIV,
    "%": bytecode.OP_MOD,
    "**": bytecode.OP_POW,
    "==": bytecode.OP_EQ,
    "!=": bytecode.OP_NE,
    "<": bytecode.OP_LT,
    "<=": bytecode.OP_LE,
    ">": bytecode.OP_GT,
    ">=": bytecode.OP_GE,
    "&": bytecode.OP_BITAND,
    "|": bytecode.OP_BITOR,
    "^": bytecode.OP_BITXOR,
    "<<": bytecode.OP_SHL,
    ">>": bytecode.OP_SHR,
}

_UNARY_OPS = {
    "-": bytecode.OP_NEG,
    "!": bytecode.OP_NOT,
    "not": bytecode.OP_NOT,
    "~": bytecode.OP_BITNOT,
}

_LONG_UNARY_OPS = {
    "-": bytecode.OP_LNEG,
    "~": bytecode.OP_LBITNOT,
}

_LONG_BINARY_OPS = {
    "+": bytecode.OP_LADD,
    "-": bytecode.OP_LSUB,
    "*": bytecode.OP_LMUL,
    "/": bytecode.OP_LDIV,
    "%": bytecode.OP_LMOD,
    "**": bytecode.OP_LPOW,
    "&": bytecode.OP_LBITAND,
    "|": bytecode.OP_LBITOR,
    "^": bytecode.OP_LBITXOR,
    "<<": bytecode.OP_LSHL,
    ">>": bytecode.OP_LSHR,
}

_CAST_CODES = {
    "int_float": 0,
    "float_int": 1,
    "int_char": 2,
    "char_int": 3,
    "int_int": 4,
    "float_float": 5,
    "subtype": 6,
    "long_int": 7,
    "int_long": 8,
    "long_long": 9,
    "float_long": 10,
    "long_float": 11,
    "newtype": 12,
}

_PLATFORM_TARGET = (
    "windows"
    if sys.platform.startswith("win")
    else "macos"
    if sys.platform == "darwin"
    else "linux"
)


def _belief_key(value: Any) -> Any:
    """Structural key for believe matching (ignores spans and annotations)."""
    if isinstance(value, ast.Node):
        parts: list[Any] = [type(value).__name__]
        for field in dataclasses.fields(value):
            if field.name == "span":
                continue
            parts.append((field.name, _belief_key(getattr(value, field.name))))
        return tuple(parts)
    if isinstance(value, (list, tuple)):
        return tuple(_belief_key(item) for item in value)
    if isinstance(value, dict):
        return tuple(
            sorted((str(key), _belief_key(item)) for key, item in value.items())
        )
    return value


def _qualify(module: str, name: str) -> str:
    return f"{module}::{name}"


def _decl_name(module_path: str, decl: ast.Decl) -> str:
    return getattr(decl, "qualified_name", None) or _qualify(module_path, decl.name)


def cfg_active(decl: ast.Decl) -> bool:
    """Evaluate ``#cfg(...)`` directives attached to a declaration."""
    directives = getattr(decl, "directives", []) or []
    for directive in directives:
        if not isinstance(directive, ast.Directive):
            continue
        if directive.name != "cfg":
            continue
        target_expr = directive.args.get("target")
        if isinstance(target_expr, ast.StrLit):
            if target_expr.value != _PLATFORM_TARGET:
                return False
    return True


def _const_tag(value: Any) -> str:
    if value is None:
        return "nil"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        if bytecode.MIN_I64 <= value <= bytecode.MAX_I64:
            return "int"
        return "long"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    raise CodegenError(f"unsupported constant value {value!r}")


# ---------------------------------------------------------------------------
# Per-function compiler
# ---------------------------------------------------------------------------


class _FunctionCompiler:
    def __init__(
        self,
        owner: "ModuleCompiler",
        decl: ast.FnDecl,
        name: str,
        *,
        method_type: str | None = None,
    ) -> None:
        self.owner = owner
        self.decl = decl
        self.name = name
        self.method_type = method_type
        self.code: list[list[Any]] = []
        self.lines: list[list[int]] = []
        self.consts: list[dict[str, Any]] = []
        self._const_index: dict[tuple[str, Any], int] = {}
        self.locals_count = 0
        self.local_names: list[str] = []
        self.scopes: list[dict[str, int]] = []
        self.depth = 0
        self._current_span: Span = decl.span
        self.loop_stack: list[dict[str, Any]] = []
        self.finally_stack: list[dict[str, Any]] = []
        self._pattern_fail_jumps: list[int] = []
        self.function_handlers: list[list[int]] = []
        self.beliefs: list[tuple[ast.Expr, ast.Expr]] = []
        self._in_belief = False
        # v0.2.5-PreRelease2 declarative contracts.
        self.contract_post: list[ast.Expr] = list(getattr(decl, "post", []))
        self.contract_result_slot: int | None = None

    # -- symbol handling ----------------------------------------------
    def push_scope(self) -> None:
        self.scopes.append({})

    def pop_scope(self) -> None:
        self.scopes.pop()

    def declare(self, name: str) -> int:
        slot = self.locals_count
        self.locals_count += 1
        self.local_names.append(name)
        self.scopes[-1][name] = slot
        return slot

    def lookup(self, name: str) -> int:
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        raise CodegenError(f"unresolved local `{name}` in {self.name}")

    def new_temp(self) -> int:
        slot = self.locals_count
        self.locals_count += 1
        self.local_names.append(f"$tmp{slot}")
        return slot

    # -- emission ------------------------------------------------------
    def emit(
        self,
        opcode: int,
        *args: Any,
        pops: int = 0,
        pushes: int = 1,
        span: Span | None = None,
    ) -> int:
        span = span or self._current_span
        index = len(self.code)
        self.code.append([opcode, *args])
        self.lines.append(self._source_pair(span))
        self.depth += pushes - pops
        if self.depth < 0:  # pragma: no cover - internal invariant
            raise CodegenError(f"stack underflow in {self.name}")
        return index

    def _source_pair(self, span: Span) -> list[int]:
        """Line-table entry for ``span``; ``[0, 0]`` when debug info is off."""
        if self.owner.debug_info:
            return [span.start_line, span.start_col]
        return [0, 0]

    def emit_jump_placeholder(self, opcode: int) -> int:
        index = len(self.code)
        self.code.append([opcode, -1])
        self.lines.append(self._source_pair(self._current_span))
        self.depth += 0 if opcode == bytecode.OP_JUMP else -1
        return index

    def patch(self, index: int) -> None:
        self.code[index][1] = len(self.code)

    def patch_to(self, index: int, target: int) -> None:
        self.code[index][1] = target

    def const(self, value: Any, tag: str | None = None) -> int:
        tag = tag or _const_tag(value)
        key = (tag, value)
        if key in self._const_index:
            return self._const_index[key]
        index = len(self.consts)
        entry: dict[str, Any] = {"t": tag, "v": value}
        self.consts.append(entry)
        self._const_index[key] = index
        return index

    def push_const(self, value: Any, tag: str | None = None) -> None:
        self.emit(bytecode.OP_CONST, self.const(value, tag), pops=0, pushes=1)

    # -- top-level -----------------------------------------------------
    def compile(self) -> Any:
        self._current_span = self.decl.span
        self.push_scope()
        for param in self.decl.params:
            self.declare(param.name)
        if self.contract_post:
            self.contract_result_slot = self.declare("result")
        for condition in getattr(self.decl, "pre", []):
            self._emit_contract_check(condition, f"pre:{self.decl.name}")
        body = self.decl.body
        ret = getattr(self.decl, "ret_type", None)
        is_void = ret is None or (
            isinstance(ret, typesys.PrimType) and ret.name == "Void"
        )
        if body is None:
            # Trait signature or an absent body: defensive empty function.
            self.emit(bytecode.OP_NIL, span=self.decl.span)
            self.emit(bytecode.OP_RETURN, pops=1, pushes=0, span=self.decl.span)
        else:
            self.compile_block(body)
            self._emit_post_contracts()
            if is_void:
                self.emit(bytecode.OP_POP, pops=1, pushes=0, span=self.decl.span)
                self.emit(bytecode.OP_NIL, span=self.decl.span)
            self.emit(bytecode.OP_RETURN, pops=1, pushes=0, span=self.decl.span)
        self.pop_scope()
        return self.owner.make_function(
            name=self.name,
            file=self.decl.span.file,
            params=len(self.decl.params),
            locals=self.locals_count,
            consts=self.consts,
            code=self.code,
            lines=self.lines,
            handlers=self.function_handlers,
            local_names=self.local_names,
        )

    # -- v0.2.5-PreRelease2 contracts ---------------------------------
    def _contract_level(self) -> str:
        from .contracts import contract_level

        return contract_level()

    def _emit_contract_check(self, condition: ast.Expr, label: str) -> None:
        if self._contract_level() == "ignore":
            return
        self.compile_expr(condition)
        self.emit(bytecode.OP_ASSERT, label, pops=1, pushes=0,
                  span=condition.span)

    def _emit_post_contracts(self) -> None:
        """Check post clauses against the value currently on the stack."""
        if not self.contract_post or self._contract_level() == "ignore":
            return
        slot = self.contract_result_slot
        assert slot is not None
        self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0,
                  span=self.decl.span)
        for condition in self.contract_post:
            self._emit_contract_check(condition, f"post:{self.decl.name}")
        self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                  span=self.decl.span)

    def _gen_ContractAssert(self, node: ast.ContractAssert) -> None:
        self._emit_contract_check(node.cond, node.label)
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    # -- blocks / statements -------------------------------------------
    def compile_block(self, block: ast.Block, *, scoped: bool = True) -> None:
        """Compile a block, always leaving exactly one value on the stack."""
        if scoped:
            self.push_scope()
        items = self._lower_defers(block.items)
        for item in items[:-1]:
            if isinstance(item, ast.LetStmt):
                self.compile_let(item)
            elif isinstance(item, ast.DestructureStmt):
                self.compile_destructure(item)
            elif isinstance(item, ast.GuardStmt):
                self.compile_guard(item)
            elif isinstance(item, ast.DeferStmt):
                continue  # pragma: no cover - lowered above
            else:
                self.compile_expr(item)
                self.emit(bytecode.OP_POP, pops=1, pushes=0, span=item.span)
        if not items:
            self.emit(bytecode.OP_NIL, span=block.span)
        else:
            last = items[-1]
            if isinstance(last, ast.LetStmt):
                self.compile_let(last)
                self.emit(bytecode.OP_NIL, span=last.span)
            elif isinstance(last, ast.DestructureStmt):
                self.compile_destructure(last)
                self.emit(bytecode.OP_NIL, span=last.span)
            elif isinstance(last, ast.GuardStmt):
                self.compile_guard(last)
                self.emit(bytecode.OP_NIL, span=last.span)
            elif isinstance(last, ast.DeferStmt):
                self.emit(bytecode.OP_NIL, span=last.span)
            else:
                self.compile_expr(last)
        if scoped:
            self.pop_scope()

    def _lower_defers(self, items: list[ast.Node]) -> list[ast.Node]:
        """Lower block-scoped ``defer`` statements into nested try/finally.

        ``[s1, defer d1, s2, defer d2, s3]`` becomes
        ``[s1, try { s2; try { s3 } finally { d2 } } finally { d1 }]``.
        The try/finally code generator runs the finally block on normal exit,
        return, raise, break and continue, which gives defer its LIFO exit
        semantics without a runtime defer stack.
        """
        for index, item in enumerate(items):
            if isinstance(item, ast.DeferStmt):
                rest = self._lower_defers(items[index + 1:])
                body = ast.Block(rest, item.body.span)
                try_node = ast.TryExpr(body, [], item.body, item.span)
                return items[:index] + [try_node]
        return items

    def compile_guard(self, stmt: ast.GuardStmt) -> None:
        self.compile_expr(stmt.cond)
        else_jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
        end_jump = self.emit_jump_placeholder(bytecode.OP_JUMP)
        self.patch(else_jump)
        self.compile_block(stmt.else_)
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=stmt.else_.span)
        self.patch(end_jump)

    def compile_destructure(self, stmt: ast.DestructureStmt) -> None:
        if stmt.init is not None:
            self.compile_expr(stmt.init)
        else:  # pragma: no cover - parser requires an initializer
            self.emit(bytecode.OP_NIL, span=stmt.span)
        root = self.new_temp()
        self.emit(bytecode.OP_STORE_LOCAL, root, pops=1, pushes=0, span=stmt.span)
        self._bind_destructure_pattern(stmt.pattern, root, stmt.span)

    def _bind_destructure_pattern(
        self, pattern: ast.Pattern, slot: int, span: Span
    ) -> None:
        if isinstance(pattern, ast.BindingPat):
            if pattern.name == "_" or not pattern.name:
                return
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1, span=pattern.span)
            target = self.declare(pattern.name)
            self.emit(bytecode.OP_STORE_LOCAL, target, pops=1, pushes=0, span=pattern.span)
            return
        if isinstance(pattern, ast.WildcardPat):
            return
        if isinstance(pattern, ast.TuplePat):
            for index, item in enumerate(pattern.items):
                self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1, span=pattern.span)
                self.emit(
                    bytecode.OP_TUPLE_GET, index,
                    pops=1, pushes=1, span=pattern.span,
                )
                temp = self.new_temp()
                self.emit(bytecode.OP_STORE_LOCAL, temp, pops=1, pushes=0, span=pattern.span)
                self._bind_destructure_pattern(item, temp, span)
            return
        if isinstance(pattern, ast.StructPat):
            for field in pattern.fields:
                index = getattr(field, "field_index", None)
                if index is None:
                    raise CodegenError(
                        f"unresolved destructuring field `{field.name}` at {span}"
                    )
                self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1, span=pattern.span)
                self.emit(
                    bytecode.OP_FIELD_GET, index,
                    pops=1, pushes=1, span=pattern.span,
                )
                temp = self.new_temp()
                self.emit(bytecode.OP_STORE_LOCAL, temp, pops=1, pushes=0, span=pattern.span)
                self._bind_destructure_pattern(field.pattern, temp, span)
            return
        raise CodegenError(
            f"unsupported destructuring pattern {type(pattern).__name__} at {span}"
        )

    def _gen_DeferStmt(self, node: ast.DeferStmt) -> None:  # pragma: no cover
        self.emit(bytecode.OP_NIL, span=node.span)

    def compile_let(self, stmt: ast.LetStmt) -> None:
        if stmt.init is not None:
            self.compile_expr(stmt.init)
        else:  # pragma: no cover - the parser requires an initializer
            self.emit(bytecode.OP_NIL, span=stmt.span)
        slot = self.declare(stmt.name)
        self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0, span=stmt.span)

    # -- expressions ---------------------------------------------------
    def compile_expr(self, node: ast.Node) -> None:
        if self.beliefs and not self._in_belief:
            key = _belief_key(node)
            for lhs, rhs in reversed(self.beliefs):
                if _belief_key(lhs) == key:
                    self._in_belief = True
                    try:
                        self.compile_expr(rhs)
                    finally:
                        self._in_belief = False
                    return
        self._current_span = node.span
        method = getattr(self, f"_gen_{type(node).__name__}", None)
        if method is None:
            raise CodegenError(f"no codegen for {type(node).__name__} at {node.span}")
        method(node)

    # anonymous functions ---------------------------------------------
    def _gen_LambdaExpr(self, node: ast.LambdaExpr) -> None:
        """Lift a lambda into a synthetic function, then build a closure value.

        The lifted function's leading parameters are the checker-recorded
        captures, so ``MAKE_CLOSURE`` prepends exactly those values at call
        time.  Captures are values (copied at closure creation), matching the
        by-value ``let`` semantics of the enclosing VM.
        """
        captures = list(getattr(node, "captured", []) or [])
        name = str(getattr(node, "name", ""))
        if not name:
            raise CodegenError(f"unlifted lambda at {node.span}")
        params = [ast.Param(cap, None, node.span) for cap in captures]
        params.extend(node.params)
        synthetic = ast.FnDecl(
            name=name,
            type_params=[],
            params=params,
            ret=None,
            body=node.body,
            attrs=[],
            doc=None,
            exported=False,
            span=node.span,
        )
        synthetic.ret_type = getattr(node, "ret_type", None)
        lifted = _FunctionCompiler(self.owner, synthetic, name).compile()
        self.owner.functions.append(lifted)
        for cap in captures:
            self.emit(bytecode.OP_LOAD_LOCAL, self.lookup(cap), span=node.span)
        self.emit(bytecode.OP_MAKE_CLOSURE, name, len(captures),
                  pops=len(captures), pushes=1, span=node.span)

    # literals ---------------------------------------------------------
    def _gen_IntLit(self, node: ast.IntLit) -> None:
        self.push_const(int(node.value), "int")

    def _gen_LongLit(self, node: ast.LongLit) -> None:
        self.push_const(int(node.value), "long")

    def _gen_FloatLit(self, node: ast.FloatLit) -> None:
        self.push_const(float(node.value), "float")

    def compile_cfg_constant(self, node: ast.Call) -> None:
        """Emit the compile-time value of a ``cfg("key")`` call."""
        kind = getattr(node, "cfg_kind", "bool")
        value = getattr(node, "cfg_value", False)
        self.push_const(value, kind)

    def _gen_BoolLit(self, node: ast.BoolLit) -> None:
        self.push_const(bool(node.value), "bool")

    def _gen_CharLit(self, node: ast.CharLit) -> None:
        self.push_const(int(node.value), "char")

    def _gen_StrLit(self, node: ast.StrLit) -> None:
        self.push_const(str(node.value), "str")

    def _gen_SuperExpr(self, node: ast.SuperExpr) -> None:
        self.emit(bytecode.OP_LOAD_LOCAL, self.lookup("self"), pops=0, pushes=1,
                  span=node.span)

    def _gen_NilLit(self, node: ast.NilLit) -> None:
        self.emit(bytecode.OP_NIL, span=node.span)

    # names ------------------------------------------------------------
    def _gen_Var(self, node: ast.Var) -> None:
        kind = getattr(node, "binding_kind", "local")
        if kind == "error_kind":
            self.push_const(str(getattr(node, "error_kind", "E")), "str")
            return
        if kind == "local":
            self.emit(bytecode.OP_LOAD_LOCAL, self.lookup(node.name), span=node.span)
            return
        if kind == "global":
            name = getattr(node, "global_name", node.name)
            meta = self.owner.global_meta.get(name)
            if meta is not None and meta["lazy"]:
                self.emit(
                    bytecode.OP_LAZY_GET, name, meta["thunk"],
                    pops=0, pushes=1, span=node.span,
                )
            else:
                self.emit(
                    bytecode.OP_GLOBAL_GET, name,
                    pops=0, pushes=1, span=node.span,
                )
            return
        target = getattr(node, "fn_name", None) or node.name
        if kind == "builtin" and not target.startswith("builtin::"):
            target = "builtin::" + target
        self.push_const(target, "fn")

    def _gen_Path(self, node: ast.Path) -> None:
        kind = getattr(node, "binding_kind", None)
        if kind == "enum_variant":
            enum_name = getattr(node, "enum_type_name", "")
            tag = getattr(node, "variant_tag", 0)
            self.emit(
                bytecode.OP_MAKE_ENUM, enum_name, tag, 0,
                pops=0, pushes=1, span=node.span,
            )
            return
        target = getattr(node, "fn_name", None) or "::".join(node.segments)
        if getattr(node, "binding_kind", "") == "builtin" and not target.startswith(
            "builtin::"
        ):
            target = "builtin::" + target
        self.push_const(target, "fn")

    # aggregates -------------------------------------------------------
    def _gen_ArrayLit(self, node: ast.ArrayLit) -> None:
        for item in node.items:
            self.compile_expr(item)
        self.emit(
            bytecode.OP_MAKE_ARRAY, len(node.items),
            pops=len(node.items), pushes=1, span=node.span,
        )

    def _gen_TupleLit(self, node: ast.TupleLit) -> None:
        for item in node.items:
            self.compile_expr(item)
        self.emit(
            bytecode.OP_MAKE_TUPLE, len(node.items),
            pops=len(node.items), pushes=1, span=node.span,
        )

    def _gen_TogetherExpr(self, node: ast.TogetherExpr) -> None:
        for share in node.shares:
            self.compile_expr(share)
        self.emit(
            bytecode.OP_MAKE_TUPLE, len(node.shares),
            pops=len(node.shares), pushes=1, span=node.span,
        )

    def _gen_ShareExpr(self, node: ast.ShareExpr) -> None:
        # A share expression evaluates to its value; TogetherExpr collects them.
        self.compile_expr(node.value)

    def _gen_StructLit(self, node: ast.StructLit) -> None:
        type_name = getattr(node, "type_name", None) or getattr(
            node.type_expr, "name", "?"
        )
        order = getattr(node, "field_order", None) or [f.name for f in node.fields]
        by_name = {init.name: init for init in node.fields}
        for name in order:
            init = by_name.get(name)
            if init is None:  # pragma: no cover - checker reports E2010 first
                raise CodegenError(f"missing struct field {name} at {node.span}")
            self.compile_expr(init.value)
        self.emit(
            bytecode.OP_MAKE_STRUCT, type_name, len(order),
            pops=len(order), pushes=1, span=node.span,
        )

    # calls ------------------------------------------------------------
    def _gen_Call(self, node: ast.Call) -> None:
        kind = getattr(node, "call_kind", None)
        if kind == "method":
            callee = node.callee
            if not isinstance(callee, ast.FieldAccess):
                raise CodegenError(f"malformed method call at {node.span}")
            self.compile_expr(callee.obj)
            for arg in node.args:
                self.compile_expr(arg)
            target = getattr(node, "mono_key", None) or getattr(
                node, "target_name", None
            )
            if getattr(node, "virtual_method", False):
                method_name = getattr(node, "method_name", None)
                if not method_name:
                    raise CodegenError(f"missing virtual method name at {node.span}")
                self.emit(
                    bytecode.OP_CALL_METHOD, method_name, len(node.args),
                    pops=len(node.args) + 1, pushes=1, span=node.span,
                )
                return
            if not target:
                raise CodegenError(f"unresolved method at {node.span}")
            self.emit(
                bytecode.OP_CALL, target, len(node.args) + 1,
                pops=len(node.args) + 1, pushes=1, span=node.span,
            )
            return
        if kind == "newtype":
            for arg in node.args:
                self.compile_expr(arg)
            return
        if kind == "construct":
            class_name = getattr(node, "class_name", None)
            if not class_name:
                raise CodegenError(f"unresolved class construction at {node.span}")
            self.emit(
                bytecode.OP_NEW_CLASS, class_name,
                pops=0, pushes=1, span=node.span,
            )
            init_target = getattr(node, "init_target", "") or ""
            if init_target:
                self.emit(bytecode.OP_DUP, pops=1, pushes=2, span=node.span)
                for arg in node.args:
                    self.compile_expr(arg)
                self.emit(
                    bytecode.OP_CALL, init_target, len(node.args) + 1,
                    pops=len(node.args) + 1, pushes=1, span=node.span,
                )
                self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
            return
        if kind == "builtin":
            name = getattr(node, "target_name", None) or "?"
            if name == "cfg":
                self.compile_cfg_constant(node)
                return
            if not name.startswith("builtin::"):
                name = "builtin::" + name
            for arg in node.args:
                self.compile_expr(arg)
            self.emit(
                bytecode.OP_CALL, name, len(node.args),
                pops=len(node.args), pushes=1, span=node.span,
            )
            return
        if kind == "enum_variant":
            for arg in node.args:
                self.compile_expr(arg)
            self.emit(
                bytecode.OP_MAKE_ENUM,
                getattr(node, "enum_type_name", ""),
                getattr(node, "variant_tag", 0),
                len(node.args),
                pops=len(node.args), pushes=1, span=node.span,
            )
            return
        if kind == "value":
            self.compile_expr(node.callee)
            for arg in node.args:
                self.compile_expr(arg)
            self.emit(
                bytecode.OP_CALL_VALUE, len(node.args),
                pops=len(node.args) + 1, pushes=1, span=node.span,
            )
            return
        # "fn" or unannotated: direct call to a named function, or dynamic
        # dispatch when the callee is a function-typed value.
        target = getattr(node, "mono_key", None) or getattr(
            node, "target_name", None
        )
        callee = node.callee
        if not target:
            if isinstance(callee, ast.Var):
                binding = getattr(callee, "binding_kind", None)
                if binding in ("fn", "builtin"):
                    target = getattr(callee, "fn_name", None) or callee.name
                    if binding == "builtin" and not target.startswith("builtin::"):
                        target = "builtin::" + target
            elif isinstance(callee, ast.Path):
                target = getattr(callee, "fn_name", None) or "::".join(
                    callee.segments
                )
        if getattr(node, "static_receiver", False):
            # Static class/team member call: push a hidden receiver slot so the
            # compiled method keeps the uniform (self, args...) convention.
            if not target:
                raise CodegenError(f"unresolved static call at {node.span}")
            self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
            for arg in node.args:
                self.compile_expr(arg)
            self.emit(
                bytecode.OP_CALL, target, len(node.args) + 1,
                pops=len(node.args) + 1, pushes=1, span=node.span,
            )
            return
        if not target:
            self.compile_expr(callee)
            for arg in node.args:
                self.compile_expr(arg)
            self.emit(
                bytecode.OP_CALL_VALUE, len(node.args),
                pops=len(node.args) + 1, pushes=1, span=node.span,
            )
            return
        for arg in node.args:
            self.compile_expr(arg)
        self.emit(
            bytecode.OP_CALL, target, len(node.args),
            pops=len(node.args), pushes=1, span=node.span,
        )

    def _gen_RaiseExpr(self, node: ast.RaiseExpr) -> None:
        self.compile_expr(node.error)
        self.emit(bytecode.OP_RAISE, pops=1, pushes=0, span=node.span)
        # Unreachable, but the enclosing block still expects a value.
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    def _gen_TryExpr(self, node: ast.TryExpr) -> None:
        entry_depth = self.depth
        finally_entry: dict[str, Any] | None = None
        if node.finally_body is not None:
            finally_entry = {
                "body": node.finally_body,
                "loop_depth": len(self.loop_stack),
                "holes": [],
            }
            self.finally_stack.append(finally_entry)
        result_slot = self.new_temp()
        body_start = len(self.code)
        self.compile_block(node.body)
        self.emit(
            bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
            span=node.span,
        )
        body_end = len(self.code)
        normal_jumps: list[int] = [self.emit_jump_placeholder(bytecode.OP_JUMP)]

        dispatch_start = len(self.code)
        self.depth = entry_depth + 1
        fail_jumps: list[int] = []
        for handler in node.handlers:
            self.depth = entry_depth + 1
            pattern = handler.pattern
            if pattern.kind is not None:
                self.emit(bytecode.OP_DUP, pops=1, pushes=2, span=pattern.span)
                self.emit(bytecode.OP_ERROR_KIND, pops=1, pushes=1,
                          span=pattern.span)
                self.push_const(pattern.kind, "str")
                self.emit(bytecode.OP_EQ, pops=2, pushes=1, span=pattern.span)
                fail_jumps.append(
                    self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
                )
            if pattern.code is not None:
                self.emit(bytecode.OP_DUP, pops=1, pushes=2, span=pattern.span)
                self.emit(bytecode.OP_ERROR_CODE, pops=1, pushes=1,
                          span=pattern.span)
                if isinstance(pattern.code, ast.IntLit):
                    self.push_const(int(pattern.code.value), "int")
                elif isinstance(pattern.code, ast.StrLit):
                    self.push_const(str(pattern.code.value), "str")
                else:  # pragma: no cover - checker restricts patterns
                    raise CodegenError("non-literal error code pattern")
                self.emit(bytecode.OP_EQ, pops=2, pushes=1, span=pattern.span)
                fail_jumps.append(
                    self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
                )
            if pattern.name is not None:
                slot = self.declare(pattern.name)
                self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0,
                          span=pattern.span)
            else:
                self.emit(bytecode.OP_POP, pops=1, pushes=0, span=pattern.span)
            self.compile_block(handler.body)
            self.emit(bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
                      span=handler.span)
            normal_jumps.append(self.emit_jump_placeholder(bytecode.OP_JUMP))
            target = len(self.code)
            for jump in fail_jumps:
                self.patch_to(jump, target)
            fail_jumps = []
        # Unmatched error remains on the stack here.
        if finally_entry is not None:
            self.finally_stack.pop()
        self.depth = entry_depth + 1
        if node.finally_body is not None:
            error_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, error_slot, pops=1, pushes=0,
                      span=node.span)
            raise_jump = self.emit_jump_placeholder(bytecode.OP_JUMP)
        else:
            self.emit(bytecode.OP_RAISE, pops=1, pushes=0, span=node.span)
            error_slot = -1
            raise_jump = -1
        dispatch_end = len(self.code)

        finally_normal = len(self.code)
        if node.finally_body is not None:
            self.compile_block(node.finally_body)
            self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.finally_body.span)
        self.emit(bytecode.OP_LOAD_LOCAL, result_slot, pops=0, pushes=1,
                  span=node.span)
        end_jump = self.emit_jump_placeholder(bytecode.OP_JUMP)

        if node.finally_body is not None:
            finally_raise = len(self.code)
            self.compile_block(node.finally_body)
            self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.finally_body.span)
            self.emit(bytecode.OP_LOAD_LOCAL, error_slot, pops=0, pushes=1,
                      span=node.span)
            self.emit(bytecode.OP_RAISE, pops=1, pushes=0, span=node.span)
            self.patch_to(raise_jump, finally_raise)
            holes = (
                finally_entry.get("holes", []) if finally_entry is not None else []
            )
            self._add_handler_ranges(
                body_start, body_end, dispatch_start, entry_depth, holes
            )
            self._add_handler_ranges(
                dispatch_start, dispatch_end, finally_raise, entry_depth, holes
            )
        else:
            self.function_handlers.append(
                [body_start, body_end, dispatch_start, entry_depth]
            )
        end = len(self.code)
        for jump in normal_jumps:
            self.patch_to(jump, finally_normal)
        self.patch_to(end_jump, end)
        self.depth = entry_depth + 1

    def _gen_WithExpr(self, node: ast.WithExpr) -> None:
        # Lower managers inside-out.  Exceptions in the body are not yet routed
        # through ``exit`` in the first v0.2 increment; enter/exit still run on
        # the normal path (tracked in PROJECT_LOG.md).
        manager_slots: list[int] = []
        for binding in node.managers:
            self.compile_expr(binding.manager)
            slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0,
                      span=binding.span)
            manager_slots.append(slot)
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=binding.span)
            self.emit(
                bytecode.OP_CALL, "builtin::__with_enter", 1,
                pops=1, pushes=1, span=binding.span,
            )
            if binding.name is not None:
                name_slot = self.declare(binding.name)
                self.emit(bytecode.OP_STORE_LOCAL, name_slot, pops=1, pushes=0,
                          span=binding.span)
            else:
                self.emit(bytecode.OP_POP, pops=1, pushes=0, span=binding.span)
        self.compile_block(node.body)
        for slot in reversed(manager_slots):
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=node.span)
            self.emit(
                bytecode.OP_CALL, "builtin::__with_exit", 1,
                pops=1, pushes=1, span=node.span,
            )
            self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)

    def _gen_FieldAccess(self, node: ast.FieldAccess) -> None:
        tuple_index = getattr(node, "tuple_index", None)
        if tuple_index is not None:
            self.compile_expr(node.obj)
            self.emit(
                bytecode.OP_TUPLE_GET, tuple_index,
                pops=1, pushes=1, span=node.span,
            )
            return
        error_field = getattr(node, "error_field", None)
        if error_field is not None:
            self.compile_expr(node.obj)
            self.emit(bytecode.OP_ERROR_FIELD, error_field, pops=1, pushes=1, span=node.span)
            return
        if getattr(node, "method_name", None) is not None:
            raise CodegenError(
                f"method reference used as a value at {node.span} (unsupported)"
            )
        index = getattr(node, "field_index", None)
        if index is None:
            raise CodegenError(f"unresolved field `{node.name}` at {node.span}")
        self.compile_expr(node.obj)
        self.emit(
            bytecode.OP_FIELD_GET, index, pops=1, pushes=1, span=node.span
        )

    def _gen_Index(self, node: ast.Index) -> None:
        self.compile_expr(node.obj)
        self.compile_expr(node.index)
        self.emit(bytecode.OP_INDEX, pops=2, pushes=1, span=node.span)

    def _gen_Slice(self, node: ast.Slice) -> None:
        self.compile_expr(node.obj)
        flags = 0
        count = 1
        if node.start is not None:
            self.compile_expr(node.start)
            flags |= 1
            count += 1
        if node.end is not None:
            self.compile_expr(node.end)
            flags |= 2
            count += 1
        self.emit(
            bytecode.OP_SLICE, flags, pops=count, pushes=1, span=node.span
        )

    # operators --------------------------------------------------------
    def _gen_AsyncExpr(self, node: ast.AsyncExpr) -> None:
        """Emit ``_async_spawn("<function>", [args])`` (0.2.5-Snapshot2)."""
        name = getattr(node, "target_name", None)
        call = node.operand
        if not name or not isinstance(call, ast.Call):
            raise CodegenError(f"unresolved async task at {node.span}")
        self.push_const(str(name), "str")
        for argument in call.args:
            self.compile_expr(argument)
        self.emit(
            bytecode.OP_MAKE_ARRAY, len(call.args),
            pops=len(call.args), pushes=1, span=node.span,
        )
        self.emit(
            bytecode.OP_CALL, "builtin::_async_spawn", 2,
            pops=2, pushes=1, span=node.span,
        )

    def _gen_AwaitExpr(self, node: ast.AwaitExpr) -> None:
        self.compile_expr(node.operand)
        self.emit(
            bytecode.OP_CALL, "builtin::_async_await", 1,
            pops=1, pushes=1, span=node.span,
        )

    def _gen_MoveExpr(self, node: ast.MoveExpr) -> None:
        # Ownership transfer is a static rule; values keep the VM's value semantics.
        self.compile_expr(node.operand)

    def _gen_Unary(self, node: ast.Unary) -> None:
        if node.op in ("&", "&mut"):
            target = node.operand
            if isinstance(target, ast.Var):
                if getattr(target, "binding_kind", "local") == "global":
                    self.emit(
                        bytecode.OP_ADDR_GLOBAL,
                        getattr(target, "global_name", target.name),
                        pops=0, pushes=1, span=node.span,
                    )
                else:
                    self.emit(
                        bytecode.OP_ADDR_LOCAL, self.lookup(target.name),
                        pops=0, pushes=1, span=node.span,
                    )
                return
            if isinstance(target, ast.FieldAccess):
                index = getattr(target, "field_index", None)
                if index is None:
                    raise CodegenError(
                        f"address-of unresolved field at {node.span}"
                    )
                self.compile_expr(target.obj)
                self.emit(
                    bytecode.OP_ADDR_FIELD, index,
                    pops=1, pushes=1, span=node.span,
                )
                return
            raise CodegenError(
                f"address-of is only supported for variables and fields at {node.span}"
            )
        if node.op == "*":
            self.compile_expr(node.operand)
            self.emit(bytecode.OP_LOAD_PTR, pops=1, pushes=1, span=node.span)
            return
        operand_type = getattr(node.operand, "type", None)
        is_long = isinstance(operand_type, typesys.PrimType) and (
            operand_type.name == "Long"
        )
        opcode = (
            _LONG_UNARY_OPS.get(node.op)
            if is_long and node.op in _LONG_UNARY_OPS
            else _UNARY_OPS.get(node.op)
        )
        if opcode is None:
            raise CodegenError(f"unsupported unary operator `{node.op}` at {node.span}")
        self.compile_expr(node.operand)
        self.emit(opcode, pops=1, pushes=1, span=node.span)

    def _gen_Binary(self, node: ast.Binary) -> None:
        if node.op in ("&&", "and"):
            self.compile_expr(node.left)
            base = self.depth - 1  # JUMP_IF_FALSE will pop the condition
            jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            self.compile_expr(node.right)
            end = self.emit_jump_placeholder(bytecode.OP_JUMP)
            self.patch(jump)
            self.depth = base
            self.push_const(False, "bool")
            self.patch(end)
            self.depth = base + 1
            return
        if node.op in ("||", "or"):
            self.compile_expr(node.left)
            base = self.depth - 1
            jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_TRUE)
            self.compile_expr(node.right)
            end = self.emit_jump_placeholder(bytecode.OP_JUMP)
            self.patch(jump)
            self.depth = base
            self.push_const(True, "bool")
            self.patch(end)
            self.depth = base + 1
            return
        node_type = getattr(node, "type", None)
        is_long = isinstance(node_type, typesys.PrimType) and (
            node_type.name == "Long"
        )
        long_code = _LONG_BINARY_OPS.get(node.op) if is_long else None
        opcode = long_code if long_code is not None else _BINARY_OPS.get(node.op)
        if opcode is None:
            raise CodegenError(
                f"unsupported binary operator `{node.op}` at {node.span}"
            )
        self.compile_expr(node.left)
        self.compile_expr(node.right)
        self.emit(opcode, pops=2, pushes=1, span=node.span)

    def _gen_Cast(self, node: ast.Cast) -> None:
        if getattr(node, "safe", False):
            descriptor = getattr(node, "test_desc", None)
            if descriptor is None:
                raise CodegenError(f"unsupported safe cast at {node.span}")
            self.compile_expr(node.value)
            self.emit(
                bytecode.OP_SAFE_CAST, descriptor,
                pops=1, pushes=1, span=node.span,
            )
            return
        kind = getattr(node, "cast_kind", None)
        code = _CAST_CODES.get(kind or "")
        if code is None:
            raise CodegenError(f"unsupported cast at {node.span}")
        self.compile_expr(node.value)
        self.emit(bytecode.OP_CAST, code, pops=1, pushes=1, span=node.span)

    def _gen_TypeTest(self, node: ast.TypeTest) -> None:
        descriptor = getattr(node, "test_desc", None)
        if descriptor is None:
            raise CodegenError(f"unsupported type test at {node.span}")
        self.compile_expr(node.value)
        self.emit(bytecode.OP_TYPE_IS, descriptor, pops=1, pushes=1, span=node.span)
        if node.negated:
            self.emit(bytecode.OP_NOT, pops=1, pushes=1, span=node.span)

    def _gen_Unwrap(self, node: ast.Unwrap) -> None:
        self.compile_expr(node.operand)
        self.emit(bytecode.OP_UNWRAP, pops=1, pushes=1, span=node.span)

    def _gen_RangeExpr(self, node: ast.RangeExpr) -> None:
        self.compile_expr(node.start)
        self.compile_expr(node.end)
        self.emit(bytecode.OP_MAKE_RANGE, pops=2, pushes=1, span=node.span)

    # assignment -------------------------------------------------------
    def _store_var(self, name: str, value_on_stack: bool = True) -> None:
        slot = self.lookup(name)
        self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0)

    def _gen_Assign(self, node: ast.Assign) -> None:
        target = node.target
        if node.op == "=":
            self._assign_value(target, node.value, node.span)
            return
        op = node.op[:-1]
        opcode = _BINARY_OPS.get(op)
        if opcode is None:
            raise CodegenError(f"unsupported compound assignment `{node.op}` at "
                               f"{node.span}")
        # Evaluate the lvalue components exactly once, then compute
        # old <op> value and store the result.
        if isinstance(target, ast.Unary) and target.op == "*":
            self.compile_expr(target.operand)
            ptr_slot = self.new_temp()
            result_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, ptr_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, ptr_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_PTR, pops=1, pushes=1, span=node.span)
            self.compile_expr(node.value)
            self.emit(opcode, pops=2, pushes=1, span=node.span)
            self.emit(bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, ptr_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            self.emit(bytecode.OP_STORE_PTR, pops=2, pushes=0, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            return
        if isinstance(target, ast.Var):
            if getattr(target, "binding_kind", "local") == "global":
                global_name = getattr(target, "global_name", target.name)
                self.emit(
                    bytecode.OP_GLOBAL_GET, global_name,
                    pops=0, pushes=1, span=node.span,
                )
                self.compile_expr(node.value)
                self.emit(opcode, pops=2, pushes=1, span=node.span)
                self.emit(bytecode.OP_DUP, span=node.span)
                self.emit(
                    bytecode.OP_GLOBAL_SET, global_name,
                    pops=1, pushes=0, span=node.span,
                )
                return
            slot = self.lookup(target.name)
            self.emit(bytecode.OP_LOAD_LOCAL, slot, span=node.span)
            self.compile_expr(node.value)
            self.emit(opcode, pops=2, pushes=1, span=node.span)
            self.emit(bytecode.OP_DUP, span=node.span)
            self.emit(bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0,
                      span=node.span)
            return
        if isinstance(target, ast.Index):
            obj_slot = self.new_temp()
            idx_slot = self.new_temp()
            result_slot = self.new_temp()
            self.compile_expr(target.obj)
            self.emit(bytecode.OP_STORE_LOCAL, obj_slot, pops=1, pushes=0,
                      span=node.span)
            self.compile_expr(target.index)
            self.emit(bytecode.OP_STORE_LOCAL, idx_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, idx_slot, span=node.span)
            self.emit(bytecode.OP_INDEX, pops=2, pushes=1, span=node.span)
            self.compile_expr(node.value)
            self.emit(opcode, pops=2, pushes=1, span=node.span)
            self.emit(bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, idx_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            self.emit(bytecode.OP_INDEX_SET, pops=3, pushes=0, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            return
        if isinstance(target, ast.FieldAccess):
            index = getattr(target, "field_index", None)
            if index is None:
                raise CodegenError(f"unresolved field assignment at {node.span}")
            obj_slot = self.new_temp()
            result_slot = self.new_temp()
            self.compile_expr(target.obj)
            self.emit(bytecode.OP_STORE_LOCAL, obj_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=node.span)
            self.emit(bytecode.OP_FIELD_GET, index, pops=1, pushes=1,
                      span=node.span)
            self.compile_expr(node.value)
            self.emit(opcode, pops=2, pushes=1, span=node.span)
            self.emit(bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            self.emit(bytecode.OP_FIELD_SET, index, pops=2, pushes=0,
                      span=node.span)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, span=node.span)
            return
        raise CodegenError(f"invalid compound assignment target at {node.span}")

    def _assign_value(self, target: ast.Expr, value: ast.Expr, span: Span) -> None:
        """Compile ``target = value`` leaving the assigned value on the stack.

        Complex lvalues are spilled to temporaries so the receiver/index are
        evaluated exactly once.
        """
        if isinstance(target, ast.Var):
            self.compile_expr(value)
            self.emit(bytecode.OP_DUP, span=span)
            if getattr(target, "binding_kind", "local") == "global":
                self.emit(
                    bytecode.OP_GLOBAL_SET,
                    getattr(target, "global_name", target.name),
                    pops=1, pushes=0, span=span,
                )
            else:
                self.emit(
                    bytecode.OP_STORE_LOCAL, self.lookup(target.name),
                    pops=1, pushes=0, span=span,
                )
            return
        temp = self.new_temp()
        if isinstance(target, ast.Unary) and target.op == "*":
            self.compile_expr(target.operand)
            ptr_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, ptr_slot, pops=1, pushes=0, span=span)
            self.compile_expr(value)
            self.emit(bytecode.OP_STORE_LOCAL, temp, pops=1, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, ptr_slot, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            self.emit(bytecode.OP_STORE_PTR, pops=2, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            return
        if isinstance(target, ast.Index):
            self.compile_expr(target.obj)
            obj_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, obj_slot, pops=1, pushes=0, span=span)
            self.compile_expr(target.index)
            idx_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, idx_slot, pops=1, pushes=0, span=span)
            self.compile_expr(value)
            self.emit(bytecode.OP_STORE_LOCAL, temp, pops=1, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, idx_slot, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            self.emit(bytecode.OP_INDEX_SET, pops=3, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            return
        if isinstance(target, ast.FieldAccess):
            index = getattr(target, "field_index", None)
            if index is None:
                raise CodegenError(f"unresolved field assignment at {span}")
            self.compile_expr(target.obj)
            obj_slot = self.new_temp()
            self.emit(bytecode.OP_STORE_LOCAL, obj_slot, pops=1, pushes=0, span=span)
            self.compile_expr(value)
            self.emit(bytecode.OP_STORE_LOCAL, temp, pops=1, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, obj_slot, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            self.emit(bytecode.OP_FIELD_SET, index, pops=2, pushes=0, span=span)
            self.emit(bytecode.OP_LOAD_LOCAL, temp, span=span)
            return
        raise CodegenError(f"invalid assignment target at {span}")

    # control flow -----------------------------------------------------
    def _gen_Block(self, node: ast.Block) -> None:
        self.compile_block(node)

    def _gen_BelieveExpr(self, node: ast.BelieveExpr) -> None:
        # Beliefs are compile-time only; they produce no runtime code.
        for belief in node.beliefs:
            self.beliefs.append((belief.lhs, belief.rhs))
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    def _gen_IfExpr(self, node: ast.IfExpr) -> None:
        self.compile_expr(node.cond)
        else_jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
        start_depth = self.depth
        self.compile_block(node.then)
        end_jump = self.emit_jump_placeholder(bytecode.OP_JUMP)
        self.depth = start_depth
        self.patch(else_jump)
        if node.else_ is None:
            self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        elif isinstance(node.else_, ast.IfExpr):
            self.compile_expr(node.else_)
        else:
            self.compile_block(node.else_)
        self.patch(end_jump)
        self.depth = start_depth + 1

    def _gen_WhileExpr(self, node: ast.WhileExpr) -> None:
        entry_depth = self.depth
        start = len(self.code)
        self.compile_expr(node.cond)
        exit_jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
        loop = {
            "break_jumps": [],
            "continue_jump": start,
            "depth": entry_depth,
            "continue_depth": entry_depth,
        }
        self.loop_stack.append(loop)
        self.push_scope()
        self.compile_block(node.body)
        self.pop_scope()
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        self.emit(bytecode.OP_JUMP, start, pops=0, pushes=0, span=node.span)
        self.patch(exit_jump)
        self.depth = entry_depth
        self.loop_stack.pop()
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        for jump in loop["break_jumps"]:
            self.patch_to(jump, len(self.code) - 1)

    def _gen_DoWhileExpr(self, node: ast.DoWhileExpr) -> None:
        entry_depth = self.depth
        loop = {
            "break_jumps": [],
            "continue_jump": None,
            "continue_jumps": [],
            "depth": entry_depth,
            "continue_depth": entry_depth,
        }
        self.loop_stack.append(loop)
        body_start = len(self.code)
        self.push_scope()
        self.compile_block(node.body)
        self.pop_scope()
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        cond_label = len(self.code)
        loop["continue_jump"] = cond_label
        for jump in loop["continue_jumps"]:
            self.patch_to(jump, cond_label)
        self.compile_expr(node.cond)
        if node.until:
            exit_jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_TRUE)
        else:
            exit_jump = self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
        self.emit(bytecode.OP_JUMP, body_start, pops=0, pushes=0, span=node.span)
        self.patch(exit_jump)
        self.depth = entry_depth
        self.loop_stack.pop()
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        for jump in loop["break_jumps"]:
            self.patch_to(jump, len(self.code) - 1)

    def _gen_LoopExpr(self, node: ast.LoopExpr) -> None:
        entry_depth = self.depth
        start = len(self.code)
        loop = {
            "break_jumps": [],
            "continue_jump": start,
            "depth": entry_depth,
            "continue_depth": entry_depth,
        }
        self.loop_stack.append(loop)
        self.push_scope()
        self.compile_block(node.body)
        self.pop_scope()
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        self.emit(bytecode.OP_JUMP, start, pops=0, pushes=0, span=node.span)
        self.depth = entry_depth
        self.loop_stack.pop()
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        for jump in loop["break_jumps"]:
            self.patch_to(jump, len(self.code) - 1)

    def _gen_ForExpr(self, node: ast.ForExpr) -> None:
        entry_depth = self.depth
        self.compile_expr(node.iterable)
        self.emit(bytecode.OP_ITER_NEW, pops=1, pushes=1, span=node.span)
        iterator_slot = self.new_temp()
        self.emit(
            bytecode.OP_STORE_LOCAL, iterator_slot, pops=1, pushes=0, span=node.span
        )
        start = len(self.code)
        self.emit(bytecode.OP_LOAD_LOCAL, iterator_slot, pops=0, pushes=1,
                  span=node.span)
        iter_next = len(self.code)
        self.code.append([bytecode.OP_ITER_NEXT, -1])
        self.lines.append(self._source_pair(node.span))
        # Static stack model: continue path has [iter, elem].
        self.depth = entry_depth + 2
        self.emit(bytecode.OP_SWAP, pops=0, pushes=0, span=node.span)
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        self.push_scope()
        if node.pattern is not None:
            root_slot = self.new_temp()
            self.emit(
                bytecode.OP_STORE_LOCAL, root_slot, pops=1, pushes=0,
                span=node.span,
            )
            self._bind_destructure_pattern(node.pattern, root_slot, node.span)
        else:
            slot = self.declare(node.name)
            self.emit(
                bytecode.OP_STORE_LOCAL, slot, pops=1, pushes=0,
                span=node.span,
            )
        loop = {
            "break_jumps": [],
            "continue_jump": start,
            "depth": entry_depth,
            "continue_depth": entry_depth,
        }
        self.loop_stack.append(loop)
        self.compile_block(node.body, scoped=False)
        self.loop_stack.pop()
        self.pop_scope()
        self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        self.emit(bytecode.OP_JUMP, start, pops=0, pushes=0, span=node.span)
        self.depth = entry_depth
        exit_label = len(self.code)
        self.code[iter_next][1] = exit_label
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        for jump in loop["break_jumps"]:
            self.patch_to(jump, len(self.code) - 1)

    def _finally_start_for_loop_exit(self) -> int:
        """First finally entry exited by break/continue of the innermost loop."""
        target_index = len(self.loop_stack) - 1
        for index, entry in enumerate(self.finally_stack):
            if entry["loop_depth"] > target_index:
                return index
        return len(self.finally_stack)

    def _emit_finally_cleanup(self, start_index: int) -> None:
        """Inline-run finally bodies ``start_index..`` (innermost first).

        The emitted code is recorded as a *hole* in every finally handler it
        belongs to (this entry and any outer entries already entered): if a
        cleanup body itself raises while a return/break/continue is unwinding,
        those handlers must not run their finally body a second time.  An
        outer handler that has not run yet still covers the hole, so its
        cleanup still executes when an inner cleanup raises.
        """
        saved = self.finally_stack
        try:
            for index in range(len(saved) - 1, start_index - 1, -1):
                entry = saved[index]
                self.finally_stack = saved[:index]
                code_start = len(self.code)
                self.compile_block(entry["body"])
                code_end = len(self.code)
                for inner in range(index, len(saved)):
                    saved[inner].setdefault("holes", []).append(
                        (code_start, code_end)
                    )
                self.emit(
                    bytecode.OP_POP, pops=1, pushes=0,
                    span=entry["body"].span,
                )
        finally:
            self.finally_stack = saved

    def _add_handler_ranges(
        self,
        start: int,
        end: int,
        target: int,
        depth: int,
        holes: list[tuple[int, int]],
    ) -> None:
        """Register ``[start, end)`` as a handler, skipping cleanup holes."""
        cursor = start
        for hole_start, hole_end in sorted(holes):
            if hole_end <= cursor or hole_start >= end:
                continue
            segment_start = max(hole_start, cursor)
            segment_end = min(hole_end, end)
            if cursor < segment_start:
                self.function_handlers.append(
                    [cursor, segment_start, target, depth]
                )
            cursor = max(cursor, segment_end)
        if cursor < end:
            self.function_handlers.append([cursor, end, target, depth])

    def _gen_BreakExpr(self, node: ast.BreakExpr) -> None:
        if not self.loop_stack:  # pragma: no cover - checker reports E2006
            raise CodegenError("break outside loop")
        loop = self.loop_stack[-1]
        while self.depth > loop["depth"]:
            self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        start = self._finally_start_for_loop_exit()
        if start < len(self.finally_stack):
            self._emit_finally_cleanup(start)
        jump = self.emit(bytecode.OP_JUMP, -1, pops=0, pushes=0, span=node.span)
        loop["break_jumps"].append(jump)
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    def _gen_ContinueExpr(self, node: ast.ContinueExpr) -> None:
        if not self.loop_stack:  # pragma: no cover - checker reports E2007
            raise CodegenError("continue outside loop")
        loop = self.loop_stack[-1]
        while self.depth > loop["continue_depth"]:
            self.emit(bytecode.OP_POP, pops=1, pushes=0, span=node.span)
        start = self._finally_start_for_loop_exit()
        if start < len(self.finally_stack):
            self._emit_finally_cleanup(start)
        if loop.get("continue_jump") is None:
            jump = self.emit(bytecode.OP_JUMP, -1, pops=0, pushes=0,
                             span=node.span)
            loop.setdefault("continue_jumps", []).append(jump)
        else:
            self.emit(bytecode.OP_JUMP, loop["continue_jump"], pops=0, pushes=0,
                      span=node.span)
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    def _gen_ReturnExpr(self, node: ast.ReturnExpr) -> None:
        if node.value is not None:
            self.compile_expr(node.value)
        else:
            self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        if self.finally_stack:
            result_slot = self.new_temp()
            self.emit(
                bytecode.OP_STORE_LOCAL, result_slot, pops=1, pushes=0,
                span=node.span,
            )
            self._emit_finally_cleanup(0)
            self.emit(bytecode.OP_LOAD_LOCAL, result_slot, pops=0, pushes=1,
                      span=node.span)
        self._emit_post_contracts()
        self.emit(bytecode.OP_RETURN, pops=1, pushes=0, span=node.span)
        # Unreachable, but keeps the stack model well-typed.
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)

    # match ------------------------------------------------------------
    def _gen_MatchExpr(self, node: ast.MatchExpr) -> None:
        entry_depth = self.depth
        self.compile_expr(node.subject)
        subject_slot = self.new_temp()
        self.emit(
            bytecode.OP_STORE_LOCAL, subject_slot, pops=1, pushes=0, span=node.span
        )
        end_jumps: list[int] = []
        arm_fail_jumps: list[int] = []
        for arm in node.arms:
            self.depth = entry_depth
            # Patch the previous arm's failure jumps to the start of this arm.
            for jump in arm_fail_jumps:
                self.patch_to(jump, len(self.code))
            arm_fail_jumps = []
            self._pattern_fail_jumps = arm_fail_jumps
            self.push_scope()
            self._test_pattern(arm.pattern, subject_slot)
            if arm.guard is not None:
                self.compile_expr(arm.guard)
                arm_fail_jumps.append(
                    self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
                )
            self.compile_expr(arm.body)
            end_jumps.append(self.emit_jump_placeholder(bytecode.OP_JUMP))
            self.pop_scope()
        # Fallthrough (unreachable for exhaustive matches) still needs a value.
        for jump in arm_fail_jumps:
            self.patch_to(jump, len(self.code))
        self.depth = entry_depth
        self.emit(bytecode.OP_NIL, pops=0, pushes=1, span=node.span)
        end = len(self.code)
        for jump in end_jumps:
            self.patch_to(jump, end)
        self.depth = entry_depth + 1

    def _test_pattern(self, pattern: ast.Pattern, slot: int) -> None:
        """Emit tests for ``pattern`` against the value stored in local ``slot``.

        All tests are *stack neutral*: they load the subject (or a payload) from
        a local, compare, and on mismatch jump to the current arm's failure
        target with a clean stack.  This is what keeps match arms independent of
        each other even when a nested pattern partially matches.
        """
        fail_jumps = self._pattern_fail_jumps
        if isinstance(pattern, ast.WildcardPat):
            return
        if isinstance(pattern, ast.BindingPat):
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            binding = self.declare(pattern.name)
            self.emit(bytecode.OP_STORE_LOCAL, binding, pops=1, pushes=0,
                      span=pattern.span)
            return
        if isinstance(pattern, ast.NilPat):
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            self.push_const(None, "nil")
            self.emit(bytecode.OP_EQ, pops=2, pushes=1, span=pattern.span)
            fail_jumps.append(
                self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            )
            return
        if isinstance(pattern, ast.LitPat):
            value, tag = _literal_const(pattern.lit)
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            self.push_const(value, tag)
            self.emit(bytecode.OP_EQ, pops=2, pushes=1, span=pattern.span)
            fail_jumps.append(
                self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            )
            return
        if isinstance(pattern, ast.RangePat):
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            self.push_const(int(pattern.lo), "int")
            self.emit(bytecode.OP_GE, pops=2, pushes=1, span=pattern.span)
            fail_jumps.append(
                self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            )
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            self.push_const(int(pattern.hi), "int")
            self.emit(bytecode.OP_LE, pops=2, pushes=1, span=pattern.span)
            fail_jumps.append(
                self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            )
            return
        if isinstance(pattern, ast.TuplePat):
            for index, item in enumerate(pattern.items):
                self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                          span=pattern.span)
                self.emit(bytecode.OP_TUPLE_GET, index, pops=1, pushes=1,
                          span=pattern.span)
                item_slot = self.new_temp()
                self.emit(bytecode.OP_STORE_LOCAL, item_slot, pops=1, pushes=0,
                          span=pattern.span)
                self._test_pattern(item, item_slot)
            return
        if isinstance(pattern, ast.EnumPat):
            self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                      span=pattern.span)
            self.emit(bytecode.OP_ENUM_TAG, pops=1, pushes=1, span=pattern.span)
            self.push_const(int(getattr(pattern, "tag", 0)), "int")
            self.emit(bytecode.OP_EQ, pops=2, pushes=1, span=pattern.span)
            fail_jumps.append(
                self.emit_jump_placeholder(bytecode.OP_JUMP_IF_FALSE)
            )
            for index, item in enumerate(pattern.payload):
                self.emit(bytecode.OP_LOAD_LOCAL, slot, pops=0, pushes=1,
                          span=pattern.span)
                self.emit(bytecode.OP_ENUM_GET, index, pops=1, pushes=1,
                          span=pattern.span)
                item_slot = self.new_temp()
                self.emit(bytecode.OP_STORE_LOCAL, item_slot, pops=1, pushes=0,
                          span=pattern.span)
                self._test_pattern(item, item_slot)
            return
        raise CodegenError(f"unsupported pattern {type(pattern).__name__} at "
                           f"{pattern.span}")


def _literal_const(lit: ast.Expr) -> tuple[Any, str]:
    if isinstance(lit, ast.IntLit):
        return int(lit.value), "int"
    if isinstance(lit, ast.FloatLit):
        return float(lit.value), "float"
    if isinstance(lit, ast.StrLit):
        return str(lit.value), "str"
    if isinstance(lit, ast.CharLit):
        return int(lit.value), "char"
    if isinstance(lit, ast.BoolLit):
        return bool(lit.value), "bool"
    raise CodegenError(f"unsupported literal pattern at {lit.span}")


# ---------------------------------------------------------------------------
# Module compiler
# ---------------------------------------------------------------------------


class ModuleCompiler:
    """Compiles one module's declarations into a serialised unit."""

    def __init__(
        self,
        module: ast.Module,
        interface: Any,
        dep_interfaces: dict[str, Any],
        config: Any,
        deps: Iterable[str] = (),
    ) -> None:
        self.module = module
        self.module_path = module.module_path
        self.interface = interface
        self.dep_interfaces = dep_interfaces
        self.config = config
        self.debug_info = bool(
            getattr(getattr(config, "compiler", None), "debug_info", True)
        )
        self.deps = list(deps)
        self.functions: list[Any] = []
        self.structs: dict[str, list[str]] = {}
        self.enums: dict[str, dict[str, Any]] = {}
        self.classes: dict[str, dict[str, Any]] = {}
        self.global_meta: dict[str, dict[str, Any]] = {}
        self.global_order: list[str] = []
        self._collect_layouts()
        self._collect_globals()

    # -- layouts -------------------------------------------------------
    def _collect_layouts(self) -> None:
        for decl in self.module.decls:
            if isinstance(decl, ast.StructDecl):
                name = _decl_name(self.module_path, decl)
                fields = getattr(decl, "field_names", None) or [
                    f.name for f in decl.fields
                ]
                self.structs[name] = list(fields)
            elif isinstance(decl, ast.EnumDecl):
                name = _decl_name(self.module_path, decl)
                tags = getattr(decl, "variant_tags", None) or {
                    variant.name: index
                    for index, variant in enumerate(decl.variants)
                }
                variants: dict[str, dict[str, int]] = {}
                for variant in decl.variants:
                    variants[variant.name] = {
                        "tag": int(tags.get(variant.name, 0)),
                        "payload": len(variant.payload),
                    }
                self.enums[name] = {"variants": variants}
        for decl in self.module.decls:
            if isinstance(decl, ast.ClassDecl) and not getattr(
                decl, "is_team", False
            ):
                name = _decl_name(self.module_path, decl)
                fields = list(getattr(decl, "field_names", None) or [
                    f.name for f in decl.fields
                ])
                methods: dict[str, str] = {}
                for method in decl.methods:
                    target = getattr(method, "qualified_name", None) or (
                        f"{name}::{method.name}"
                    )
                    methods[method.name] = target
                base = getattr(decl, "base", None)
                base_name: str | None = None
                if base is not None:
                    base_name = getattr(base, "resolved_type", None)
                    if isinstance(base_name, typesys.NamedType):
                        base_name = base_name.name
                    else:
                        base_name = _type_expr_name(base)
                self.classes[name] = {
                    "base": base_name,
                    "fields": fields,
                    "methods": methods,
                }
        # Dependencies' layouts are needed by the linker/VM registry.
        for module_name, iface in self.dep_interfaces.items():
            for name, sig in getattr(iface, "structs", {}).items():
                qualified = name if "::" in name else _qualify(module_name, name)
                self.structs.setdefault(qualified, _struct_field_names(sig))
            for name, sig in getattr(iface, "enums", {}).items():
                qualified = name if "::" in name else _qualify(module_name, name)
                self.enums.setdefault(qualified, _enum_layout(sig))
            for name, sig in getattr(iface, "classes", {}).items():
                if getattr(sig, "is_team", False):
                    continue
                qualified = name if "::" in name else _qualify(module_name, name)
                method_map: dict[str, str] = {}
                for method in getattr(sig, "methods", ()):
                    receiver = getattr(method, "receiver_type", None)
                    owner = (
                        receiver.name
                        if isinstance(receiver, typesys.NamedType)
                        else qualified
                    )
                    method_map[method.name] = f"{owner}::{method.name}"
                self.classes.setdefault(
                    qualified,
                    {
                        "base": getattr(sig, "base", None),
                        "fields": list(sig.field_names),
                        "methods": method_map,
                    },
                )

    def _collect_globals(self) -> None:
        for decl in self.module.decls:
            if not isinstance(decl, ast.GlobalDecl) or not cfg_active(decl):
                continue
            qualified = _qualify(self.module_path, decl.name)
            prefix = "__lazy_" if decl.lazy else "__init_"
            thunk = f"{self.module_path}::{prefix}{decl.name}"
            self.global_meta[qualified] = {
                "name": qualified,
                "mutable": bool(decl.mutable),
                "lazy": bool(decl.lazy),
                "thunk": thunk,
            }
            self.global_order.append(qualified)

    def _compile_global_thunk(self, decl: ast.GlobalDecl) -> None:
        if decl.init is None:
            return
        qualified = _qualify(self.module_path, decl.name)
        thunk = self.global_meta[qualified]["thunk"]
        body = ast.Block([decl.init], decl.span)
        ret_type = getattr(decl, "global_type", None)
        synthetic = ast.FnDecl(
            name=thunk.split("::")[-1],
            type_params=[],
            params=[],
            ret=None,
            body=body,
            attrs=[],
            doc=None,
            exported=False,
            span=decl.span,
        )
        synthetic.ret_type = ret_type
        compiler = _FunctionCompiler(self, synthetic, thunk)
        function = compiler.compile()
        self.functions.append(function)

    # -- helpers -------------------------------------------------------
    def make_function(self, **kwargs: Any) -> Any:
        factory = getattr(bytecode, "make_function", None)
        if factory is not None:
            return factory(**kwargs)
        return bytecode.Function(**kwargs)

    def _compile_function(
        self,
        decl: ast.FnDecl,
        name: str,
        method_type: str | None = None,
    ) -> None:
        if decl.body is None:
            return
        compiler = _FunctionCompiler(self, decl, name, method_type=method_type)
        function = compiler.compile()
        self.functions.append(function)

    def _fallback_method_name(self, impl: ast.ImplDecl, method: ast.FnDecl) -> str:
        type_name = getattr(impl, "type_name", None)
        if not type_name:
            type_name = _type_expr_name(impl.type)
        short = str(type_name).split("::")[-1]
        return f"{self.module_path}::{short}::{method.name}"

    # -- entry ---------------------------------------------------------
    def compile(self) -> Any:
        for decl in self.module.decls:
            if not cfg_active(decl):
                continue
            if isinstance(decl, ast.FnDecl):
                name = _decl_name(self.module_path, decl)
                self._compile_function(decl, name)
            elif isinstance(decl, ast.ClassDecl):
                for method in decl.methods:
                    name = getattr(method, "qualified_name", None) or (
                        f"{self.module_path}::{decl.name}::{method.name}"
                    )
                    self._compile_function(method, name)
            elif isinstance(decl, ast.ImplDecl):
                for method in decl.methods:
                    name = getattr(method, "qualified_name", None) or (
                        self._fallback_method_name(decl, method)
                    )
                    self._compile_function(
                        method,
                        name,
                        method_type=getattr(decl, "type_name", None),
                    )
            elif isinstance(decl, ast.GlobalDecl):
                self._compile_global_thunk(decl)
        unit_factory = getattr(bytecode, "UnitObject", None)
        if unit_factory is None:  # pragma: no cover - API guard
            raise CodegenError("bytecode.UnitObject is missing")
        interface_json = (
            self.interface.to_json()
            if hasattr(self.interface, "to_json")
            else {}
        )
        try:
            return bytecode.UnitObject(
                module=self.module_path,
                functions=self.functions,
                structs=self.structs,
                enums=self.enums,
                classes=self.classes,
                deps=self.deps,
                interface_json=interface_json,
                globals=self.global_meta.values(),
            )
        except TypeError:  # pragma: no cover - older/alternative signature
            return bytecode.UnitObject(
                self.module_path, self.functions, self.structs, self.enums,
                self.deps, interface_json,
            )


def _type_expr_name(node: ast.Node) -> str:
    if isinstance(node, ast.TypeName):
        return node.name
    return "?"


def _struct_field_names(sig: Any) -> list[str]:
    """Best-effort extraction of ordered field names from a StructSig."""
    fields = getattr(sig, "fields", None)
    if fields is None:
        return []
    if isinstance(fields, dict):
        return list(fields.keys())
    result: list[str] = []
    for entry in fields:
        if isinstance(entry, tuple):
            result.append(str(entry[0]))
        else:
            result.append(str(getattr(entry, "name", entry)))
    return result


def _enum_layout(sig: Any) -> dict[str, Any]:
    variants: dict[str, dict[str, int]] = {}
    raw = getattr(sig, "variants", None)
    if isinstance(raw, dict):
        for index, (name, payload) in enumerate(raw.items()):
            payload_len = (
                len(payload)
                if isinstance(payload, (list, tuple))
                else int(getattr(payload, "payload_count", 0))
            )
            tag = getattr(payload, "tag", index) if not isinstance(
                payload, (list, tuple)
            ) else index
            variants[str(name)] = {"tag": int(tag), "payload": payload_len}
    elif isinstance(raw, (list, tuple)):
        for index, entry in enumerate(raw):
            name = getattr(entry, "name", str(entry))
            payload_len = len(getattr(entry, "payload", []) or [])
            tag = int(getattr(entry, "tag", index))
            variants[str(name)] = {"tag": tag, "payload": payload_len}
    return {"variants": variants}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def compile_module(
    module: ast.Module,
    interface: Any,
    dep_interfaces: dict[str, Any] | None = None,
    config: Any = None,
    deps: Iterable[str] = (),
) -> Any:
    """Compile one checker-annotated module into a :class:`bytecode.UnitObject`."""
    compiler = ModuleCompiler(
        module, interface, dep_interfaces or {}, config, deps=deps
    )
    return compiler.compile()


def link(
    units: list[Any],
    entry: str,
    bag: Any = None,
    entry_function: str = "main",
) -> dict[str, Any]:
    """Combine units, clone generic instantiations and produce the bundle.

    Every call to a monomorphised function ``module::fn$Int`` whose template
    ``module::fn`` exists but the specialised function does not gets a cloned
    function created here.  This is the monomorphisation step that spans module
    boundaries (and is robust to incremental cache hits for the defining unit).
    """
    functions: dict[str, Any] = {}
    unit_of: dict[str, Any] = {}
    for unit in units:
        for function in unit.functions:
            functions[function.name] = function
            unit_of[function.name] = unit

    def collect_calls() -> dict[str, list[tuple[Any, int]]]:
        missing: dict[str, list[tuple[Any, int]]] = {}
        for function in list(functions.values()):
            for index, instruction in enumerate(function.code):
                if not instruction:
                    continue
                if instruction[0] == bytecode.OP_CALL and len(instruction) >= 2:
                    target = instruction[1]
                    if isinstance(target, str) and target not in functions:
                        missing.setdefault(target, []).append((function, index))
            for const in function.consts:
                if const.get("t") == "fn":
                    target = const.get("v")
                    if isinstance(target, str) and target not in functions:
                        missing.setdefault(target, []).append((function, -1))
        return missing

    from . import langdebug

    try:
        max_rounds = int(os.environ.get("LARKIN_LINK_MAX_ROUNDS", "10000"))
    except ValueError:
        max_rounds = 10000
    changed = True
    rounds = 0
    while changed:
        changed = False
        missing = collect_calls()
        rounds += 1
        langdebug.log(
            "link/round",
            round=rounds,
            functions=len(functions),
            missing=len(missing),
            sample=",".join(list(missing)[:8]),
        )
        if rounds > max_rounds:
            raise CodegenError(
                f"monomorphisation exceeded {max_rounds} rounds "
                f"({len(functions)} functions, {len(missing)} missing targets); "
                "set LARKIN_LINK_MAX_ROUNDS to adjust or run with --langdebug"
            )
        for target, sites in missing.items():
            if target.startswith("builtin::") or target in functions:
                continue
            template_name = target.split("$")[0]
            template = functions.get(template_name)
            if template is None:
                langdebug.log(
                    "link/unresolved", target=target, sites=len(sites)
                )
                continue  # unresolved: bytecode validation will report it
            clone = copy.deepcopy(template)
            clone.name = target
            functions[target] = clone
            unit = unit_of.get(template_name)
            if unit is not None:
                unit.functions.append(clone)
            langdebug.log(
                "link/clone",
                target=target,
                template=template_name,
                code_len=len(getattr(clone, "code", [])),
            )
            changed = True
    langdebug.log("link/rounds-done", rounds=rounds, functions=len(functions))

    bundle = bytecode.program_bundle(units, entry, entry_function)
    validate = getattr(bytecode, "validate_bundle", None)
    if validate is not None:
        validate(bundle)
    return bundle

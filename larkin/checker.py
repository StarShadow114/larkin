"""Name resolution and static semantics for Larkin.

The checker mutates the AST in place, attaching exactly the semantic
annotations documented in ``docs/ARCHITECTURE.md`` section 3 (plus a small
number of codegen-internal attributes explicitly agreed with the codegen
owner).  It returns the module's exported :class:`typesys.Interface`.

Design notes
------------
* Two passes over the top-level declarations: the first one collects every
  name (so declarations are order independent) and processes imports; the
  second one resolves all type expressions and declaration annotations; the
  third one checks function bodies.
* ``typesys.ErrorType()`` is used as a poison value: once a sub-expression
  failed, further checks are suppressed so a single mistake does not produce a
  cascade of unrelated diagnostics.
* The checker never raises for ill-typed input.  All diagnostics go through
  the :class:`~larkin.diag.DiagnosticBag`.
"""

from __future__ import annotations


import dataclasses
import sys
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

from . import ast, typesys
from .diag import DiagnosticBag, Label
from .span import Span
from .typesys import (
    base_type,
    is_primitive,
    SubType,
    ANY,
    BOOL,
    CHAR,
    FLOAT,
    INT,
    STR,
    LONG,
    ERROR,
    VOID,
    ArrayType,
    ClassSig,
    EnumSig,
    ErrorType,
    FnSig,
    FnType,
    ImplSig,
    PtrType,
    Interface,
    NamedType,
    NilType,
    NIL,
    OptionalType,
    PrimType,
    RangeType,
    StructSig,
    TraitSig,
    TupleType,
    Type,
    TypeVar,
    VariantSig,
    fn_sig,
    is_assignable,
    is_concrete,
    is_numeric,
    mangle_type,
    substitute,
    type_to_str,
    unify,
)

__all__ = ["Checker", "check_module", "qualify", "module_of", "short_name"]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def qualify(module: str, name: str) -> str:
    """Return the fully qualified ``{module}::{name}`` symbol name."""
    return f"{module}::{name}" if module else name


def module_of(qualified: str) -> str:
    """Return the module part of a qualified name (``""`` when unqualified)."""
    if "::" not in qualified:
        return ""
    return qualified.rsplit("::", 1)[0]


def short_name(qualified: str) -> str:
    """Return the unqualified last segment of a qualified name."""
    if "::" not in qualified:
        return qualified
    return qualified.rsplit("::", 1)[1]


def _spelling(name: str, qualifier: Iterable[str]) -> str:
    parts = list(qualifier)
    parts.append(name)
    return "::".join(parts)


def host_target() -> str:
    """Map the host platform to a ``#cfg(target: ...)`` value."""
    platform = sys.platform
    if platform.startswith("linux"):
        return "linux"
    if platform == "darwin":
        return "macos"
    if platform.startswith("win"):
        return "windows"
    return "unknown"


_PRIMITIVES: dict[str, Type] = {
    "Int": INT,
    "Float": FLOAT,
    "Bool": BOOL,
    "Char": CHAR,
    "Str": STR,
    "Void": VOID,
    "Any": ANY,
    "Long": LONG,
    "Error": ERROR,
}

_KNOWN_ATTRIBUTES = frozenset({"inline", "test", "deprecated"})
_KNOWN_DIRECTIVES = frozenset({"cfg"})
_CFG_TARGETS = frozenset({"linux", "macos", "windows"})

_BUILTIN_NAMES = frozenset(
    {
        "print",
        "println",
        "eprintln",
        "_osdev_boot",
        "_osdev_arch",
        "_osdev_halt",
        "_osdev_uart_init",
        "_osdev_uart_putc",
        "_osdev_pmm_alloc",
        "_osdev_vmm_map",
        "_osdev_mmu_init",
        "_osdev_exceptions_init",
        "_osdev_panic",
        "_osdev_mmio_write",
        "_osdev_mmio_read",
        "_osdev_fb_init",
        "_osdev_fb_put",
        "input",
        "len",
        "push",
        "panic",
        "assert",
        "str",
        "int",
        "float",
        "cfg",
        "CustomError",
        "_fs_open",
        "_fs_read",
        "_fs_readline",
        "_fs_write",
        "_fs_close",
        "_fs_exists",
        "_fs_remove",
        "_fs_listdir",
        "_fs_mkdir",
        "_env",
        "_setenv",
        "_cwd",
        "_chdir",
        "_argv",
        "_exit",
        "_http",
        "_str_split",
        "_str_index",
        "_json_parse",
        "_json_stringify",
        "_json_get",
        "_json_array_len",
        "_json_array_get",
        "_base64_encode",
        "_base64_decode",
        "_ast_dump",
        "_ast_tokens",
        "_ast_validate",
        "_ast_format",
        "_ast_symbols",
        "_ast_diagnostics",
        "_time_now",
        "_time_unix_ms",
        "_time_sleep",
        "_time_format",
        "_time_iso8601",
        "_random_seed",
        "_random_int",
        "_random_float",
        "_random_choice",
        "_random_shuffle",
        "_path_join",
        "_path_basename",
        "_path_dirname",
        "_path_extname",
        "_path_abspath",
        "_path_normpath",
        "_path_exists",
        "_hash_sha256",
        "_hash_sha1",
        "_hash_md5",
        "_hash_crc32",
        "_net_listen",
        "_net_port",
        "_net_accept",
        "_net_connect",
        "_net_send",
        "_net_send_b64",
        "_net_recv",
        "_net_recv_b64",
        "_net_close",
        "_net_settimeout",
        "_http_timeout",
        "_http_bytes",
        "_yml_parse",
        "_yml_stringify",
        "_yml_get",
        "_yml_array_get",
        "_yml_array_len",
        "_yml_keys",
        "_yml_type",
        "_net_resolve",
        "_net_peer",
        "_net_local",
        "_net_available",
        "_net_try_accept",
        "_net_udp_listen",
        "_net_udp_send",
        "_net_udp_send_b64",
        "_net_udp_recv",
        "_net_udp_recv_b64",
        "_url_encode",
        "_url_decode",
        "_py_import",
        "_py_call",
        "_py_call_value",
        "_py_getattr",
        "_py_setattr",
        "_py_eval",
        "_py_exec",
        "_py_to_str",
        "_py_to_int",
        "_py_to_float",
        "_py_to_bool",
        "_py_is_none",
        "_py_type",
        "_isyu_run",
        "_isyu_run_code",
        "_isyu_capture",
        "_isyu_capture_code",
        "_thread_spawn",
        "_thread_join",
        "_thread_alive",
        "_thread_count",
        "_thread_current_id",
        "_mutex_new",
        "_mutex_lock",
        "_mutex_try_lock",
        "_mutex_unlock",
        "_channel_new",
        "_channel_send",
        "_channel_recv",
        "_channel_try_recv",
        "_channel_close",
        "_channel_size",
        "_atomic_new",
        "_atomic_load",
        "_atomic_store",
        "_atomic_add",
        "_thread_join_timeout",
        "_thread_result",
        "_thread_detach",
        "_thread_yield",
        "_thread_sleep",
        "_tls_set",
        "_tls_get",
        "_async_spawn",
        "_async_await",
        "_async_await_timeout",
        "_async_poll",
        "_async_state",
        "_async_run",
        "_async_sleep",
        "_async_all",
        "_async_race",
        "_async_cancel",
        "_async_count",
        "_async_pending",
        "_async_stats",
        "_sched_create",
        "_sched_spawn",
        "_sched_tick",
        "_sched_run",
        "_sched_grant",
        "_sched_yield",
        "_sched_block",
        "_sched_wake",
        "_sched_finish",
        "_sched_state",
        "_sched_priority",
        "_sched_set_priority",
        "_sched_current",
        "_sched_stats",
        "_sched_task_stats",
        "_sched_quantum",
        "_sched_close",
        "mem_alloc",
        "mem_free",
        "mem_read",
        "mem_write",
        "mem_len",
        "_vas_assemble",
        "_vas_disassemble",
        "_vas_program_size",
        "_vas_program_ops",
        "_vas_load",
        "_vas_run",
        "_vas_resume",
        "_vas_step",
        "_vas_halted",
        "_vas_pc",
        "_vas_steps",
        "_vas_privileged",
        "_vas_if_enabled",
        "_vas_export",
        "_vas_call_larkin",
        "_vas_set_sp",
        "_vas_get_sp",
        "_vas_set_pc",
        "_vas_get_pc",
        "_vas_set_privileged",
        "_vas_is_privileged",
        "_vas_halt",
        "_vas_mem_read",
        "_vas_mem_write",
        "_vas_reg_read",
        "_vas_reg_write",
        "_vas_inject_interrupt",
        "_vas_set_interrupt_handler",
        "_vas_configure",
        "_zip_entries",
        "_zip_has",
        "_zip_read",
        "_zip_read_b64",
        "_zip_write",
        "_zip_write_b64",
        "_zip_add_file",
        "_zip_extract",
        "_vas_memory_size",
        "_vas_register_count",
        "_vas_step_limit",
    }
)

def _trait_name(type_expr: Any) -> str:
    """Render a bound trait type expression as a comparable name."""
    if type_expr is None:
        return ""
    name = getattr(type_expr, "name", None)
    if name:
        qualifier = getattr(type_expr, "qualifier", None) or []
        return "::".join([*qualifier, name])
    return type_to_str(type_expr)


_BUILTIN_ARITY: dict[str, tuple[int, int]] = {
    "print": (1, 1),
    "_osdev_boot": (0, 0),
    "_osdev_arch": (0, 0),
    "_osdev_halt": (0, 0),
    "_osdev_uart_init": (0, 0),
    "_osdev_uart_putc": (1, 1),
    "_osdev_pmm_alloc": (0, 0),
    "_osdev_vmm_map": (2, 2),
    "_osdev_mmu_init": (0, 0),
    "_osdev_exceptions_init": (0, 0),
    "_osdev_panic": (1, 1),
    "_osdev_mmio_write": (2, 2),
    "_osdev_mmio_read": (1, 1),
    "_osdev_fb_init": (0, 0),
    "_osdev_fb_put": (4, 4),
    "println": (1, 1),
    "eprintln": (1, 1),
    "input": (0, 1),
    "len": (1, 1),
    "push": (2, 2),
    "panic": (1, 1),
    "assert": (1, 2),
    "str": (1, 1),
    "int": (1, 1),
    "float": (1, 1),
    "cfg": (1, 1),
    "CustomError": (3, 3),
    "_fs_open": (2, 2),
    "_fs_read": (1, 1),
    "_fs_readline": (1, 1),
    "_fs_write": (2, 2),
    "_fs_close": (1, 1),
    "_fs_exists": (1, 1),
    "_fs_remove": (1, 1),
    "_fs_listdir": (1, 1),
    "_fs_mkdir": (1, 1),
    "_env": (1, 1),
    "_setenv": (2, 2),
    "_cwd": (0, 0),
    "_chdir": (1, 1),
    "_argv": (0, 0),
    "_exit": (1, 1),
    "_http": (4, 4),
    "_str_split": (2, 2),
    "_str_index": (2, 2),
    "_json_parse": (1, 1),
    "_json_stringify": (1, 1),
    "_json_get": (2, 2),
    "_json_array_len": (1, 1),
    "_json_array_get": (2, 2),
    "_base64_encode": (1, 1),
    "_base64_decode": (1, 1),
    "_ast_dump": (1, 1),
    "_ast_tokens": (1, 1),
    "_ast_validate": (1, 1),
    "_ast_format": (1, 1),
    "_ast_symbols": (1, 1),
    "_ast_diagnostics": (1, 1),
    "_time_now": (0, 0),
    "_time_unix_ms": (0, 0),
    "_time_sleep": (1, 1),
    "_time_format": (2, 2),
    "_time_iso8601": (1, 1),
    "_random_seed": (1, 1),
    "_random_int": (2, 2),
    "_random_float": (0, 0),
    "_random_choice": (1, 1),
    "_random_shuffle": (1, 1),
    "_path_join": (2, 2),
    "_path_basename": (1, 1),
    "_path_dirname": (1, 1),
    "_path_extname": (1, 1),
    "_path_abspath": (1, 1),
    "_path_normpath": (1, 1),
    "_path_exists": (1, 1),
    "_hash_sha256": (1, 1),
    "_hash_sha1": (1, 1),
    "_hash_md5": (1, 1),
    "_hash_crc32": (1, 1),
    "_net_listen": (2, 2),
    "_net_port": (1, 1),
    "_net_accept": (1, 1),
    "_net_connect": (2, 2),
    "_net_send": (2, 2),
    "_net_send_b64": (2, 2),
    "_net_recv": (2, 2),
    "_net_recv_b64": (2, 2),
    "_net_close": (1, 1),
    "_net_settimeout": (2, 2),
    "_http_timeout": (5, 5),
    "_http_bytes": (5, 5),
    "_yml_parse": (1, 1),
    "_yml_stringify": (1, 1),
    "_yml_get": (2, 2),
    "_yml_array_get": (2, 2),
    "_yml_array_len": (1, 1),
    "_yml_keys": (1, 1),
    "_yml_type": (1, 1),
    "_net_resolve": (1, 1),
    "_net_peer": (1, 1),
    "_net_local": (1, 1),
    "_net_available": (1, 1),
    "_net_try_accept": (1, 1),
    "_net_udp_listen": (2, 2),
    "_net_udp_send": (4, 4),
    "_net_udp_send_b64": (4, 4),
    "_net_udp_recv": (2, 2),
    "_net_udp_recv_b64": (2, 2),
    "_zip_entries": (1, 1),
    "_zip_has": (2, 2),
    "_zip_read": (2, 2),
    "_zip_read_b64": (2, 2),
    "_zip_write": (3, 3),
    "_zip_write_b64": (3, 3),
    "_zip_add_file": (3, 3),
    "_zip_extract": (2, 2),
    "_url_encode": (1, 1),
    "_url_decode": (1, 1),
    "_py_import": (1, 1),
    "_py_call": (3, 3),
    "_py_call_value": (2, 2),
    "_py_getattr": (2, 2),
    "_py_setattr": (3, 3),
    "_py_eval": (1, 1),
    "_py_exec": (1, 1),
    "_py_to_str": (1, 1),
    "_py_to_int": (1, 1),
    "_py_to_float": (1, 1),
    "_py_to_bool": (1, 1),
    "_py_is_none": (1, 1),
    "_py_type": (1, 1),
    "_isyu_run": (1, 1),
    "_isyu_run_code": (1, 1),
    "_isyu_capture": (1, 1),
    "_isyu_capture_code": (1, 1),
    "_thread_spawn": (2, 2),
    "_thread_join": (1, 1),
    "_thread_alive": (1, 1),
    "_thread_count": (0, 0),
    "_thread_current_id": (0, 0),
    "_mutex_new": (0, 0),
    "_mutex_lock": (1, 1),
    "_mutex_try_lock": (1, 1),
    "_mutex_unlock": (1, 1),
    "_channel_new": (1, 1),
    "_channel_send": (2, 2),
    "_channel_recv": (2, 2),
    "_channel_try_recv": (1, 1),
    "_channel_close": (1, 1),
    "_channel_size": (1, 1),
    "_atomic_new": (1, 1),
    "_atomic_load": (1, 1),
    "_atomic_store": (2, 2),
    "_atomic_add": (2, 2),
    "_thread_join_timeout": (2, 2),
    "_thread_result": (1, 1),
    "_thread_detach": (1, 1),
    "_thread_yield": (0, 0),
    "_thread_sleep": (1, 1),
    "_tls_set": (2, 2),
    "_tls_get": (1, 1),
    "_async_spawn": (2, 2),
    "_async_await": (1, 1),
    "_async_await_timeout": (2, 2),
    "_async_poll": (1, 1),
    "_async_state": (1, 1),
    "_async_run": (1, 1),
    "_async_sleep": (1, 1),
    "_async_all": (1, 1),
    "_async_race": (1, 1),
    "_async_cancel": (1, 1),
    "_async_count": (0, 0),
    "_async_pending": (0, 0),
    "_async_stats": (0, 0),
    "_sched_create": (1, 1),
    "_sched_spawn": (4, 4),
    "_sched_tick": (1, 1),
    "_sched_run": (2, 2),
    "_sched_grant": (1, 1),
    "_sched_yield": (2, 2),
    "_sched_block": (2, 2),
    "_sched_wake": (2, 2),
    "_sched_finish": (2, 2),
    "_sched_state": (2, 2),
    "_sched_priority": (2, 2),
    "_sched_set_priority": (3, 3),
    "_sched_current": (1, 1),
    "_sched_stats": (1, 1),
    "_sched_task_stats": (2, 2),
    "_sched_quantum": (1, 1),
    "_sched_close": (1, 1),
    "mem_alloc": (1, 1),
    "mem_free": (1, 1),
    "mem_read": (2, 2),
    "mem_write": (3, 3),
    "mem_len": (1, 1),
    "_vas_assemble": (1, 1),
    "_vas_disassemble": (1, 1),
    "_vas_program_size": (1, 1),
    "_vas_program_ops": (1, 1),
    "_vas_load": (1, 1),
    "_vas_run": (1, 1),
    "_vas_resume": (0, 0),
    "_vas_step": (0, 0),
    "_vas_halted": (0, 0),
    "_vas_pc": (0, 0),
    "_vas_steps": (0, 0),
    "_vas_privileged": (0, 0),
    "_vas_if_enabled": (0, 0),
    "_vas_export": (2, 2),
    "_vas_call_larkin": (1, 1),
    "_vas_set_sp": (1, 1),
    "_vas_get_sp": (0, 0),
    "_vas_set_pc": (1, 1),
    "_vas_get_pc": (0, 0),
    "_vas_set_privileged": (1, 1),
    "_vas_is_privileged": (0, 0),
    "_vas_halt": (0, 0),
    "_vas_mem_read": (1, 1),
    "_vas_mem_write": (2, 2),
    "_vas_reg_read": (1, 1),
    "_vas_reg_write": (2, 2),
    "_vas_inject_interrupt": (1, 1),
    "_vas_set_interrupt_handler": (2, 2),
    "_vas_configure": (3, 3),
    "_vas_memory_size": (0, 0),
    "_vas_register_count": (0, 0),
    "_vas_step_limit": (0, 0),
}

_BUILTIN_RETS: dict[str, Type] = {
    "print": VOID,
    "_osdev_boot": VOID,
    "_osdev_arch": STR,
    "_osdev_halt": VOID,
    "_osdev_uart_init": VOID,
    "_osdev_uart_putc": VOID,
    "_osdev_pmm_alloc": INT,
    "_osdev_vmm_map": VOID,
    "_osdev_mmu_init": VOID,
    "_osdev_exceptions_init": VOID,
    "_osdev_panic": VOID,
    "_osdev_mmio_write": VOID,
    "_osdev_mmio_read": INT,
    "_osdev_fb_init": VOID,
    "_osdev_fb_put": VOID,
    "_ast_tokens": STR,
    "_ast_validate": BOOL,
    "_ast_format": STR,
    "_ast_symbols": STR,
    "_ast_diagnostics": STR,
    "_time_now": FLOAT,
    "_time_unix_ms": INT,
    "_time_sleep": VOID,
    "_time_format": STR,
    "_time_iso8601": STR,
    "_random_seed": VOID,
    "_random_int": INT,
    "_random_float": FLOAT,
    "_random_choice": ANY,
    "_random_shuffle": ArrayType(ANY),
    "_path_join": STR,
    "_path_basename": STR,
    "_path_dirname": STR,
    "_path_extname": STR,
    "_path_abspath": STR,
    "_path_normpath": STR,
    "_path_exists": BOOL,
    "_hash_sha256": STR,
    "_hash_sha1": STR,
    "_hash_md5": STR,
    "_hash_crc32": INT,
    "_net_listen": INT,
    "_net_port": INT,
    "_net_accept": INT,
    "_net_connect": INT,
    "_net_send": VOID,
    "_net_send_b64": VOID,
    "_net_recv": STR,
    "_net_recv_b64": STR,
    "_net_close": VOID,
    "_net_settimeout": VOID,
    "_http_timeout": STR,
    "_http_bytes": STR,
    "_yml_parse": ANY,
    "_yml_stringify": STR,
    "_yml_get": ANY,
    "_yml_array_get": ANY,
    "_yml_array_len": INT,
    "_yml_keys": ArrayType(STR),
    "_yml_type": STR,
    "_net_resolve": ArrayType(STR),
    "_net_peer": STR,
    "_net_local": STR,
    "_net_available": INT,
    "_net_try_accept": INT,
    "_net_udp_listen": INT,
    "_net_udp_send": VOID,
    "_net_udp_send_b64": VOID,
    "_net_udp_recv": ArrayType(STR),
    "_net_udp_recv_b64": ArrayType(STR),
    "_zip_entries": ArrayType(STR),
    "_zip_has": BOOL,
    "_zip_read": STR,
    "_zip_read_b64": STR,
    "_zip_write": VOID,
    "_zip_write_b64": VOID,
    "_zip_add_file": VOID,
    "_zip_extract": ArrayType(STR),
    "_url_encode": STR,
    "_url_decode": STR,

    "input": STR,
    "_py_import": ANY,
    "_py_call": ANY,
    "_py_call_value": ANY,
    "_py_getattr": ANY,
    "_py_setattr": VOID,
    "_py_eval": ANY,
    "_py_exec": VOID,
    "_py_to_str": STR,
    "_py_to_int": INT,
    "_py_to_float": FLOAT,
    "_py_to_bool": BOOL,
    "_py_is_none": BOOL,
    "_py_type": STR,
    "_isyu_run": INT,
    "_isyu_run_code": INT,
    "_isyu_capture": STR,
    "_isyu_capture_code": STR,
    "_thread_spawn": INT,
    "_thread_join": VOID,
    "_thread_alive": BOOL,
    "_thread_count": INT,
    "_thread_current_id": INT,
    "_mutex_new": INT,
    "_mutex_lock": VOID,
    "_mutex_try_lock": BOOL,
    "_mutex_unlock": VOID,
    "_channel_new": INT,
    "_channel_send": VOID,
    "_channel_recv": ANY,
    "_channel_try_recv": ANY,
    "_channel_close": VOID,
    "_channel_size": INT,
    "_atomic_new": INT,
    "_atomic_load": INT,
    "_atomic_store": VOID,
    "_atomic_add": INT,
    "_thread_join_timeout": BOOL,
    "_thread_result": ANY,
    "_thread_detach": VOID,
    "_thread_yield": VOID,
    "_thread_sleep": VOID,
    "_tls_set": VOID,
    "_tls_get": ANY,
    "_async_spawn": INT,
    "_async_await": ANY,
    "_async_await_timeout": ANY,
    "_async_poll": BOOL,
    "_async_state": INT,
    "_async_run": INT,
    "_async_sleep": INT,
    "_async_all": ANY,
    "_async_race": INT,
    "_async_cancel": BOOL,
    "_async_count": INT,
    "_async_pending": INT,
    "_async_stats": ArrayType(INT),
    "_sched_create": INT,
    "_sched_spawn": INT,
    "_sched_tick": INT,
    "_sched_run": INT,
    "_sched_grant": INT,
    "_sched_yield": INT,
    "_sched_block": INT,
    "_sched_wake": INT,
    "_sched_finish": INT,
    "_sched_state": INT,
    "_sched_priority": INT,
    "_sched_set_priority": VOID,
    "_sched_current": INT,
    "_sched_stats": ArrayType(INT),
    "_sched_task_stats": ArrayType(INT),
    "_sched_quantum": INT,
    "_sched_close": VOID,

    "println": VOID,
    "eprintln": VOID,
    "len": INT,
    "push": VOID,
    "panic": VOID,
    "assert": VOID,
    "str": STR,
    "int": INT,
    "float": FLOAT,
    "cfg": BOOL,
    "CustomError": ERROR,
    "_fs_open": INT,
    "_fs_read": STR,
    "_fs_readline": STR,
    "_fs_write": VOID,
    "_fs_close": VOID,
    "_fs_exists": BOOL,
    "_fs_remove": VOID,
    "_fs_listdir": ArrayType(STR),
    "_fs_mkdir": VOID,
    "_env": STR,
    "_setenv": VOID,
    "_cwd": STR,
    "_chdir": VOID,
    "_argv": ArrayType(STR),
    "_exit": VOID,
    "_http": STR,
    "_str_split": ArrayType(STR),
    "_str_index": INT,
    "_json_parse": ANY,
    "_json_stringify": STR,
    "_json_get": ANY,
    "_json_array_len": INT,
    "_json_array_get": ANY,
    "_base64_encode": STR,
    "_base64_decode": STR,
    "_ast_dump": STR,
    "mem_alloc": PtrType(INT),
    "mem_free": VOID,
    "mem_read": INT,
    "mem_write": VOID,
    "mem_len": INT,
    "_vas_assemble": INT,
    "_vas_disassemble": STR,
    "_vas_program_size": INT,
    "_vas_program_ops": ArrayType(STR),
    "_vas_load": VOID,
    "_vas_run": VOID,
    "_vas_resume": VOID,
    "_vas_step": VOID,
    "_vas_halted": BOOL,
    "_vas_pc": INT,
    "_vas_steps": INT,
    "_vas_privileged": BOOL,
    "_vas_if_enabled": BOOL,
    "_vas_export": VOID,
    "_vas_call_larkin": INT,
    "_vas_set_sp": VOID,
    "_vas_get_sp": INT,
    "_vas_set_pc": VOID,
    "_vas_get_pc": INT,
    "_vas_set_privileged": VOID,
    "_vas_is_privileged": BOOL,
    "_vas_halt": VOID,
    "_vas_mem_read": INT,
    "_vas_mem_write": VOID,
    "_vas_reg_read": INT,
    "_vas_reg_write": VOID,
    "_vas_inject_interrupt": VOID,
    "_vas_set_interrupt_handler": VOID,
    "_vas_configure": VOID,
    "_vas_memory_size": INT,
    "_vas_register_count": INT,
    "_vas_step_limit": INT,
}

_LABEL_PREVIOUS = "previous_definition"
_LABEL_DEFINED = "defined_here"
_LABEL_DECLARED = "declared_here"
_LABEL_METHOD_DECLARED = "method_declared_here"


# ---------------------------------------------------------------------------
# Internal records
# ---------------------------------------------------------------------------


@dataclass
class _Local:
    """One local binding (parameter, ``let``, loop variable or pattern)."""

    name: str
    type: Type
    mutable: bool
    span: Span
    kind: str  # "param" | "let" | "for" | "pattern" | "self"
    used: bool = False
    mutated: bool = False


@dataclass
class _FnContext:
    """Information about the function body currently being checked."""

    ret: Type
    receiver: Type | None
    is_method: bool


@dataclass
class _Borrow:
    """One active borrow of a local binding, scoped by checker scope depth."""

    owner: str
    owner_id: int
    kind: str  # "shared" | "mut"
    scope: int
    span: Span


@dataclass
class _Import:
    """A name bound by an ``import`` declaration."""

    name: str
    kind: str  # "module" | "function" | "struct" | "enum" | "trait"
    span: Span
    module: str = ""
    sig: FnSig | None = None
    type_name: str = ""
    type_params: tuple[str, ...] = ()
    original: str = ""


@dataclass
class _ImplInfo:
    """A collected ``impl`` block with its resolved target type."""

    decl: ast.ImplDecl
    type_name: str
    type_args: tuple[Type, ...]
    trait_name: str | None
    methods: dict[str, ast.FnDecl]
    type_params: tuple[str, ...] = ()
    sub_path: tuple[str, ...] = ()

    @property
    def is_trait_impl(self) -> bool:
        return self.trait_name is not None


@dataclass
class _TypeRef:
    """A resolved reference to a user declared type."""

    kind: str  # "struct" | "enum" | "trait"
    qualified: str
    type_params: tuple[str, ...] = ()


@dataclass
class _MethodRef:
    """A resolved method signature and its specialized target name."""

    sig: FnSig
    target: str
    decl: ast.FnDecl | None = None
    virtual: bool = False


# ---------------------------------------------------------------------------
# The checker
# ---------------------------------------------------------------------------


class Checker:
    """Static semantics for one module.

    Args:
        module: Parsed module AST (mutated in place with annotations).
        dep_interfaces: Interfaces of all importable modules, keyed by module
            path (``"util::str"``).
        bag: Destination for diagnostics.
    """

    def __init__(
        self,
        module: ast.Module,
        dep_interfaces: dict[str, Interface] | None,
        bag: DiagnosticBag,
    ) -> None:
        self.module = module
        self.dep_interfaces: dict[str, Interface] = dict(dep_interfaces or {})
        self.bag = bag
        self.module_path: str = module.module_path

        # symbol tables populated by the collection pass
        self.functions: dict[str, ast.FnDecl] = {}
        self.structs: dict[str, ast.StructDecl] = {}
        self.enums: dict[str, ast.EnumDecl] = {}
        self.traits: dict[str, ast.TraitDecl] = {}
        self.classes: dict[str, ast.ClassDecl] = {}
        self.type_aliases: dict[str, ast.TypeAliasDecl] = {}
        self.impls: list[_ImplInfo] = []
        self.globals: dict[str, ast.GlobalDecl] = {}
        self.global_types: dict[str, Type] = {}
        self.declared_subcategories: set[tuple[str, tuple[str, ...]]] = set()
        self.subcategory_uses: list[
            tuple[tuple[str, tuple[str, ...]], str, Span]
        ] = []
        self.imports: dict[str, _Import] = {}
        self.used_imports: set[str] = set()
        self.active_decls: list[ast.Decl] = []
        self.skipped: set[int] = set()
        self.decl_directives: dict[int, list[ast.Directive]] = {}

        # signatures and export information
        self.struct_sigs: dict[str, StructSig] = {}
        self.enum_sigs: dict[str, EnumSig] = {}
        self.trait_sigs: dict[str, TraitSig] = {}
        self.class_sigs: dict[str, ClassSig] = {}
        self._signing_classes: set[str] = set()
        self.decl_sigs: dict[int, FnSig] = {}
        #: v0.2.5-PreRelease1 default-argument constant values, keyed by
        #: qualified function name (aligned with ``FnSig.params``); ``None``
        #: means the parameter has no default.
        self.default_args: dict[str, list[Any]] = {}
        #: Trait bounds declared by ``[T: Show]`` / ``where`` clauses.
        self.fn_bounds: dict[str, list[tuple[str, list[str]]]] = {}
        self.deprecated: dict[str, str | None] = {}
        self.used_functions: set[str] = set()
        self._lambda_counter: int = 0
        self.borrows: list[_Borrow] = []
        self.moved: set[int] = set()

        # body-checking state
        self.scopes: list[dict[str, _Local]] = []
        self.local_log: list[_Local] = []
        self.fn_ctx: _FnContext | None = None
        self.loop_depth: int = 0
        self.defer_depth: int = 0
        self.type_params: dict[str, TypeVar] = {}
        self.team_context: str | None = None

        self._interface: Interface | None = None

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def check(self) -> Interface:
        """Run all passes and return this module's exported interface."""
        if self._interface is not None:
            return self._interface
        self._collect()
        self._resolve_signatures()
        self._check_bodies()
        self._validate_subcategories()
        self._emit_unused_imports()
        self._emit_unused_functions()
        self._interface = self._build_interface()
        return self._interface

    # ------------------------------------------------------------------
    # Pass 1: collection
    # ------------------------------------------------------------------
    def _collect(self) -> None:
        pending: list[ast.Directive] = []
        module_directives = getattr(self.module, "directives", None)
        if isinstance(module_directives, (list, tuple)):
            self._validate_directives(
                [d for d in module_directives if isinstance(d, ast.Directive)]
            )

        for decl in self.module.decls:
            if isinstance(decl, ast.Directive):
                pending.append(decl)
                continue
            directives = list(pending)
            pending = []
            attached = getattr(decl, "directives", None)
            if isinstance(attached, (list, tuple)):
                directives.extend(
                    item for item in attached if isinstance(item, ast.Directive)
                )
            self.decl_directives[id(decl)] = directives
            self._validate_directives(directives)
            if not self._directive_active(directives):
                self.skipped.add(id(decl))
                continue
            self.active_decls.append(decl)
            self._validate_attrs(decl)
            if isinstance(decl, ast.GlobalDecl):
                self._collect_global(decl)
            elif isinstance(decl, ast.ImportDecl):
                self._collect_import(decl)
            elif isinstance(decl, ast.FnDecl):
                self._declare_function(decl)
            elif isinstance(decl, ast.StructDecl):
                self._declare_type(decl.name, decl, self.structs, "struct")
            elif isinstance(decl, ast.EnumDecl):
                self._declare_type(decl.name, decl, self.enums, "enum")
            elif isinstance(decl, ast.TraitDecl):
                self._declare_type(decl.name, decl, self.traits, "trait")
            elif isinstance(decl, ast.ClassDecl):
                self._declare_type(decl.name, decl, self.classes, "class")
            elif isinstance(decl, ast.TypeAliasDecl):
                if decl.name in self.type_aliases:
                    self.bag.add("E2009", decl.span, name=decl.name)
                else:
                    self.type_aliases[decl.name] = decl
            elif isinstance(decl, ast.ImplDecl):
                pass  # collected during signature resolution
        if pending:
            self._validate_directives(pending)

    def _declare_function(self, decl: ast.FnDecl) -> None:
        previous = self.functions.get(decl.name)
        if previous is not None:
            self.bag.add(
                "E2004",
                decl.span,
                name=decl.name,
                labels=[Label(previous.span, _LABEL_PREVIOUS)],
            )
            return
        self.functions[decl.name] = decl

    def _declare_type(
        self,
        name: str,
        decl: ast.Decl,
        table: dict[str, Any],
        kind: str,
    ) -> None:
        for other_kind, other_table in (
            ("struct", self.structs),
            ("enum", self.enums),
            ("trait", self.traits),
            ("class", self.classes),
        ):
            if other_kind == kind:
                continue
            previous = other_table.get(name)
            if previous is not None:
                self.bag.add(
                    "E2004",
                    decl.span,
                    name=name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
                return
        previous = table.get(name)
        if previous is not None:
            self.bag.add(
                "E2004",
                decl.span,
                name=name,
                labels=[Label(previous.span, _LABEL_PREVIOUS)],
            )
            return
        table[name] = decl

    def _validate_directives(self, directives: Iterable[ast.Directive]) -> None:
        for directive in directives:
            if directive.name not in _KNOWN_DIRECTIVES:
                self.bag.add("W0603", directive.span, name=directive.name)
                continue
            if directive.name == "cfg":
                target = directive.args.get("target")
                if not isinstance(target, ast.StrLit) or target.value not in _CFG_TARGETS:
                    self.bag.add("W0603", directive.span, name="cfg")
                for key in directive.args:
                    if key != "target":
                        self.bag.add(
                            "W0603", directive.span, name=f"cfg({key})"
                        )

    def _directive_active(self, directives: Iterable[ast.Directive]) -> bool:
        for directive in directives:
            if directive.name != "cfg":
                continue
            target = directive.args.get("target")
            if isinstance(target, ast.StrLit) and target.value in _CFG_TARGETS:
                if target.value != host_target():
                    return False
        return True

    def _collect_global(self, decl: ast.GlobalDecl) -> None:
        previous = self.globals.get(decl.name)
        if previous is not None:
            self.bag.add(
                "E2001",
                decl.span,
                name=decl.name,
                labels=[Label(previous.span, _LABEL_DEFINED)],
            )
            return
        self.globals[decl.name] = decl

    # ------------------------------------------------------------------
    # Imports
    # ------------------------------------------------------------------
    def _collect_import(self, decl: ast.ImportDecl) -> None:
        if decl.kind == "path":
            self._collect_import_path(decl)
        elif decl.kind in ("names", "from"):
            self._collect_import_names(decl)
        elif decl.kind == "all":
            self._collect_import_all(decl)

    def _collect_import_path(self, decl: ast.ImportDecl) -> None:
        segments = [str(segment) for segment in (decl.path or [])]
        if not segments:
            self.bag.add("E0502", decl.span, module="")
            return
        full = "::".join(segments)
        if full in self.dep_interfaces:
            bind_name = decl.alias or segments[-1]
            self._bind_import(
                bind_name,
                _Import(
                    name=bind_name,
                    kind="module",
                    span=decl.span,
                    module=full,
                ),
            )
            return
        if len(segments) < 2:
            self.bag.add("E0502", decl.span, module=full)
            return
        parent = "::".join(segments[:-1])
        member = segments[-1]
        interface = self.dep_interfaces.get(parent)
        if interface is None:
            self.bag.add("E0502", decl.span, module=parent)
            return
        imported = self._member_of(interface, member, decl.span)
        if imported is None:
            return
        bind_name = decl.alias or member
        imported.name = bind_name
        imported.span = decl.span
        self._bind_import(bind_name, imported)

    def _collect_import_all(self, decl: ast.ImportDecl) -> None:
        module_path = "::".join(str(segment) for segment in (decl.path or []))
        interface = self.dep_interfaces.get(module_path)
        if interface is None:
            self.bag.add("E0502", decl.span, module=module_path)
            return
        exported: list[str] = []
        exported.extend(interface.functions)
        exported.extend(interface.structs)
        exported.extend(interface.enums)
        exported.extend(interface.traits)
        exported.extend(getattr(interface, "classes", {}))
        for name in dict.fromkeys(exported):
            imported = self._member_of(interface, name, decl.span)
            if imported is None:
                continue
            self._bind_import(name, imported)
            # A wildcard import is considered used by the import itself; do
            # not flood the user with unused-import warnings.
            self.used_imports.add(name)

    def _collect_import_names(self, decl: ast.ImportDecl) -> None:
        module_path = "::".join(str(segment) for segment in (decl.path or []))
        interface = self.dep_interfaces.get(module_path)
        if interface is None:
            self.bag.add("E0502", decl.span, module=module_path)
            return
        for entry in decl.names or []:
            imported = self._member_of(interface, entry.name, entry.span)
            if imported is None:
                continue
            bind_name = entry.alias or entry.name
            imported.name = bind_name
            imported.span = entry.span
            self._bind_import(bind_name, imported)

    def _member_of(
        self, interface: Interface, name: str, span: Span
    ) -> _Import | None:
        if name in interface.functions:
            return _Import(
                name=name,
                kind="function",
                span=span,
                module=interface.module,
                sig=interface.functions[name],
                original=name,
            )
        if name in interface.structs:
            sig = interface.structs[name]
            return _Import(
                name=name,
                kind="struct",
                span=span,
                module=interface.module,
                type_name=qualify(interface.module, name),
                type_params=sig.type_params,
                original=name,
            )
        if name in interface.enums:
            sig = interface.enums[name]
            return _Import(
                name=name,
                kind="enum",
                span=span,
                module=interface.module,
                type_name=qualify(interface.module, name),
                type_params=sig.type_params,
                original=name,
            )
        if name in interface.traits:
            sig = interface.traits[name]
            return _Import(
                name=name,
                kind="trait",
                span=span,
                module=interface.module,
                type_name=qualify(interface.module, name),
                type_params=sig.type_params,
                original=name,
            )
        if name in interface.classes:
            return _Import(
                name=name,
                kind="class",
                span=span,
                module=interface.module,
                type_name=qualify(interface.module, name),
                original=name,
            )
        self.bag.add(
            "E0503",
            span,
            name=name,
            module=interface.module,
        )
        return None

    @staticmethod
    def _interface_is_private(interface: Interface, name: str) -> bool:
        """True when ``name`` is declared but not exported by ``interface``."""
        private_names = getattr(interface, "private_names", ())
        if isinstance(private_names, (set, frozenset, list, tuple)):
            if name in private_names:
                return True
        for attribute in ("private", "all_names"):
            container = getattr(interface, attribute, None)
            if isinstance(container, (set, frozenset, list, tuple, dict)):
                try:
                    if name in container:
                        return True
                except TypeError:  # pragma: no cover - defensive
                    continue
        return False

    def _bind_import(self, name: str, imported: _Import) -> None:
        previous = self.imports.get(name)
        if previous is not None:
            self.bag.add(
                "E0504",
                imported.span,
                name=name,
                labels=[Label(previous.span, "imported_here")],
            )
            return
        self.imports[name] = imported

    def _use_import(self, name: str) -> None:
        """Record that the imported local binding ``name`` was referenced."""
        if name in self.imports:
            self.used_imports.add(name)

    def _emit_unused_imports(self) -> None:
        for name, imported in self.imports.items():
            if name in self.used_imports:
                continue
            self.bag.add("W0002", imported.span, name=name)

    # ------------------------------------------------------------------
    # Attributes
    # ------------------------------------------------------------------
    def _validate_attrs(self, decl: ast.Node) -> None:
        for attr in getattr(decl, "attrs", None) or []:
            if not isinstance(attr, ast.Attr):
                continue
            if attr.name not in _KNOWN_ATTRIBUTES:
                self.bag.add("W0602", attr.span, name=attr.name)
                continue
            if attr.name == "deprecated":
                if len(attr.args) > 1 or attr.named:
                    self.bag.add("W0602", attr.span, name="deprecated")
            elif attr.args or attr.named:
                self.bag.add("W0602", attr.span, name=attr.name)

    def _deprecation_message(self, decl: ast.Node) -> str | None:
        for attr in getattr(decl, "attrs", None) or []:
            if not isinstance(attr, ast.Attr) or attr.name != "deprecated":
                continue
            if attr.args and isinstance(attr.args[0], ast.StrLit):
                return attr.args[0].value
            return ""
        return None

    def _has_attr(self, decl: ast.Node, name: str) -> bool:
        for attr in getattr(decl, "attrs", None) or []:
            if isinstance(attr, ast.Attr) and attr.name == name:
                return True
        return False

    # ------------------------------------------------------------------
    # Pass 2: signatures
    # ------------------------------------------------------------------
    def _resolve_signatures(self) -> None:
        for decl in self.active_decls:
            if isinstance(decl, ast.StructDecl):
                self._sign_struct(decl)
            elif isinstance(decl, ast.EnumDecl):
                self._sign_enum(decl)
            elif isinstance(decl, ast.TraitDecl):
                self._sign_trait(decl)
            elif isinstance(decl, ast.ClassDecl):
                self._sign_class(decl)
            elif isinstance(decl, ast.FnDecl):
                self._sign_function(decl)
        for decl in self.active_decls:
            if isinstance(decl, ast.ImplDecl):
                self._sign_impl(decl)

    def _type_params_of(self, names: Iterable[str]) -> dict[str, TypeVar]:
        return {name: TypeVar(name) for name in names}

    def _sign_function(self, decl: ast.FnDecl) -> None:
        tps = self._type_params_of(decl.type_params)
        param_types: list[Type] = []
        seen: dict[str, ast.Param] = {}
        for param in decl.params:
            previous = seen.get(param.name)
            if previous is not None:
                self.bag.add(
                    "E2014",
                    param.span,
                    name=param.name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
            else:
                seen[param.name] = param
            if param.type is None:
                if param.name == "self":
                    self.bag.add("E2017", param.span)
                else:
                    self.bag.add("E3013", param.span)
                param_types.append(ErrorType())
            else:
                param_types.append(self._resolve_type(param.type, tps))
        if decl.ret is None:
            ret: Type = VOID
        else:
            ret = self._resolve_type(decl.ret, tps)
        decl.qualified_name = qualify(self.module_path, decl.name)
        decl.param_types = param_types
        decl.ret_type = ret
        decl.generic = bool(decl.type_params)
        decl.is_method = False
        decl.trait_name = None
        decl.receiver_type = None
        message = self._deprecation_message(decl)
        if message is not None:
            self.deprecated[decl.qualified_name] = message

    def _sign_method(
        self,
        decl: ast.FnDecl,
        receiver_type: Type,
        trait_name: str | None,
        owner_short: str,
        extra_type_params: dict[str, TypeVar] | None = None,
    ) -> None:
        tps: dict[str, TypeVar] = dict(extra_type_params or {})
        for name in decl.type_params:
            tps[name] = TypeVar(name)
        param_types: list[Type] = []
        seen: dict[str, ast.Param] = {}
        is_method = False
        for index, param in enumerate(decl.params):
            if param.name == "self" and index == 0:
                is_method = True
                if param.type is not None:
                    param.type.resolved_type = receiver_type
                continue
            previous = seen.get(param.name)
            if previous is not None:
                self.bag.add(
                    "E2014",
                    param.span,
                    name=param.name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
            else:
                seen[param.name] = param
            if param.type is None:
                self.bag.add("E3013", param.span)
                param_types.append(ErrorType())
            else:
                param_types.append(self._resolve_type(param.type, tps))
        if decl.ret is None:
            ret: Type = VOID
        else:
            ret = self._resolve_type(decl.ret, tps)
        decl.qualified_name = qualify(
            self.module_path, f"{owner_short}::{decl.name}"
        )
        decl.param_types = param_types
        decl.ret_type = ret
        decl.generic = bool(decl.type_params)
        decl.is_method = is_method
        decl.trait_name = trait_name
        decl.receiver_type = receiver_type if is_method else None
        message = self._deprecation_message(decl)
        if message is not None:
            self.deprecated[decl.qualified_name] = message
        self.decl_sigs[id(decl)] = self._build_fn_sig(decl)

    def _build_fn_sig(self, decl: ast.FnDecl) -> FnSig:
        defaults: list[Any] = []
        for param in decl.params:
            if param.name == "self":
                continue
            if param.default is None:
                defaults.append(None)
            elif self._is_const_expr(param.default):
                defaults.append(self._const_value(param.default))
            else:
                self.bag.add("E3031", param.default.span)
                defaults.append(None)
        self.default_args[decl.qualified_name] = defaults
        self.fn_bounds[decl.qualified_name] = [
            (bound.param, [_trait_name(t) for t in bound.traits])
            for bound in getattr(decl, "bounds", []) or []
        ]
        return FnSig(
            name=decl.name,
            type_params=tuple(decl.type_params or ()),
            params=tuple(getattr(decl, "param_types", []) or []),
            ret=getattr(decl, "ret_type", VOID) or VOID,
            is_method=bool(getattr(decl, "is_method", False)),
            receiver_type=getattr(decl, "receiver_type", None),
            trait_name=getattr(decl, "trait_name", None),
            static=bool(getattr(decl, "is_static", False)),
            defaults=tuple(self.default_args.get(decl.qualified_name, [])),
        )

    def _fn_sig(self, decl: ast.FnDecl) -> FnSig:
        cached = self.decl_sigs.get(id(decl))
        if cached is None:
            cached = self._build_fn_sig(decl)
            self.decl_sigs[id(decl)] = cached
        return cached

    def _sign_struct(self, decl: ast.StructDecl) -> None:
        tps = self._type_params_of(decl.type_params)
        fields: list[tuple[str, Type]] = []
        seen: dict[str, ast.FieldDecl] = {}
        for field_decl in decl.fields:
            previous = seen.get(field_decl.name)
            if previous is not None:
                self.bag.add(
                    "E2011",
                    field_decl.span,
                    field=field_decl.name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
                continue
            seen[field_decl.name] = field_decl
            fields.append(
                (field_decl.name, self._resolve_type(field_decl.type, tps))
            )
        qualified = qualify(self.module_path, decl.name)
        self.struct_sigs[qualified] = StructSig(
            name=qualified,
            type_params=tuple(decl.type_params),
            fields=tuple(fields),
        )
        decl.qualified_name = qualified
        decl.field_names = [name for name, _ in fields]
        decl.field_types = [field_type for _, field_type in fields]
        decl.generic = bool(decl.type_params)

    def _sign_enum(self, decl: ast.EnumDecl) -> None:
        tps = self._type_params_of(decl.type_params)
        variants: list[VariantSig] = []
        seen: dict[str, ast.VariantDecl] = {}
        variant_names: list[str] = []
        variant_tags: dict[str, int] = {}
        variant_payloads: dict[str, list[Type]] = {}
        for tag, variant in enumerate(decl.variants):
            previous = seen.get(variant.name)
            if previous is not None:
                self.bag.add(
                    "E2004",
                    variant.span,
                    name=variant.name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
                continue
            seen[variant.name] = variant
            payload = tuple(
                self._resolve_type(item, tps) for item in variant.payload
            )
            variants.append(VariantSig(variant.name, tag, payload))
            variant_names.append(variant.name)
            variant_tags[variant.name] = tag
            variant_payloads[variant.name] = list(payload)
        qualified = qualify(self.module_path, decl.name)
        self.enum_sigs[qualified] = EnumSig(
            name=qualified,
            type_params=tuple(decl.type_params),
            variants=tuple(variants),
        )
        decl.qualified_name = qualified
        decl.variant_names = variant_names
        decl.variant_tags = variant_tags
        decl.variant_payloads = variant_payloads
        decl.generic = bool(decl.type_params)

    def _method_uses_receiver(self, decl: ast.FnDecl) -> bool:
        """True when a method body mentions ``self`` or ``super`` anywhere.

        Used to decide whether a class/team method is callable directly as
        ``Class::fn(...)``: only methods that never touch the receiver (and are
        not ``init``) are static members.
        """
        if decl.body is None:
            return True
        stack: list[ast.Node] = [decl.body]
        while stack:
            node = stack.pop()
            if isinstance(node, ast.SuperExpr):
                return True
            if isinstance(node, ast.Var) and node.name == "self":
                return True
            if isinstance(node, ast.Path) and any(
                segment == "self" for segment in node.segments
            ):
                return True
            stack.extend(node.children())
        return False

    def _sign_class(self, decl: ast.ClassDecl) -> None:
        qualified = qualify(self.module_path, decl.name)
        if qualified in self.class_sigs:
            return
        if qualified in self._signing_classes:
            self.bag.add("E2003", decl.span, name=decl.name)
            return
        self._signing_classes.add(qualified)
        base: str | None = None
        base_sig: ClassSig | None = None
        if decl.base is not None:
            base_type = self._resolve_type(decl.base, {})
            if isinstance(base_type, NamedType):
                if base_type.name in self.class_sigs:
                    base = base_type.name
                    base_sig = self.class_sigs[base]
                else:
                    base_decl: ast.ClassDecl | None = None
                    if module_of(base_type.name) == self.module_path:
                        base_decl = self.classes.get(short_name(base_type.name))
                    if base_decl is not None:
                        # The base may be declared later in the same module.
                        self._sign_class(base_decl)
                        base_sig = self.class_sigs.get(base_type.name)
                        if base_sig is not None:
                            base = base_type.name
                    else:
                        # The base may live in an imported module.
                        dep_sig = self._dep_class_sig(base_type.name)
                        if dep_sig is not None:
                            base_sig = dep_sig
                            base = base_type.name
            if base is None:
                self.bag.add("E2003", decl.span, name=decl.name)
        inherited_fields: list[tuple[str, Type]] = list(
            base_sig.fields if base_sig is not None else []
        )
        inherited_methods: list[FnSig] = list(
            base_sig.methods if base_sig is not None else []
        )
        field_names = [name for name, _ in inherited_fields]
        for field in decl.fields:
            if field.name in field_names:
                self.bag.add(
                    "E2004", field.span, name=field.name,
                )
                continue
            field_type = self._resolve_type(field.type, {})
            inherited_fields.append((field.name, field_type))
            field_names.append(field.name)
        decl.field_names = list(field_names)
        methods: list[FnSig] = []
        own_method_names: set[str] = set()
        for method in decl.methods:
            if method.name in own_method_names:
                self.bag.add("E2004", method.span, name=method.name)
                continue
            own_method_names.add(method.name)
            self._sign_method(
                method,
                NamedType(qualified),
                None,
                decl.name,
            )
            is_static = (
                method.name != "init"
                and not self._method_uses_receiver(method)
            )
            method.is_static = is_static
            self.decl_sigs[id(method)] = self._build_fn_sig(method)
            methods.append(self._fn_sig(method))
        # Overrides replace inherited methods with the same name.
        merged: list[FnSig] = [
            inherited for inherited in inherited_methods
            if inherited.name not in own_method_names
        ]
        merged.extend(methods)
        if not any(method.name == "init" for method in merged):
            init_sig = None
        else:
            init_sig = next(method for method in merged if method.name == "init")
        decl.field_types = [field_type for _, field_type in inherited_fields]
        decl.methods_by_name = {method.name: method for method in decl.methods}
        signature = ClassSig(
            name=qualified,
            base=base,
            fields=tuple(inherited_fields),
            methods=tuple(merged),
            is_team=bool(getattr(decl, "is_team", False)),
        )
        self.class_sigs[qualified] = signature
        self._signing_classes.discard(qualified)

    def _sign_trait(self, decl: ast.TraitDecl) -> None:
        qualified = qualify(self.module_path, decl.name)
        tps = self._type_params_of(decl.type_params)
        receiver = NamedType(
            qualified, tuple(TypeVar(name) for name in decl.type_params)
        )
        methods: dict[str, FnSig] = {}
        method_spans: dict[str, Span] = {}
        for method in decl.methods:
            self._validate_attrs(method)
            previous_span = method_spans.get(method.name)
            if previous_span is not None:
                self.bag.add(
                    "E2004",
                    method.span,
                    name=method.name,
                    labels=[Label(previous_span, _LABEL_PREVIOUS)],
                )
            else:
                method_spans[method.name] = method.span
            self._sign_method(method, receiver, qualified, decl.name, tps)
            if method.name not in methods:
                methods[method.name] = self._fn_sig(method)
        self.trait_sigs[qualified] = TraitSig(
            name=qualified,
            type_params=tuple(decl.type_params),
            methods=tuple(methods.values()),
        )
        decl.qualified_name = qualified
        decl.method_sigs = methods

    def _sign_impl(self, decl: ast.ImplDecl) -> None:
        # ``impl Box[T]`` introduces the struct's type parameters for the whole
        # block, so they must be in scope before the trait header is resolved.
        impl_params: dict[str, TypeVar] = {}
        if isinstance(decl.type, ast.TypeName):
            reference = self._lookup_type_ref(
                decl.type.name, decl.type.qualifier
            )
            if (
                reference is not None
                and reference.type_params
                and len(decl.type.args) == len(reference.type_params)
            ):
                for param_name, argument in zip(
                    reference.type_params, decl.type.args
                ):
                    if (
                        isinstance(argument, ast.TypeName)
                        and not argument.args
                        and not argument.qualifier
                        and argument.name == param_name
                    ):
                        impl_params[param_name] = TypeVar(param_name)
        trait_type: NamedType | None = None
        if decl.trait is not None:
            resolved_trait = self._resolve_type(
                decl.trait, impl_params, allow_trait=True
            )
            if isinstance(resolved_trait, NamedType):
                trait_sig = self._trait_sig(resolved_trait.name)
                if trait_sig is None:
                    self.bag.add(
                        "E3001",
                        decl.trait.span,
                        expected="trait",
                        found=type_to_str(resolved_trait),
                    )
                else:
                    trait_type = resolved_trait
            elif not isinstance(resolved_trait, ErrorType):
                self.bag.add(
                    "E3001",
                    decl.trait.span,
                    expected="trait",
                    found=type_to_str(resolved_trait),
                )
        target = self._resolve_type(decl.type, impl_params)
        sub_path: tuple[str, ...] = ()
        base_target: NamedType | None = None
        if isinstance(target, SubType) and isinstance(target.base, NamedType):
            base_target = target.base
            sub_path = target.path
            self.declared_subcategories.add((base_target.name, sub_path))
        elif isinstance(target, NamedType):
            base_target = target
        if base_target is None:
            if not isinstance(target, ErrorType):
                self.bag.add("E3025", decl.type.span, name=type_to_str(target))
            base_target = NamedType("", ())
            decl.type_name = ""
        else:
            decl.type_name = base_target.name
            if not self._is_local_type(base_target.name):
                self.bag.add("E3025", decl.type.span, name=base_target.name)
        decl.trait_name = trait_type.name if trait_type is not None else None
        owner_short = short_name(base_target.name) if base_target.name else ""
        if sub_path:
            owner_short = owner_short + "::" + "::".join(sub_path)
        receiver_type: Type = (
            SubType(NamedType(base_target.name, base_target.args), sub_path)
            if sub_path
            else (
                NamedType(base_target.name, base_target.args)
                if base_target.name
                else ErrorType()
            )
        )
        methods: dict[str, ast.FnDecl] = {}
        method_spans: dict[str, Span] = {}
        for method in decl.methods:
            self._validate_attrs(method)
            previous_span = method_spans.get(method.name)
            if previous_span is not None:
                self.bag.add(
                    "E2004",
                    method.span,
                    name=method.name,
                    labels=[Label(previous_span, _LABEL_PREVIOUS)],
                )
            else:
                method_spans[method.name] = method.span
            self._sign_method(
                method,
                receiver_type,
                decl.trait_name,
                owner_short,
                extra_type_params=impl_params,
            )
            if method.name not in methods:
                methods[method.name] = method
        info = _ImplInfo(
            decl=decl,
            type_name=base_target.name,
            type_args=base_target.args,
            trait_name=decl.trait_name,
            methods=methods,
            type_params=tuple(impl_params),
            sub_path=sub_path,
        )
        self.impls.append(info)
        if trait_type is not None:
            self._check_impl_completeness(info, trait_type)

    def _check_impl_completeness(
        self, info: _ImplInfo, trait_type: NamedType
    ) -> None:
        trait_sig = self._trait_sig(trait_type.name)
        if trait_sig is None:
            return
        mapping: dict[str, Type] = {}
        if len(trait_sig.type_params) == len(trait_type.args):
            mapping = dict(zip(trait_sig.type_params, trait_type.args))
        trait_methods = trait_sig.method_map()
        for name, trait_method in trait_methods.items():
            implemented = info.methods.get(name)
            if implemented is None:
                labels: list[Label] = []
                declaring = self.traits.get(short_name(trait_type.name))
                if declaring is not None:
                    for candidate in declaring.methods:
                        if candidate.name == name:
                            labels.append(
                                Label(candidate.span, _LABEL_METHOD_DECLARED)
                            )
                            break
                self.bag.add(
                    "E3019",
                    info.decl.span,
                    name=name,
                    labels=labels,
                )
                continue
            expected_params = tuple(
                substitute(param, mapping) for param in trait_method.params
            )
            expected_ret = substitute(trait_method.ret, mapping)
            actual = self._fn_sig(implemented)
            mismatch = len(expected_params) != len(actual.params)
            if not mismatch:
                mismatch = any(
                    not (
                        is_assignable(expected, actual_param)
                        and is_assignable(actual_param, expected)
                    )
                    for expected, actual_param in zip(
                        expected_params, actual.params
                    )
                )
            if not mismatch:
                mismatch = not (
                    is_assignable(expected_ret, actual.ret)
                    and is_assignable(actual.ret, expected_ret)
                )
            if mismatch:
                self.bag.add(
                    "E3001",
                    implemented.span,
                    expected=type_to_str(expected_ret),
                    found=type_to_str(actual.ret),
                )

    def _is_local_type(self, qualified: str) -> bool:
        if module_of(qualified) != self.module_path:
            return False
        name = short_name(qualified)
        return (
            name in self.structs
            or name in self.enums
            or name in self.traits
        )

    # ------------------------------------------------------------------
    # Type expression resolution
    # ------------------------------------------------------------------
    _BUILTIN_SUBCATEGORIES: dict[str, frozenset[str]] = {
        "Int": frozenset({"Signed", "Unsigned"}),
        "Float": frozenset({"Finite", "Infinite"}),
        "Str": frozenset({"Utf8", "Raw"}),
    }

    def _resolve_subcategory(
        self, texpr: ast.TypeName, report: bool
    ) -> Type | None:
        """Resolve ``Base::Sub`` into a :class:`SubType` when applicable."""
        parts = list(texpr.qualifier) + [texpr.name]
        if not texpr.qualifier or not parts[-1]:
            return None
        head = parts[0]
        if head in _PRIMITIVES and len(parts) > 1:
            allowed = self._BUILTIN_SUBCATEGORIES.get(head)
            if allowed is not None and parts[1] not in allowed:
                if report:
                    self.bag.add(
                        "E0710",
                        texpr.span,
                        name="::".join(parts),
                    )
                return ErrorType()
            return SubType(_PRIMITIVES[head], tuple(parts[1:]))
        # Custom subcategory: find the longest prefix that names a type.
        for split in range(len(parts) - 1, 0, -1):
            base_name = parts[split - 1]
            base_qualifier = parts[: split - 1]
            reference = self._lookup_type_ref(base_name, base_qualifier)
            if reference is None:
                continue
            path = tuple(parts[split:])
            key = (reference.qualified, path)
            self.subcategory_uses.append((key, "::".join(parts), texpr.span))
            return SubType(NamedType(reference.qualified), path)
        return None

    def _validate_subcategories(self) -> None:
        for key, spelling, span in self.subcategory_uses:
            if key not in self.declared_subcategories:
                self.bag.add("E0710", span, name=spelling)

    def _resolve_type(
        self,
        texpr: ast.TypeExpr | None,
        tps: Mapping[str, TypeVar],
        *,
        allow_trait: bool = False,
        report: bool = True,
    ) -> Type:
        if texpr is None:
            return ErrorType()
        result: Type = ErrorType()
        if isinstance(texpr, ast.TypeName):
            args = tuple(
                self._resolve_type(arg, tps, allow_trait=allow_trait, report=report)
                for arg in (texpr.args or [])
            )
            if texpr.qualifier and not texpr.name in tps:
                subcategory = self._resolve_subcategory(texpr, report)
                if subcategory is not None:
                    if args and report:
                        self.bag.add(
                            "E3016", texpr.span, n=0, found=len(args)
                        )
                    return subcategory
            if not texpr.qualifier and texpr.name in tps:
                if args:
                    if report:
                        self.bag.add(
                            "E3016",
                            texpr.span,
                            n=0,
                            found=len(args),
                        )
                result = tps[texpr.name]
            else:
                alias = (
                    self.type_aliases.get(texpr.name)
                    if not texpr.qualifier
                    else None
                )
                if alias is not None and not alias.newtype:
                    mapping: dict[str, TypeVar] = {}
                    if alias.type_params:
                        if len(args) != len(alias.type_params):
                            if report:
                                self.bag.add(
                                    "E3016", texpr.span,
                                    n=len(alias.type_params), found=len(args),
                                )
                        else:
                            mapping = dict(zip(alias.type_params, args))
                    resolved = self._resolve_type(
                        alias.target, mapping, allow_trait=allow_trait, report=report
                    )
                    texpr.resolved_type = resolved
                    return resolved
                primitive = (
                    _PRIMITIVES.get(texpr.name)
                    if not texpr.qualifier
                    else None
                )
                if primitive is not None:
                    if args:
                        if report:
                            self.bag.add(
                                "E3016",
                                texpr.span,
                                n=0,
                                found=len(args),
                            )
                    result = primitive
                else:
                    reference = self._lookup_type_ref(
                        texpr.name, texpr.qualifier
                    )
                    if reference is None:
                        if report:
                            self.bag.add(
                                "E2003",
                                texpr.span,
                                name=_spelling(texpr.name, texpr.qualifier),
                            )
                        result = ErrorType()
                    elif reference.kind == "trait" and not allow_trait:
                        if report:
                            self.bag.add(
                                "E3020", texpr.span, name=reference.qualified
                            )
                        result = ErrorType()
                    elif reference.kind == "class" and self._is_team_qualified(
                        reference.qualified
                    ):
                        # A team is a function namespace, not a type.
                        if report:
                            self.bag.add(
                                "E2024",
                                texpr.span,
                                name=short_name(reference.qualified),
                            )
                        result = ErrorType()
                    else:
                        if len(args) != len(reference.type_params):
                            if report:
                                self.bag.add(
                                    "E3016",
                                    texpr.span,
                                    n=len(reference.type_params),
                                    found=len(args),
                                )
                        result = NamedType(reference.qualified, args)
        elif isinstance(texpr, ast.TypeArray):
            result = ArrayType(
                self._resolve_type(texpr.elem, tps, allow_trait=allow_trait, report=report)
            )
        elif isinstance(texpr, ast.TypeTuple):
            result = TupleType(
                tuple(
                    self._resolve_type(item, tps, allow_trait=allow_trait, report=report)
                    for item in texpr.items
                )
            )
        elif isinstance(texpr, ast.TypeFn):
            params = tuple(
                self._resolve_type(param, tps, allow_trait=allow_trait, report=report)
                for param in texpr.params
            )
            ret = (
                VOID
                if texpr.ret is None
                else self._resolve_type(
                    texpr.ret, tps, allow_trait=allow_trait, report=report
                )
            )
            result = FnType(params, ret)
        elif isinstance(texpr, ast.TypePtr):
            result = PtrType(
                self._resolve_type(
                    texpr.inner, tps, allow_trait=allow_trait, report=report
                )
            )
        elif isinstance(texpr, ast.TypeOptional):
            result = OptionalType(
                self._resolve_type(
                    texpr.inner, tps, allow_trait=allow_trait, report=report
                )
            )
        else:
            if report:
                self.bag.add(
                    "E3027",
                    getattr(texpr, "span", self.module.span),
                    feature=f"type {type(texpr).__name__}",
                )
            result = ErrorType()
        texpr.resolved_type = result
        return result

    def _lookup_type_ref(
        self, name: str, qualifier: Iterable[str]
    ) -> _TypeRef | None:
        qualifier = list(qualifier or [])
        if qualifier:
            module_path = self._resolve_module_prefix(qualifier)
            if module_path is None:
                return None
            if module_path == self.module_path:
                return self._local_type_ref(name)
            interface = self.dep_interfaces.get(module_path)
            if interface is None:
                return None
            qualified = qualify(module_path, name)
            if name in interface.structs:
                return _TypeRef(
                    "struct", qualified, interface.structs[name].type_params
                )
            if name in interface.enums:
                return _TypeRef(
                    "enum", qualified, interface.enums[name].type_params
                )
            if name in interface.traits:
                return _TypeRef(
                    "trait", qualified, interface.traits[name].type_params
                )
            if name in interface.classes:
                return _TypeRef("class", qualified, ())
            return None
        local = self._local_type_ref(name)
        if local is not None:
            return local
        imported = self.imports.get(name)
        if imported is not None and imported.kind in (
            "struct",
            "enum",
            "trait",
            "class",
        ):
            self._use_import(name)
            return _TypeRef(
                imported.kind, imported.type_name, imported.type_params
            )
        return None

    def _local_type_ref(self, name: str) -> _TypeRef | None:
        qualified = qualify(self.module_path, name)
        if name in self.structs:
            return _TypeRef(
                "struct", qualified, tuple(self.structs[name].type_params)
            )
        if name in self.enums:
            return _TypeRef(
                "enum", qualified, tuple(self.enums[name].type_params)
            )
        if name in self.traits:
            return _TypeRef(
                "trait", qualified, tuple(self.traits[name].type_params)
            )
        if name in self.classes:
            return _TypeRef("class", qualified, ())
        return None

    def _resolve_module_prefix(self, qualifier: list[str]) -> str | None:
        if not qualifier:
            return None
        first = qualifier[0]
        imported = self.imports.get(first)
        if imported is not None and imported.kind == "module":
            self._use_import(first)
            if len(qualifier) == 1:
                return imported.module
            return imported.module + "::" + "::".join(qualifier[1:])
        candidate = "::".join(qualifier)
        if candidate in self.dep_interfaces:
            return candidate
        if candidate == self.module_path:
            return candidate
        return None

    # ------------------------------------------------------------------
    # Signature lookups
    # ------------------------------------------------------------------
    def _struct_sig(self, named: NamedType) -> StructSig | None:
        local = self.struct_sigs.get(named.name)
        if local is not None:
            return local
        interface = self.dep_interfaces.get(module_of(named.name))
        if interface is None:
            return None
        return interface.structs.get(short_name(named.name))

    def _enum_sig(self, qualified: str) -> EnumSig | None:
        local = self.enum_sigs.get(qualified)
        if local is not None:
            return local
        interface = self.dep_interfaces.get(module_of(qualified))
        if interface is None:
            return None
        return interface.enums.get(short_name(qualified))

    def _trait_sig(self, qualified: str) -> TraitSig | None:
        local = self.trait_sigs.get(qualified)
        if local is not None:
            return local
        interface = self.dep_interfaces.get(module_of(qualified))
        if interface is None:
            return None
        return interface.traits.get(short_name(qualified))

    def _dep_class_sig(self, qualified: str) -> ClassSig | None:
        module = module_of(qualified)
        interface = self.dep_interfaces.get(module)
        if interface is None:
            return None
        return interface.classes.get(short_name(qualified))

    def _is_team_qualified(self, qualified: str) -> bool:
        """True when ``qualified`` names a ``team`` (local or imported)."""
        if module_of(qualified) == self.module_path:
            decl = self.classes.get(short_name(qualified))
            if decl is not None:
                return bool(getattr(decl, "is_team", False))
        signature = self._dep_class_sig(qualified)
        return bool(getattr(signature, "is_team", False))

    def _class_member_call(
        self, segments: list[str]
    ) -> tuple[ClassSig, FnSig, str] | None:
        """Resolve ``Class::member`` (local, imported or qualified) to a member.

        Returns ``(class_sig, member_sig, target_qualified_name)`` or ``None``
        when the path does not name a class/team member (the caller then falls
        back to construction or a generic path error).
        """
        if len(segments) < 2:
            return None
        class_name = segments[-2]
        member_name = segments[-1]
        qualifier = segments[:-2]
        reference = self._lookup_type_ref(class_name, qualifier)
        if reference is None or reference.kind != "class":
            return None
        class_sig = self.class_sigs.get(reference.qualified) or self._dep_class_sig(
            reference.qualified
        )
        if class_sig is None:
            return None
        member = class_sig.method_map().get(member_name)
        if member is None:
            return None
        receiver = member.receiver_type
        declaring = (
            receiver.name
            if isinstance(receiver, NamedType)
            else class_sig.name
        )
        return class_sig, member, f"{declaring}::{member_name}"

    def _team_member_call(
        self, team_qualified: str, member_name: str
    ) -> tuple[FnSig, str, str, bool] | None:
        """Resolve an unqualified sibling call inside a team body.

        Returns ``(sig, target, team_short_name, is_static)`` or ``None`` when
        the name is not a member of the enclosing team.
        """
        class_sig = self.class_sigs.get(team_qualified) or self._dep_class_sig(
            team_qualified
        )
        if class_sig is None:
            return None
        member = class_sig.method_map().get(member_name)
        if member is None:
            return None
        receiver = member.receiver_type
        declaring = (
            receiver.name if isinstance(receiver, NamedType) else class_sig.name
        )
        is_static = (
            bool(getattr(member, "static", False)) and member_name != "init"
        )
        return (
            member,
            f"{declaring}::{member_name}",
            short_name(class_sig.name),
            is_static,
        )

    def _lookup_function(self, name: str) -> tuple[FnSig, str, str] | None:
        decl = self.functions.get(name)
        if decl is not None:
            return (self._fn_sig(decl), decl.qualified_name, self.module_path)
        imported = self.imports.get(name)
        if imported is not None and imported.kind == "function" and imported.sig:
            self._use_import(name)
            item_name = imported.original or name
            return (
                imported.sig,
                qualify(imported.module, item_name),
                imported.module,
            )
        return None

    def _lookup_path_function(
        self, segments: list[str]
    ) -> tuple[FnSig, str, str] | None:
        if len(segments) < 2:
            return None
        head = segments[0]
        imported = self.imports.get(head)
        if imported is not None:
            if imported.kind != "module":
                return None
            self._use_import(head)
            located = self._split_module_member(imported.module, segments[1:])
            if located is None:
                return None
            module_path, member = located
            interface = self.dep_interfaces.get(module_path)
            if interface is None or member not in interface.functions:
                return None
            return (
                interface.functions[member],
                qualify(module_path, member),
                module_path,
            )
        module_path = "::".join(segments[:-1])
        member = segments[-1]
        if module_path == self.module_path:
            decl = self.functions.get(member)
            if decl is not None:
                return (self._fn_sig(decl), decl.qualified_name, self.module_path)
        interface = self.dep_interfaces.get(module_path)
        if interface is not None and member in interface.functions:
            return (
                interface.functions[member],
                qualify(module_path, member),
                module_path,
            )
        return None

    @staticmethod
    def _split_module_member(
        base: str, rest: list[str]
    ) -> tuple[str, str] | None:
        if not rest:
            return None
        if len(rest) == 1:
            return (base, rest[0])
        return (base + "::" + "::".join(rest[:-1]), rest[-1])

    def _resolve_enum_variant_ref(
        self, segments: list[str]
    ) -> tuple[EnumSig, str, VariantSig | None] | None:
        """Resolve ``Enum::Variant`` (or ``module::Enum::Variant``).

        Returns ``(enum_sig, qualified_enum_name, variant)`` where ``variant``
        is ``None`` when the enum exists but the variant does not; callers
        report E2012 in that case (with the correct span).
        """
        if len(segments) < 2:
            return None
        enum_qualified: str | None = None
        variant_name: str | None = None
        head = segments[0]
        imported = self.imports.get(head)
        if imported is not None and imported.kind == "module":
            self._use_import(head)
            rest = segments[1:]
            if len(rest) == 2:
                interface = self.dep_interfaces.get(imported.module)
                if interface is not None and rest[0] in interface.enums:
                    enum_qualified = qualify(imported.module, rest[0])
                    variant_name = rest[1]
            elif len(rest) > 2:
                module_path = imported.module + "::" + "::".join(rest[:-2])
                interface = self.dep_interfaces.get(module_path)
                if interface is not None and rest[-2] in interface.enums:
                    enum_qualified = qualify(module_path, rest[-2])
                    variant_name = rest[-1]
        else:
            reference = self._lookup_type_ref(segments[0], [])
            if reference is not None and reference.kind == "enum":
                enum_qualified = reference.qualified
                variant_name = segments[1] if len(segments) == 2 else None
        if enum_qualified is None or variant_name is None:
            return None
        enum_sig = self._enum_sig(enum_qualified)
        if enum_sig is None:
            return None
        variant = enum_sig.variant_map().get(variant_name)
        return enum_sig, enum_qualified, variant

    def _specialize_method_sig(
        self, signature: FnSig, type_params: tuple[str, ...], receiver: NamedType
    ) -> FnSig:
        """Substitute an impl block's type parameters with receiver arguments."""
        if not type_params or len(type_params) != len(receiver.args):
            return signature
        mapping = dict(zip(type_params, receiver.args))
        return FnSig(
            name=signature.name,
            type_params=signature.type_params,
            params=tuple(substitute(item, mapping) for item in signature.params),
            ret=substitute(signature.ret, mapping),
            is_method=signature.is_method,
            receiver_type=(
                substitute(signature.receiver_type, mapping)
                if signature.receiver_type is not None
                else None
            ),
            trait_name=signature.trait_name,
        )

    def _find_method(self, receiver: Type, name: str) -> _MethodRef | None:
        sub_path: tuple[str, ...] = ()
        if isinstance(receiver, SubType):
            sub_path = receiver.path
            receiver = receiver.base
        if not isinstance(receiver, NamedType):
            return None
        base = receiver.name
        class_sig = self.class_sigs.get(base) or self._dep_class_sig(base)
        if class_sig is not None:
            signature = class_sig.method_map().get(name)
            if signature is None:
                return None
            declaring = signature.receiver_type
            declaring_name = (
                declaring.name
                if isinstance(declaring, NamedType)
                else base
            )
            return _MethodRef(
                signature,
                f"{declaring_name}::{name}",
                virtual=True,
            )
        if sub_path:
            for impl in self.impls:
                if impl.type_name != base or impl.sub_path != sub_path:
                    continue
                decl = impl.methods.get(name)
                if decl is not None:
                    signature = self._specialize_method_sig(
                        self._fn_sig(decl), impl.type_params, receiver
                    )
                    return _MethodRef(signature, decl.qualified_name, decl)
        # local inherent impls
        for impl in self.impls:
            if impl.is_trait_impl or impl.type_name != base:
                continue
            if impl.sub_path:
                continue
            decl = impl.methods.get(name)
            if decl is not None:
                signature = self._specialize_method_sig(
                    self._fn_sig(decl), impl.type_params, receiver
                )
                return _MethodRef(signature, decl.qualified_name, decl)
        # local trait impls
        for impl in self.impls:
            if not impl.is_trait_impl or impl.type_name != base:
                continue
            decl = impl.methods.get(name)
            if decl is not None:
                signature = self._specialize_method_sig(
                    self._fn_sig(decl), impl.type_params, receiver
                )
                return _MethodRef(signature, decl.qualified_name, decl)
        return self._find_imported_method(base, name, receiver)

    def _find_imported_method(
        self, base: str, name: str, receiver: NamedType
    ) -> _MethodRef | None:
        short = short_name(base)
        for want_trait in (False, True):
            for module in sorted(self.dep_interfaces):
                interface = self.dep_interfaces[module]
                for impl in interface.impls:
                    if impl.type_name != base:
                        continue
                    if (impl.trait_name is not None) != want_trait:
                        continue
                    for signature in impl.methods:
                        if signature.name == name:
                            return _MethodRef(
                                self._specialize_method_sig(
                                    signature, impl.type_params, receiver
                                ),
                                qualify(module, f"{short}::{name}"),
                                None,
                            )
        return None

    # ------------------------------------------------------------------
    # Pass 3: bodies
    # ------------------------------------------------------------------
    def _check_bodies(self) -> None:
        # Global initializers are checked first so functions can use them
        # regardless of declaration order.
        for decl in self.active_decls:
            if isinstance(decl, ast.GlobalDecl):
                self._check_global(decl)
        for decl in self.active_decls:
            if isinstance(decl, ast.GlobalDecl):
                continue
            if isinstance(decl, ast.FnDecl):
                self._check_function(decl, None, None)
            elif isinstance(decl, ast.ClassDecl):
                receiver = NamedType(qualify(self.module_path, decl.name))
                team_name = (
                    qualify(self.module_path, decl.name)
                    if getattr(decl, "is_team", False)
                    else None
                )
                for method in decl.methods:
                    self._check_function(
                        method, receiver, None, team_name=team_name
                    )
            elif isinstance(decl, ast.ImplDecl):
                target: Type = (
                    NamedType(decl.type_name)
                    if getattr(decl, "type_name", "")
                    else ErrorType()
                )
                info = next(
                    (item for item in self.impls if item.decl is decl), None
                )
                if info is not None:
                    target = (
                        SubType(
                            NamedType(info.type_name, info.type_args),
                            info.sub_path,
                        )
                        if info.sub_path
                        else (
                            NamedType(info.type_name, info.type_args)
                            if info.type_name
                            else ErrorType()
                        )
                    )
                impl_params: dict[str, TypeVar] = {}
                if info is not None:
                    impl_params = {
                        name: TypeVar(name) for name in info.type_params
                    }
                for method in decl.methods:
                    self._check_function(
                        method,
                        target,
                        decl.trait_name,
                        extra_type_params=impl_params,
                    )
            elif isinstance(decl, ast.TraitDecl):
                receiver = NamedType(
                    qualify(self.module_path, decl.name),
                    tuple(TypeVar(name) for name in decl.type_params),
                )
                for method in decl.methods:
                    if method.body is not None:
                        self._check_function(
                            method,
                            receiver,
                            qualify(self.module_path, decl.name),
                        )

    def _const_value(self, node: ast.Expr) -> Any:
        """Evaluate a ``const`` default expression to a JSON scalar."""
        if isinstance(node, ast.IntLit):
            return node.value
        if isinstance(node, ast.FloatLit):
            return node.value
        if isinstance(node, ast.BoolLit):
            return node.value
        if isinstance(node, ast.StrLit):
            return node.value
        if isinstance(node, ast.CharLit):
            return node.value
        if isinstance(node, ast.NilLit):
            return None
        if isinstance(node, ast.Unary):
            value = self._const_value(node.operand)
            if node.op == "-":
                return -value
            if node.op == "+":
                return +value
            if node.op == "~":
                return ~value
            if node.op == "not":
                return not value
        return None

    def _const_default_node(self, value: Any, span: Any) -> ast.Expr | None:
        """Turn a serialized default back into a literal AST node."""
        if value is None:
            return None
        if isinstance(value, bool):
            return ast.BoolLit(value, span)
        if isinstance(value, int):
            return ast.IntLit(value, span)
        if isinstance(value, float):
            return ast.FloatLit(value, span)
        if isinstance(value, str):
            return ast.StrLit(value, span)
        return None

    def _is_const_expr(self, node: ast.Expr) -> bool:
        """A ``const`` initializer must be a literal or a unary literal."""
        if isinstance(node, (ast.IntLit, ast.FloatLit, ast.BoolLit,
                             ast.CharLit, ast.StrLit, ast.NilLit)):
            return True
        if isinstance(node, ast.Unary) and node.op in ("-", "+", "~", "not"):
            return self._is_const_expr(node.operand)
        return False

    def _check_global(self, decl: ast.GlobalDecl) -> None:
        if decl.type is not None:
            annotation = self._resolve_type(decl.type, {})
            self.global_types[decl.name] = annotation
        else:
            annotation = None
        if decl.init is None:
            if annotation is None:
                self.bag.add("E3013", decl.span)
                self.global_types[decl.name] = ErrorType()
                return
            self.global_types.setdefault(decl.name, annotation)
            return
        if decl.storage == "const" and not self._is_const_expr(decl.init):
            self.bag.add("E3031", decl.init.span)
        init_type = self._check_expr(decl.init)
        if annotation is not None and not isinstance(init_type, ErrorType):
            self._assignable_or_subcategory_error(
                annotation, init_type, decl.init.span
            )
            self.global_types[decl.name] = annotation
        else:
            self.global_types[decl.name] = (
                ErrorType()
                if isinstance(init_type, (ErrorType,)) or init_type == VOID
                else init_type
            )
        decl.global_type = self.global_types[decl.name]

    def _check_function(
        self,
        decl: ast.FnDecl,
        receiver_type: Type | None,
        trait_name: str | None,
        extra_type_params: dict[str, TypeVar] | None = None,
        team_name: str | None = None,
    ) -> None:
        if decl.body is None:
            return
        self.type_params = self._type_params_of(decl.type_params)
        if extra_type_params:
            self.type_params.update(extra_type_params)
        ret = getattr(decl, "ret_type", VOID) or VOID
        self.fn_ctx = _FnContext(
            ret=ret,
            receiver=receiver_type,
            is_method=receiver_type is not None,
        )
        self.team_context = team_name
        self.loop_depth = 0
        self.defer_depth = 0
        self.local_log = []
        self.scopes = [{}]
        self.borrows = []
        self.moved = set()
        seen: set[str] = set()
        for param in decl.params:
            if param.name == "self":
                if param.name in seen:
                    continue
                seen.add("self")
                receiver = (
                    receiver_type if receiver_type is not None else ErrorType()
                )
                self._declare_local(
                    "self", receiver, param.span, "self",
                    mutable=False, warn_shadow=False,
                )
                continue
            if param.name in seen:
                continue
            seen.add(param.name)
            param_type = (
                self._resolve_type(param.type, self.type_params)
                if param.type is not None
                else ErrorType()
            )
            self._declare_local(
                param.name, param_type, param.span, "param",
                mutable=False, warn_shadow=False,
            )
        # v0.2.5-PreRelease2: declarative contracts.  ``result`` is an
        # implicit immutable binding to the returned value in post clauses.
        for condition in getattr(decl, "pre", []):
            self._require_bool(
                self._check_expr(condition, expected=BOOL), condition.span
            )
        if getattr(decl, "post", []):
            self._declare_local(
                "result", ret, decl.span, "contract",
                mutable=False, warn_shadow=False,
            )
            for condition in decl.post:
                self._require_bool(
                    self._check_expr(condition, expected=BOOL), condition.span
                )
        body_type, diverged = self._check_block(decl.body, expected=ret)
        if not diverged:
            if ret == VOID:
                if not isinstance(body_type, ErrorType) and body_type != VOID:
                    self.bag.add(
                        "E3015",
                        decl.body.span,
                        expected="Void",
                        found=type_to_str(body_type),
                    )
            else:
                if isinstance(body_type, ErrorType):
                    pass
                elif body_type == VOID:
                    self.bag.add("E3026", decl.body.span, expected=type_to_str(ret))
                elif not self._is_assignable(ret, body_type):
                    self.bag.add(
                        "E3015",
                        decl.body.span,
                        expected=type_to_str(ret),
                        found=type_to_str(body_type),
                    )
        self._pop_scope()
        self._emit_local_warnings()
        self.fn_ctx = None
        self.team_context = None
        self.type_params = {}
        self.local_log = []
        self.scopes = []
        self.borrows = []
        self.moved = set()

    def _emit_local_warnings(self) -> None:
        for local in self.local_log:
            if local.name == "self" or local.name.startswith("_"):
                continue
            if local.kind == "param":
                if not local.used:
                    self.bag.add("W0008", local.span, name=local.name)
                continue
            if not local.used:
                self.bag.add("W0001", local.span, name=local.name)
            if local.kind == "let" and local.mutable and not local.mutated:
                self.bag.add("W0004", local.span, name=local.name)

    def _emit_unused_functions(self) -> None:
        for name, decl in self.functions.items():
            if getattr(decl, "exported", False):
                continue
            if name in ("main", getattr(self, "entry_function", None)):
                continue
            if self._has_attr(decl, "test"):
                continue
            qualified = getattr(decl, "qualified_name", qualify(self.module_path, name))
            if qualified in self.used_functions:
                continue
            self.bag.add("W0007", decl.span, name=name)

    # -- scopes ---------------------------------------------------------
    def _push_scope(self) -> None:
        self.scopes.append({})

    def _pop_scope(self) -> None:
        if self.scopes:
            self.scopes.pop()
        # Borrows cannot outlive the scope in which they were created.
        self.borrows = [
            borrow for borrow in self.borrows
            if borrow.scope <= len(self.scopes)
        ]

    def _find_local(self, name: str) -> _Local | None:
        for scope in reversed(self.scopes):
            local = scope.get(name)
            if local is not None:
                return local
        return None

    def _declare_local(
        self,
        name: str,
        type_: Type,
        span: Span,
        kind: str,
        *,
        mutable: bool,
        warn_shadow: bool = True,
    ) -> _Local:
        if warn_shadow and not name.startswith("_"):
            previous = self._find_local(name)
            if previous is not None:
                self.bag.add(
                    "W0005",
                    span,
                    name=name,
                    labels=[Label(previous.span, _LABEL_DEFINED)],
                )
        local = _Local(
            name=name,
            type=type_,
            mutable=mutable,
            span=span,
            kind=kind,
        )
        if not self.scopes:
            self.scopes.append({})
        self.scopes[-1][name] = local
        self.local_log.append(local)
        return local

    # -- statements / blocks -------------------------------------------
    def _check_block(
        self, block: ast.Block, expected: Type | None = None
    ) -> tuple[Type, bool]:
        self._push_scope()
        last_type: Type = VOID
        diverged = False
        unreachable_reported = False
        last_index = len(block.items) - 1
        for index, item in enumerate(block.items):
            if diverged and not unreachable_reported:
                span = getattr(item, "span", block.span)
                self.bag.add("W0003", span)
                unreachable_reported = True
            item_expected = expected if index == last_index else None
            if isinstance(item, ast.LetStmt):
                self._check_let(item)
                last_type = VOID
            elif isinstance(item, ast.DestructureStmt):
                self._check_destructure(item)
                last_type = VOID
            elif isinstance(item, ast.GuardStmt):
                self._check_guard(item)
                last_type = VOID
            elif isinstance(item, ast.DeferStmt):
                self._check_defer(item)
                last_type = VOID
            elif isinstance(item, ast.Expr):
                last_type = self._check_expr(item, expected=item_expected)
                if self._expr_diverges(item):
                    diverged = True
            elif isinstance(item, ast.Directive):
                continue
            else:
                last_type = VOID
        self._pop_scope()
        block.diverges = diverged
        result_type = VOID if diverged else last_type
        block.type = result_type
        return result_type, diverged

    def _check_let(self, stmt: ast.LetStmt) -> None:
        annotation: Type | None = None
        if stmt.type is not None:
            annotation = self._resolve_type(stmt.type, self.type_params)
        if stmt.init is None:
            self.bag.add("E3013", stmt.span)
            init_type: Type = ErrorType()
        else:
            init_type = self._check_expr(stmt.init, expected=annotation)
        declared = annotation
        if annotation is not None:
            self._assignable_or_subcategory_error(
                annotation,
                init_type,
                (stmt.init.span if stmt.init is not None else stmt.span),
            )
        else:
            declared = init_type if init_type is not None else ErrorType()
        if declared is None:
            declared = ErrorType()
        self._declare_local(
            stmt.name,
            declared,
            stmt.span,
            "let",
            mutable=stmt.mutable,
        )

    def _check_destructure(self, stmt: ast.DestructureStmt) -> None:
        annotation: Type | None = None
        if stmt.type is not None:
            annotation = self._resolve_type(stmt.type, self.type_params)
        if stmt.init is None:
            self.bag.add("E3013", stmt.span)
            init_type: Type = ErrorType()
        else:
            init_type = self._check_expr(stmt.init, expected=annotation)
        declared = annotation if annotation is not None else init_type
        if annotation is not None:
            self._assignable_or_subcategory_error(
                annotation,
                init_type,
                (stmt.init.span if stmt.init is not None else stmt.span),
            )
        if declared is None:
            declared = ErrorType()
        self._check_pattern(stmt.pattern, declared, mutable=stmt.mutable)

    def _check_guard(self, node: ast.GuardStmt) -> None:
        condition = self._check_expr(node.cond, expected=BOOL)
        self._require_bool(condition, node.cond.span)
        self._check_block(node.else_)
        if not self._block_always_exits(node.else_):
            self.bag.add("E2019", node.else_.span or node.span)

    def _check_defer(self, node: ast.DeferStmt) -> None:
        self.defer_depth += 1
        try:
            self._check_block(node.body)
        finally:
            self.defer_depth -= 1

    def _block_always_exits(self, block: ast.Block) -> bool:
        return bool(block.items) and self._node_always_exits(block.items[-1])

    def _node_always_exits(self, node: ast.Node) -> bool:
        if isinstance(
            node,
            (ast.ReturnExpr, ast.RaiseExpr, ast.BreakExpr, ast.ContinueExpr),
        ):
            return True
        if isinstance(node, ast.Block):
            return self._block_always_exits(node)
        if isinstance(node, ast.IfExpr):
            if node.else_ is None:
                return False
            return self._node_always_exits(node.then) and self._node_always_exits(
                node.else_
            )
        if isinstance(node, ast.MatchExpr):
            if not node.arms or any(arm.guard is not None for arm in node.arms):
                return False
            return all(self._node_always_exits(arm.body) for arm in node.arms)
        return False

    def _check_assign(self, node: ast.Assign) -> Type:
        target_type = self._check_lvalue(node.target)
        value_type = self._check_expr(node.value, expected=target_type)
        if node.op == "=":
            self._assignable_or_subcategory_error(
                target_type, value_type, node.value.span, code="E3014"
            )
        else:
            binary_op = node.op[:-1] if node.op.endswith("=") else node.op
            result = self._binary_result(
                binary_op, target_type, value_type, node.span
            )
            if not isinstance(result, ErrorType) and not is_assignable(
                target_type, result
            ):
                self.bag.add(
                    "E3014",
                    node.span,
                    expected=type_to_str(target_type),
                    found=type_to_str(result),
                )
        return VOID

    def _check_lvalue(self, target: ast.Expr) -> Type:
        if isinstance(target, ast.Var):
            global_decl = self.globals.get(target.name)
            if global_decl is not None:
                target.binding_kind = "global"
                target.global_name = qualify(self.module_path, target.name)
                if global_decl.storage == "static" and global_decl.mutable:
                    self.bag.add("E3032", target.span, name=target.name)
                if not global_decl.mutable:
                    self.bag.add("E2005", target.span, name=target.name)
                return self._annotate(
                    target, self.global_types.get(target.name, ErrorType())
                )
            local = self._find_local(target.name)
            if local is None:
                self.bag.add("E2001", target.span, name=target.name)
                return self._annotate(target, ErrorType())
            target.binding_kind = "local"
            local.mutated = True
            self._borrow_use(local, target.name, target.span, write=True)
            if not local.mutable:
                self.bag.add("E2005", target.span, name=target.name)
            return self._annotate(target, local.type)
        if isinstance(target, ast.Unary) and target.op == "*":
            pointer_type = self._check_expr(target.operand)
            if isinstance(pointer_type, PtrType):
                target.ptr_deref = True
                return self._annotate(target, pointer_type.inner)
            self.bag.add(
                "E2008", target.span, found=type_to_str(pointer_type)
            )
            return self._annotate(target, ErrorType())
        if isinstance(target, ast.Index):
            target_type = self._check_index(target)
            self._require_mutable_root(target)
            return target_type
        if isinstance(target, ast.FieldAccess):
            target_type = self._check_field_access(target)
            if not getattr(target, "class_field", False):
                self._require_mutable_root(target)
            return target_type
        self.bag.add("E1010", target.span)
        return ErrorType()

    def _require_mutable_root(self, expr: ast.Expr) -> None:
        root: ast.Expr = expr
        while isinstance(root, (ast.Index, ast.FieldAccess)):
            root = root.obj
        if isinstance(root, ast.Var):
            global_decl = self.globals.get(root.name)
            if global_decl is not None:
                root.binding_kind = "global"
                root.global_name = qualify(self.module_path, root.name)
                if not global_decl.mutable:
                    self.bag.add("E2005", expr.span, name=root.name)
                return
            local = self._find_local(root.name)
            if local is not None:
                local.mutated = True
                self._borrow_use(local, root.name, expr.span, write=True)
                if not local.mutable:
                    self.bag.add("E2005", expr.span, name=root.name)
                return
        self.bag.add("E2005", expr.span, name="value")

    # -- expression dispatch -------------------------------------------
    def _annotate(self, node: ast.Node, type_: Type) -> Type:
        if isinstance(node, ast.Expr):
            node.type = type_
        return type_

    def _check_expr(
        self, node: ast.Expr, expected: Type | None = None, *, allow_range: bool = False
    ) -> Type:
        if isinstance(node, ast.IntLit):
            return self._annotate(node, INT)
        if isinstance(node, ast.LongLit):
            return self._annotate(node, LONG)
        if isinstance(node, ast.FloatLit):
            return self._annotate(node, FLOAT)
        if isinstance(node, ast.BoolLit):
            return self._annotate(node, BOOL)
        if isinstance(node, ast.CharLit):
            return self._annotate(node, CHAR)
        if isinstance(node, ast.StrLit):
            return self._annotate(node, STR)
        if isinstance(node, ast.NilLit):
            return self._annotate(node, self._nil_type(node, expected))
        if isinstance(node, ast.Var):
            return self._check_var(node)
        if isinstance(node, ast.LambdaExpr):
            return self._check_lambda(node, expected)
        if isinstance(node, ast.MoveExpr):
            return self._check_move(node)
        if isinstance(node, ast.AsyncExpr):
            return self._check_async(node)
        if isinstance(node, ast.AwaitExpr):
            return self._check_await(node)
        if isinstance(node, ast.Path):
            return self._check_path_value(node, expected)
        if isinstance(node, ast.ArrayLit):
            return self._check_array(node, expected)
        if isinstance(node, ast.TupleLit):
            return self._annotate(
                node,
                TupleType(
                    tuple(self._check_expr(item) for item in node.items)
                ),
            )
        if isinstance(node, ast.StructLit):
            return self._check_struct_lit(node)
        if isinstance(node, ast.Call):
            return self._check_call(node, expected)
        if isinstance(node, ast.FieldAccess):
            return self._check_field_access(node)
        if isinstance(node, ast.Index):
            return self._check_index(node)
        if isinstance(node, ast.Slice):
            return self._check_slice(node)
        if isinstance(node, ast.Unary):
            return self._check_unary(node)
        if isinstance(node, ast.Binary):
            return self._check_binary(node)
        if isinstance(node, ast.TypeTest):
            return self._check_type_test(node)
        if isinstance(node, ast.Cast):
            return self._check_cast(node)
        if isinstance(node, ast.Unwrap):
            return self._check_unwrap(node)
        if isinstance(node, ast.RangeExpr):
            return self._check_range(node, allow_range)
        if isinstance(node, ast.TogetherExpr):
            return self._check_together(node, expected)
        if isinstance(node, ast.ShareExpr):
            return self._check_share(node)
        if isinstance(node, ast.Block):
            block_type, _ = self._check_block(node, expected=expected)
            return block_type
        if isinstance(node, ast.IfExpr):
            return self._check_if(node, expected)
        if isinstance(node, ast.MatchExpr):
            return self._check_match(node, expected)
        if isinstance(node, ast.WhileExpr):
            return self._check_while(node)
        if isinstance(node, ast.DoWhileExpr):
            return self._check_do_while(node)
        if isinstance(node, ast.ForExpr):
            return self._check_for(node)
        if isinstance(node, ast.LoopExpr):
            return self._check_loop(node)
        if isinstance(node, ast.ContractAssert):
            condition = self._check_expr(node.cond, expected=BOOL)
            self._require_bool(condition, node.cond.span)
            return self._annotate(node, VOID)
        if isinstance(node, ast.Assign):
            return self._annotate(node, self._check_assign(node))
        if isinstance(node, ast.BreakExpr):
            return self._check_break(node)
        if isinstance(node, ast.ContinueExpr):
            return self._check_continue(node)
        if isinstance(node, ast.ReturnExpr):
            return self._check_return(node)
        if isinstance(node, ast.RaiseExpr):
            return self._check_raise(node)
        if isinstance(node, ast.BelieveExpr):
            return self._check_believe(node)
        if isinstance(node, ast.TryExpr):
            return self._check_try(node, expected)
        if isinstance(node, ast.WithExpr):
            return self._check_with(node, expected)
        if isinstance(node, ast.SuperExpr):
            if self.fn_ctx is None or not self.fn_ctx.is_method:
                self.bag.add("E2006", node.span)
                return self._annotate(node, ErrorType())
            receiver = self.fn_ctx.receiver
            base: str | None = None
            if isinstance(receiver, NamedType):
                class_sig = self.class_sigs.get(receiver.name) or self._dep_class_sig(
                    receiver.name
                )
                if class_sig is not None:
                    base = class_sig.base
            if base is None:
                self.bag.add("E2006", node.span)
                return self._annotate(node, ErrorType())
            node.super_type = base
            return self._annotate(node, NamedType(base))
        self.bag.add(
            "E3027", node.span, feature=f"expression {type(node).__name__}"
        )
        return self._annotate(node, ErrorType())

    def _nil_type(self, node: ast.NilLit, expected: Type | None) -> Type:
        if isinstance(expected, (OptionalType, NilType, ErrorType)):
            return NIL
        if expected == ANY:
            return NIL
        if expected is None:
            found = "nil"
        else:
            found = type_to_str(expected)
        self.bag.add("E3017", node.span, found=found)
        return NIL

    def _check_together(
        self, node: ast.TogetherExpr, expected: Type | None = None
    ) -> Type:
        """Check ``together { share a; share b; ... }`` (a tuple value).

        With fewer than two shares the construct is rejected with E2022; every
        share is still checked so its errors are not hidden.
        """
        expected_items: tuple[Type, ...] | None = None
        candidate = expected
        if isinstance(candidate, OptionalType):
            candidate = candidate.inner
        if isinstance(candidate, TupleType) and len(candidate.items) == len(
            node.shares
        ):
            expected_items = candidate.items
        types: list[Type] = []
        for index, share in enumerate(node.shares):
            item_expected = (
                expected_items[index] if expected_items is not None else None
            )
            if isinstance(share, ast.ShareExpr):
                value_type = self._check_expr(
                    share.value, expected=item_expected
                )
                self._annotate(share, value_type)
                types.append(value_type)
            else:
                types.append(self._check_expr(share, expected=item_expected))
        if len(node.shares) < 2:
            self.bag.add("E2022", node.span)
            return self._annotate(node, ErrorType())
        return self._annotate(node, TupleType(tuple(types)))

    def _check_share(self, node: ast.ShareExpr) -> Type:
        """A ``share`` outside a ``together`` block is E2023."""
        self._check_expr(node.value)
        self.bag.add("E2023", node.span)
        return self._annotate(node, ErrorType())

    def _check_array(self, node: ast.ArrayLit, expected: Type | None) -> Type:
        if not node.items:
            element_type = getattr(node, "element_type", None)
            if element_type is not None:
                resolved = self._resolve_type(element_type, self.type_params)
                return self._annotate(node, ArrayType(resolved))
            if isinstance(expected, ArrayType):
                return self._annotate(node, expected)
            if isinstance(expected, ErrorType):
                return self._annotate(node, ArrayType(ErrorType()))
            if expected is not None and expected != ANY:
                self.bag.add("E3023", node.span)
                return self._annotate(node, expected)
            self.bag.add("E3023", node.span)
            return self._annotate(node, ArrayType(ErrorType()))
        element_expected = (
            expected.elem if isinstance(expected, ArrayType) else None
        )
        element_type = self._check_expr(node.items[0], expected=element_expected)
        for item in node.items[1:]:
            actual = self._check_expr(
                item,
                expected=(
                    element_type
                    if not isinstance(element_type, ErrorType)
                    else element_expected
                ),
            )
            if not self._is_assignable(element_type, actual):
                self.bag.add(
                    "E3001",
                    item.span,
                    expected=type_to_str(element_type),
                    found=type_to_str(actual),
                )
        return self._annotate(node, ArrayType(element_type))

    # -- ownership, borrowing and lifetimes ----------------------------
    @staticmethod
    def _borrow_root(expr: ast.Expr) -> ast.Var | None:
        """Root variable of an addressable expression, if it is a local."""
        root: ast.Expr = expr
        while isinstance(root, (ast.FieldAccess, ast.Index)):
            root = root.obj
        return root if isinstance(root, ast.Var) else None

    def _borrow_use(self, local: _Local, name: str, span: Span,
                    *, write: bool = False) -> None:
        """Check a read/write of a local against active borrows and moves."""
        active = [
            borrow for borrow in self.borrows
            if borrow.owner_id == id(local)
        ]
        if any(b.kind == "mut" for b in active) or (write and active):
            self.bag.add("E4003", span, name=name)
            return
        if id(local) in self.moved:
            self.bag.add("E4006", span, name=name)

    def _record_borrow(self, node: ast.Unary, kind: str) -> None:
        """Register `&x` / `&mut x` and check borrow-conflict rules."""
        root = self._borrow_root(node.operand)
        if root is None:
            return  # globals and non-local roots keep their existing behaviour
        local = self._find_local(root.name)
        if local is None:
            return
        active = [
            borrow for borrow in self.borrows
            if borrow.owner_id == id(local)
        ]
        if id(local) in self.moved:
            self.bag.add("E4006", node.span, name=root.name)
        if kind == "mut":
            local.mutated = True  # a mutable borrow may write through the pointer
            if not local.mutable:
                self.bag.add("E4005", node.span, name=root.name)
            if active:
                self.bag.add("E4001", node.span, name=root.name)
        elif any(borrow.kind == "mut" for borrow in active):
            self.bag.add("E4002", node.span, name=root.name)
        self.borrows.append(
            _Borrow(
                owner=root.name,
                owner_id=id(local),
                kind=kind,
                scope=len(self.scopes),
                span=node.span,
            )
        )
        node.borrow_owner_id = id(local)
        node.borrow_kind = kind

    def _check_async(self, node: ast.AsyncExpr) -> Type:
        """``async f(args)`` admits a named function as a task (0.2.5-S2)."""
        call = node.operand
        if not isinstance(call, ast.Call) or not isinstance(
            call.callee, (ast.Var, ast.Path)
        ):
            self.bag.add("E3007", node.span, found="`async` expression")
            self._check_expr(call)
            return self._annotate(node, ErrorType())
        self._check_call(call)
        node.target_name = (
            getattr(call, "mono_key", None)
            or getattr(call, "target_name", None)
            or getattr(call.callee, "fn_name", None)
        )
        return self._annotate(node, INT)

    def _check_await(self, node: ast.AwaitExpr) -> Type:
        """``await task`` waits for a handle and yields an opaque ``Any``."""
        actual = self._check_expr(node.operand)
        if not isinstance(actual, ErrorType) and actual != INT:
            self.bag.add("E3007", node.span, found=type_to_str(actual))
        return self._annotate(node, ANY)

    def _check_move(self, node: ast.MoveExpr) -> Type:
        """`move x` transfers ownership of a local binding (static rule)."""
        value_type = self._check_expr(node.operand)
        root = self._borrow_root(node.operand)
        if root is not None:
            local = self._find_local(root.name)
            if local is not None:
                self._borrow_use(local, root.name, node.span, write=True)
                self.moved.add(id(local))
                node.moved_id = id(local)
        return self._annotate(node, value_type)

    def _check_var(self, node: ast.Var) -> Type:
        local = self._find_local(node.name)
        if local is not None:
            local.used = True
            self._borrow_use(local, node.name, node.span)
            node.binding_kind = "local"
            return self._annotate(node, local.type)
        if node.name in self.globals:
            node.binding_kind = "global"
            node.global_name = qualify(self.module_path, node.name)
            return self._annotate(
                node, self.global_types.get(node.name, ErrorType())
            )
        if node.name == "self":
            self.bag.add("E2017", node.span)
            return self._annotate(node, ErrorType())
        function = self._lookup_function(node.name)
        if function is not None:
            signature, qualified, _module = function
            self.used_functions.add(qualified)
            node.binding_kind = "fn"
            node.fn_name = qualified
            if signature.type_params:
                return self._generic_fn_value(node, signature, qualified)
            self._warn_deprecated(qualified, node.span)
            return self._annotate(
                node, FnType(tuple(signature.params), signature.ret)
            )
        if node.name in _BUILTIN_NAMES:
            node.binding_kind = "builtin"
            node.fn_name = node.name
            return self._annotate(node, self._builtin_type(node.name))
        reference = self._lookup_type_ref(node.name, [])
        if reference is not None:
            if reference.kind == "class" and self._is_team_qualified(
                reference.qualified
            ):
                self.bag.add(
                    "E2024", node.span, name=short_name(reference.qualified)
                )
            else:
                self.bag.add("E3007", node.span, found=reference.qualified)
            return self._annotate(node, ErrorType())
        if node.name in ("E", "W", "R"):
            node.binding_kind = "error_kind"
            node.error_kind = node.name
            return self._annotate(node, ANY)
        self.bag.add("E2001", node.span, name=node.name)
        return self._annotate(node, ErrorType())

    def _generic_fn_value(self, node: ast.Expr, signature: FnSig,
                          qualified: str) -> Type:
        """An explicitly instantiated generic function used as a value.

        ``id[Int]`` resolves to the monomorphised ``mod::id$Int`` function;
        the linker clones the template on demand (``fn`` constants count as
        call sites).  Without type arguments a generic function is still not a
        first-class value (E3027).
        """
        explicit = getattr(node, "type_args", None)
        if not explicit:
            self.bag.add("E3027", node.span, feature="generic function value")
            return self._annotate(node, ErrorType())
        resolved = [
            self._resolve_type(argument, self.type_params)
            for argument in explicit
        ]
        type_params = tuple(signature.type_params)
        if len(resolved) != len(type_params):
            self.bag.add(
                "E3016", node.span, n=len(type_params), found=len(resolved)
            )
            return self._annotate(node, ErrorType())
        mapping = dict(zip(type_params, resolved))
        _mono_args, mono_key = self._finalize_mono(
            type_params, mapping, qualified, node
        )
        if mono_key is None:
            return self._annotate(node, ErrorType())
        node.binding_kind = "fn"
        node.fn_name = mono_key
        self._warn_deprecated(qualified, node.span)
        return self._annotate(
            node,
            FnType(
                tuple(substitute(parameter, mapping)
                      for parameter in signature.params),
                substitute(signature.ret, mapping),
            ),
        )

    # -- anonymous functions -------------------------------------------
    @staticmethod
    def _pattern_bindings(pattern: ast.Node | None) -> list[str]:
        """Names bound by a destructuring/match pattern."""
        names: list[str] = []
        def walk(node: ast.Node | None) -> None:
            if node is None:
                return
            if isinstance(node, ast.BindingPat):
                names.append(node.name)
                return
            if isinstance(node, ast.EnumPat):
                for item in node.payload:
                    walk(item)
                return
            if isinstance(node, ast.TuplePat):
                for item in node.items:
                    walk(item)
                return
            if isinstance(node, ast.StructPat):
                for field in node.fields:
                    walk(field.pattern)
                return
            if isinstance(node, ast.StructPatField):
                walk(node.pattern)
        walk(pattern)
        return names

    def _lambda_free_names(self, body: ast.Block,
                           params: list[ast.Param]) -> list[str]:
        """Ordered outer locals referenced by a lambda body (capture list)."""
        out: list[str] = []
        seen: set[str] = set()

        def record(name: str, scopes: list[set[str]]) -> None:
            if any(name in scope for scope in scopes) or name in seen:
                return
            if self._find_local(name) is None:
                return
            seen.add(name)
            out.append(name)

        def scan(node: Any, scopes: list[set[str]]) -> None:
            if isinstance(node, ast.Var):
                record(node.name, scopes)
                return
            if isinstance(node, ast.LambdaExpr):
                # A nested lambda's free names become captures of this one.
                scan(node.body, scopes + [{p.name for p in node.params}])
                return
            if isinstance(node, ast.Block):
                inner = scopes + [set()]
                for item in node.items:
                    if isinstance(item, ast.LetStmt):
                        if item.init is not None:
                            scan(item.init, inner)
                        inner[-1].add(item.name)
                    elif isinstance(item, ast.DestructureStmt):
                        if item.init is not None:
                            scan(item.init, inner)
                        for name in self._pattern_bindings(item.pattern):
                            inner[-1].add(name)
                    else:
                        scan(item, inner)
                return
            if isinstance(node, ast.ForExpr):
                scan(node.iterable, scopes)
                bound = {node.name} | set(self._pattern_bindings(node.pattern))
                scan(node.body, scopes + [bound])
                return
            if isinstance(node, ast.MatchArm):
                inner = scopes + [set(self._pattern_bindings(node.pattern))]
                if node.guard is not None:
                    scan(node.guard, inner)
                scan(node.body, inner)
                return
            if isinstance(node, ast.Node):
                for field in dataclasses.fields(node):
                    if field.name == "span":
                        continue
                    scan(getattr(node, field.name), scopes)
                return
            if isinstance(node, (list, tuple)):
                for item in node:
                    scan(item, scopes)

        scan(body, [{param.name for param in params}])
        return out

    def _check_lambda(self, node: ast.LambdaExpr,
                      expected: Type | None = None) -> Type:
        """Check an anonymous ``fn(...) { ... }`` and lift it to a function.

        The checker records the synthetic function name and the ordered capture
        list on the node; codegen emits a matching ``MAKE_CLOSURE`` and a
        lifted function whose parameters are captures followed by the declared
        ones.
        """
        param_types: list[Type] = [
            self._resolve_type(param.type, self.type_params)
            if param.type is not None else ErrorType()
            for param in node.params
        ]
        ret: Type | None = (
            self._resolve_type(node.ret, self.type_params)
            if node.ret is not None else None
        )
        if isinstance(expected, FnType):
            if ret is None:
                ret = expected.ret
            for index, param in enumerate(node.params):
                if param.type is None and index < len(expected.params):
                    param_types[index] = expected.params[index]
        ret = ret or VOID
        fn_type = FnType(tuple(param_types), ret)
        captured = self._lambda_free_names(node.body, node.params)
        capture_types = [
            (name, self._find_local(name)) for name in captured
        ]
        # Capturing reads each outer binding by value when the closure is built,
        # so it must obey the same borrow/move rules as any other use.
        for name, outer in capture_types:
            if outer is not None:
                outer.used = True
                self._borrow_use(outer, name, node.span)
        self._lambda_counter += 1
        name = f"{self.module_path}::__lambda{self._lambda_counter}"
        node.name = name
        node.captured = captured
        node.param_types = tuple(param_types)
        node.ret_type = ret
        node.fn_type = fn_type

        saved = (
            self.fn_ctx, self.scopes, self.type_params, self.loop_depth,
            self.defer_depth, self.local_log, self.team_context,
            self.borrows, self.moved,
        )
        self.borrows = []
        self.moved = set()
        self.fn_ctx = _FnContext(ret=ret, receiver=None, is_method=False)
        self.team_context = None
        self.type_params = dict(self.type_params)
        self.loop_depth = 0
        self.defer_depth = 0
        self.local_log = []
        self.scopes = [{}]
        for cap_name, outer in capture_types:
            cap_type = outer.type if outer is not None else ErrorType()
            self._declare_local(cap_name, cap_type, node.span, "param",
                                mutable=False, warn_shadow=False)
        seen: set[str] = set()
        for index, param in enumerate(node.params):
            if param.name in seen:
                continue
            seen.add(param.name)
            self._declare_local(param.name, param_types[index], param.span,
                                "param", mutable=False, warn_shadow=False)
        try:
            body_type, diverged = self._check_block(node.body, expected=ret)
            if not diverged:
                if ret == VOID:
                    if not isinstance(body_type, ErrorType) and body_type != VOID:
                        self.bag.add("E3015", node.body.span,
                                     expected="Void", found=type_to_str(body_type))
                elif not isinstance(body_type, ErrorType):
                    if body_type == VOID:
                        self.bag.add("E3026", node.body.span,
                                     expected=type_to_str(ret))
                    elif not self._is_assignable(ret, body_type):
                        self.bag.add("E3015", node.body.span,
                                     expected=type_to_str(ret),
                                     found=type_to_str(body_type))
            self._emit_local_warnings()
        finally:
            (self.fn_ctx, self.scopes, self.type_params, self.loop_depth,
             self.defer_depth, self.local_log, self.team_context,
             self.borrows, self.moved) = saved
        return self._annotate(node, fn_type)

    def _check_path_value(
        self, node: ast.Path, expected: Type | None = None
    ) -> Type:
        segments = [str(segment) for segment in node.segments]
        function = self._lookup_path_function(segments)
        if function is not None:
            signature, qualified, _module = function
            self.used_functions.add(qualified)
            node.binding_kind = "fn"
            node.fn_name = qualified
            if signature.type_params:
                return self._generic_fn_value(node, signature, qualified)
            self._warn_deprecated(qualified, node.span)
            return self._annotate(
                node, FnType(tuple(signature.params), signature.ret)
            )
        resolved = self._resolve_enum_variant_ref(segments)
        if resolved is not None:
            enum_sig, enum_qualified, variant = resolved
            if variant is None:
                self.bag.add("E2012", node.span, name=segments[-1])
                return self._annotate(node, ErrorType())
            if variant.payload:
                self.bag.add(
                    "E3005",
                    node.span,
                    n=len(variant.payload),
                    found=0,
                )
            type_params = tuple(enum_sig.type_params)
            mapping: dict[str, Type] = {}
            generic_error = False
            explicit = getattr(node, "type_args", None)
            if explicit:
                explicit_types = [
                    self._resolve_type(argument, self.type_params)
                    for argument in explicit
                ]
                if len(explicit_types) != len(type_params):
                    self.bag.add(
                        "E3016",
                        node.span,
                        n=len(type_params),
                        found=len(explicit_types),
                    )
                    generic_error = True
                else:
                    mapping = dict(zip(type_params, explicit_types))
            if type_params and not mapping:
                expected_args = self._expected_enum_args(
                    expected, enum_qualified, len(type_params)
                )
                if expected_args is not None:
                    mapping = dict(zip(type_params, expected_args))
            if type_params and not generic_error:
                if any(name not in mapping for name in type_params):
                    self.bag.add(
                        "E3016",
                        node.span,
                        n=len(type_params),
                        found=0,
                    )
            enum_args = [
                substitute(mapping[name], mapping)
                if name in mapping
                else ErrorType()
                for name in type_params
            ]
            node.binding_kind = "enum_variant"
            node.enum_type_name = enum_qualified
            node.variant_tag = variant.tag
            node.mono_args = (
                list(enum_args)
                if enum_args and all(is_concrete(arg) for arg in enum_args)
                else []
            )
            return self._annotate(
                node, NamedType(enum_qualified, tuple(enum_args))
            )
        if len(segments) >= 2:
            reference = self._lookup_type_ref(segments[-1], segments[:-1])
            if reference is not None and reference.kind == "class":
                if self._is_team_qualified(reference.qualified):
                    self.bag.add(
                        "E2024",
                        node.span,
                        name=short_name(reference.qualified),
                    )
                else:
                    self.bag.add("E3007", node.span, found=reference.qualified)
                return self._annotate(node, ErrorType())
        self.bag.add("E2002", node.span, name="::".join(segments))
        return self._annotate(node, ErrorType())

    @staticmethod
    def _expected_enum_args(
        expected: Type | None, enum_qualified: str, count: int
    ) -> list[Type] | None:
        """Extract the enum type arguments demanded by the surrounding context."""
        candidate = expected
        if isinstance(candidate, OptionalType):
            candidate = candidate.inner
        if (
            isinstance(candidate, NamedType)
            and candidate.name == enum_qualified
            and len(candidate.args) == count
        ):
            return list(candidate.args)
        return None

    def _warn_deprecated(self, qualified: str, span: Span) -> None:
        if qualified not in self.deprecated:
            return
        message = self.deprecated[qualified]
        self.bag.add(
            "W0006",
            span,
            name=short_name(qualified),
            message=message if message is not None else "",
        )

    def _builtin_type(self, name: str) -> Type:
        ret = _BUILTIN_RETS[name]
        if name in ("print", "println", "eprintln", "str"):
            return FnType((ANY,), ret)
        if name == "len":
            return FnType((ANY,), INT)
        if name == "push":
            return FnType((ANY, ANY), VOID)
        if name == "panic":
            return FnType((STR,), VOID)
        if name == "assert":
            return FnType((BOOL, STR), VOID)
        if name == "cfg":
            return FnType((STR,), BOOL)
        if name == "int":
            return FnType((ANY,), INT)
        if name == "float":
            return FnType((ANY,), FLOAT)
        if name == "CustomError":
            return FnType((ANY, ANY, STR), ERROR)
        if name == "mem_alloc":
            return FnType((INT,), PtrType(INT))
        if name == "mem_free":
            return FnType((PtrType(INT),), VOID)
        if name == "mem_read":
            return FnType((PtrType(INT), INT), INT)
        if name == "mem_write":
            return FnType((PtrType(INT), INT, INT), VOID)
        if name == "mem_len":
            return FnType((PtrType(INT),), INT)
        arity = _BUILTIN_ARITY.get(name)
        if arity is not None:
            count = arity[1] if arity[0] == arity[1] else arity[1]
            return FnType(tuple(ANY for _ in range(count)), ret)
        return FnType((ANY,), ret)

    # -- calls ----------------------------------------------------------
    def _check_call(
        self, node: ast.Call, expected: Type | None = None
    ) -> Type:
        callee = node.callee
        if isinstance(callee, ast.Var):
            return self._check_call_var(node, callee, expected)
        if isinstance(callee, ast.Path):
            return self._check_call_path(node, callee, expected)
        if isinstance(callee, ast.FieldAccess):
            return self._check_call_method(node, callee, expected)
        callee_type = self._check_expr(callee)
        if isinstance(callee_type, ErrorType):
            for argument in node.args:
                self._check_expr(argument)
            return self._annotate(node, ErrorType())
        if not isinstance(callee_type, FnType):
            self.bag.add("E3007", node.span, found=type_to_str(callee_type))
            for argument in node.args:
                self._check_expr(argument)
            return self._annotate(node, ErrorType())
        if len(node.args) != len(callee_type.params):
            self.bag.add(
                "E3005",
                node.span,
                n=len(callee_type.params),
                found=len(node.args),
            )
        else:
            for argument, parameter in zip(node.args, callee_type.params):
                actual = self._check_expr(argument, expected=parameter)
                self._assignable_or_subcategory_error(
                    parameter, actual, argument.span, code="E3006"
                )
        node.call_kind = "fn"
        node.target_name = ""
        node.mono_args = []
        node.mono_key = None
        node.is_method_call = False
        node.receiver_type = None
        node.value_call = True
        return self._annotate(node, callee_type.ret)

    def _check_call_var(
        self, node: ast.Call, callee: ast.Var, expected: Type | None = None
    ) -> Type:
        local = self._find_local(callee.name)
        if local is not None:
            local.used = True
            callee.binding_kind = "local"
            callee.type = local.type
            if not isinstance(local.type, FnType):
                self.bag.add(
                    "E3007", callee.span, found=type_to_str(local.type)
                )
                for argument in node.args:
                    self._check_expr(argument)
                return self._annotate(node, ErrorType())
            return self._dynamic_call(node, local.type)
        if callee.name == "self":
            self.bag.add("E2017", callee.span)
            callee.type = ErrorType()
            for argument in node.args:
                self._check_expr(argument)
            return self._annotate(node, ErrorType())
        # Inside a team body, sibling members resolve before module functions
        # and globals: `fn b() { a() }` calls `Team::a` when `a` is a member.
        if self.team_context is not None:
            sibling = self._team_member_call(self.team_context, callee.name)
            if sibling is not None:
                signature, target, team_short, is_static = sibling
                callee.binding_kind = "fn"
                callee.fn_name = target
                callee.type = FnType(tuple(signature.params), signature.ret)
                self.used_functions.add(target)
                if not is_static:
                    self.bag.add(
                        "E2021",
                        callee.span,
                        **{"class": team_short, "name": callee.name},
                    )
                result = self._static_call(node, signature, target, expected)
                if is_static:
                    node.static_receiver = True
                return result
        function = self._lookup_function(callee.name)
        if function is not None:
            signature, qualified, _module = function
            callee.binding_kind = "fn"
            callee.fn_name = qualified
            callee.type = FnType(tuple(signature.params), signature.ret)
            self.used_functions.add(qualified)
            self._warn_deprecated(qualified, callee.span)
            return self._static_call(node, signature, qualified, expected)
        if callee.name in _BUILTIN_NAMES:
            callee.binding_kind = "builtin"
            callee.fn_name = callee.name
            callee.type = self._builtin_type(callee.name)
            return self._builtin_call(node, callee.name)
        alias = self.type_aliases.get(callee.name)
        if alias is not None and alias.newtype:
            base_type = self._resolve_type(alias.target, {})
            if len(node.args) != 1:
                self.bag.add("E3005", node.span, n=1, found=len(node.args))
                for argument in node.args:
                    self._check_expr(argument)
            else:
                actual = self._check_expr(node.args[0], expected=base_type)
                self._assignable_or_subcategory_error(
                    base_type, actual, node.args[0].span
                )
            callee.binding_kind = "newtype"
            callee.type = NamedType(qualify(self.module_path, alias.name))
            node.call_kind = "newtype"
            node.newtype_name = qualify(self.module_path, alias.name)
            return self._annotate(
                node, NamedType(qualify(self.module_path, alias.name))
            )
        reference = self._lookup_type_ref(callee.name, [])
        if reference is not None and reference.kind == "class":
            if self._is_team_qualified(reference.qualified):
                # A team is a function namespace, not a constructible value.
                self.bag.add(
                    "E2024",
                    callee.span,
                    name=short_name(reference.qualified),
                )
                callee.type = ErrorType()
                for argument in node.args:
                    self._check_expr(argument)
                node.call_kind = "fn"
                node.target_name = ""
                node.mono_args = []
                node.mono_key = None
                node.is_method_call = False
                node.receiver_type = None
                return self._annotate(node, ErrorType())
            return self._construct_class(node, callee, reference)
        if reference is not None:
            self.bag.add("E3007", callee.span, found=reference.qualified)
            callee.type = ErrorType()
            for argument in node.args:
                self._check_expr(argument)
            return self._annotate(node, ErrorType())
        self.bag.add("E2002", callee.span, name=callee.name)
        callee.type = ErrorType()
        for argument in node.args:
            self._check_expr(argument)
        return self._annotate(node, ErrorType())

    def _construct_class(
        self,
        node: ast.Call,
        callee: ast.Node,
        reference: _TypeRef,
    ) -> Type:
        class_sig = self.class_sigs.get(reference.qualified) or self._dep_class_sig(
            reference.qualified
        )
        if class_sig is None:
            callee.type = ErrorType()
            for argument in node.args:
                self._check_expr(argument)
            node.call_kind = "construct"
            node.class_name = reference.qualified
            node.target_name = ""
            node.mono_args = []
            node.mono_key = None
            node.is_method_call = False
            node.receiver_type = None
            return self._annotate(node, ErrorType())
        init = class_sig.method_map().get("init")
        if init is not None:
            mapping: dict[str, Type] = {}
            if not self._check_arguments(node, tuple(init.params), mapping):
                node.call_kind = "construct"
                node.class_name = class_sig.name
                node.init_target = ""
                node.class_fields = list(class_sig.field_names)
                node.target_name = ""
                node.mono_args = []
                node.mono_key = None
                node.is_method_call = False
                node.receiver_type = None
                callee.binding_kind = "class"
                callee.type = NamedType(class_sig.name)
                return self._annotate(node, NamedType(class_sig.name))
        elif node.args:
            self.bag.add("E3005", node.span, n=0, found=len(node.args))
            for argument in node.args:
                self._check_expr(argument)
        callee.binding_kind = "class"
        callee.type = NamedType(class_sig.name)
        node.call_kind = "construct"
        node.class_name = class_sig.name
        node.class_fields = list(class_sig.field_names)
        node.target_name = ""
        node.mono_args = []
        node.mono_key = None
        node.is_method_call = False
        node.receiver_type = None
        node.init_target = str(init.receiver_type.name) + "::init" if init is not None and isinstance(init.receiver_type, NamedType) else ""
        if init is not None and not node.init_target:
            node.init_target = f"{class_sig.name}::init"
        return self._annotate(node, NamedType(class_sig.name))

    def _check_call_path(
        self, node: ast.Call, callee: ast.Path, expected: Type | None = None
    ) -> Type:
        segments = [str(segment) for segment in callee.segments]
        function = self._lookup_path_function(segments)
        if function is not None:
            signature, qualified, _module = function
            callee.binding_kind = "fn"
            callee.fn_name = qualified
            callee.type = FnType(tuple(signature.params), signature.ret)
            self.used_functions.add(qualified)
            self._warn_deprecated(qualified, callee.span)
            return self._static_call(node, signature, qualified, expected)
        resolved = self._resolve_enum_variant_ref(segments)
        if resolved is not None:
            enum_sig, enum_qualified, variant = resolved
            if variant is None:
                self.bag.add("E2012", callee.span, name=segments[-1])
                callee.binding_kind = "enum_variant"
                callee.type = ErrorType()
                for argument in node.args:
                    self._check_expr(argument)
                return self._annotate(node, ErrorType())
            return self._enum_construction(
                node, callee, enum_sig, enum_qualified, variant, expected
            )
        member = self._class_member_call(segments)
        if member is not None:
            class_sig, signature, target = member
            member_name = segments[-1]
            callee.binding_kind = "fn"
            callee.fn_name = target
            callee.type = FnType(tuple(signature.params), signature.ret)
            self.used_functions.add(target)
            is_static = (
                bool(getattr(signature, "static", False))
                and member_name != "init"
            )
            if not is_static:
                self.bag.add(
                    "E2021",
                    callee.span,
                    **{"class": short_name(class_sig.name), "name": member_name},
                )
            result = self._static_call(node, signature, target, expected)
            if is_static:
                node.static_receiver = True
            return result
        if len(segments) >= 2:
            reference = self._lookup_type_ref(segments[-1], segments[:-1])
            if reference is not None and reference.kind == "class":
                if self._is_team_qualified(reference.qualified):
                    self.bag.add(
                        "E2024",
                        callee.span,
                        name=short_name(reference.qualified),
                    )
                    callee.type = ErrorType()
                    for argument in node.args:
                        self._check_expr(argument)
                    node.call_kind = "fn"
                    node.target_name = ""
                    node.mono_args = []
                    node.mono_key = None
                    node.is_method_call = False
                    node.receiver_type = None
                    return self._annotate(node, ErrorType())
                return self._construct_class(node, callee, reference)
        self.bag.add("E2002", callee.span, name="::".join(segments))
        callee.type = ErrorType()
        for argument in node.args:
            self._check_expr(argument)
        return self._annotate(node, ErrorType())

    def _dynamic_call(self, node: ast.Call, fn_type: FnType) -> Type:
        if len(node.args) != len(fn_type.params):
            self.bag.add(
                "E3005",
                node.span,
                n=len(fn_type.params),
                found=len(node.args),
            )
        else:
            for argument, parameter in zip(node.args, fn_type.params):
                actual = self._check_expr(argument, expected=parameter)
                self._assignable_or_subcategory_error(
                    parameter, actual, argument.span, code="E3006"
                )
        node.call_kind = "fn"
        node.target_name = ""
        node.mono_args = []
        node.mono_key = None
        node.is_method_call = False
        node.receiver_type = None
        node.value_call = True
        return self._annotate(node, fn_type.ret)

    def _static_call(
        self,
        node: ast.Call,
        signature: FnSig,
        qualified: str,
        expected: Type | None = None,
    ) -> Type:
        mapping: dict[str, Type] = {}
        type_params = tuple(signature.type_params)
        explicit_ok = True
        defaults = signature.defaults or tuple(
            self.default_args.get(qualified, [])
        )
        if defaults and len(node.args) < len(signature.params):
            for index in range(len(node.args), len(signature.params)):
                value = defaults[index] if index < len(defaults) else None
                literal = self._const_default_node(value, node.span)
                if literal is None:
                    break
                node.args.append(literal)
        if node.type_args is not None:
            explicit = [
                self._resolve_type(argument, self.type_params)
                for argument in node.type_args
            ]
            if len(explicit) != len(type_params):
                self.bag.add(
                    "E3016",
                    node.span,
                    n=len(type_params),
                    found=len(explicit),
                )
                explicit_ok = False
            else:
                mapping = dict(zip(type_params, explicit))
        if expected is not None and not isinstance(
            expected, (ErrorType, NilType)
        ):
            unify(signature.ret, expected, mapping)
        if not self._check_arguments(
            node, signature.params, mapping, report_arity=explicit_ok
        ):
            node.call_kind = "fn"
            node.target_name = qualified
            node.mono_args = []
            node.mono_key = qualified if not type_params else None
            node.is_method_call = False
            node.receiver_type = None
            return self._annotate(node, ErrorType())
        mono_args, mono_key = self._finalize_mono(
            type_params, mapping, qualified, node
        )
        self._check_trait_bounds(qualified, type_params, mapping, node)
        node.call_kind = "fn"
        node.target_name = qualified
        node.mono_args = mono_args
        node.mono_key = mono_key
        node.is_method_call = False
        node.receiver_type = None
        result = substitute(signature.ret, mapping)
        return self._annotate(node, result)

    def _check_arguments(
        self,
        node: ast.Call,
        params: tuple[Type, ...],
        mapping: dict[str, Type],
        *,
        report_arity: bool = True,
    ) -> bool:
        if len(node.args) != len(params):
            if report_arity:
                self.bag.add(
                    "E3005",
                    node.span,
                    n=len(params),
                    found=len(node.args),
                )
            for argument in node.args:
                self._check_expr(argument)
            return False
        actual_types: list[Type] = []
        for argument, parameter in zip(node.args, params):
            substituted = substitute(parameter, mapping)
            expected = (
                None
                if typesys.contains_type_var(substituted)
                else substituted
            )
            actual = self._check_expr(argument, expected=expected)
            actual_types.append(actual)
            unify(parameter, actual, mapping)
        for index, (parameter, actual) in enumerate(zip(params, actual_types)):
            expected_type = substitute(parameter, mapping)
            self._assignable_or_subcategory_error(
                expected_type, actual, node.args[index].span, code="E3006"
            )
        return True

    def _check_trait_bounds(
        self,
        qualified: str,
        type_params: tuple[str, ...],
        mapping: dict[str, Type],
        node: ast.Call,
    ) -> None:
        """Verify ``[T: Show]`` / ``where`` bounds after substitution.

        Bounds on associated types (``U::Output: Debug``) are parsed and
        exported in the interface, but are deliberately not checked here:
        Larkin has no associated-type projection in the type system yet.
        """
        for param, traits in self.fn_bounds.get(qualified, []) or []:
            if param not in type_params:
                continue
            actual = mapping.get(param)
            if actual is None or isinstance(actual, (ErrorType, TypeVar)):
                continue
            for trait in traits:
                if trait and not self._implements_trait(actual, trait):
                    self.bag.add(
                        "E3030", node.span,
                        type=type_to_str(actual), trait=trait,
                    )

    def _implements_trait(self, ty: Type, trait: str) -> bool:
        """True when an ``impl Trait for Type`` block covers ``ty``."""
        if isinstance(ty, (ErrorType, TypeVar)) or ty == ANY:
            return True
        base = ty
        if isinstance(ty, SubType):
            base = ty.base
        name = getattr(base, "name", "")
        if not name:
            return False
        wanted = short_name(trait)
        for info in self.impls:
            if info.trait_name is None:
                continue
            if short_name(info.trait_name) != wanted:
                continue
            if info.type_name and short_name(info.type_name) == short_name(name):
                return True
        return False

    def _finalize_mono(
        self,
        type_params: tuple[str, ...],
        mapping: dict[str, Type],
        qualified: str,
        node: ast.Call,
    ) -> tuple[list[Type], str | None]:
        if not type_params:
            return [], qualified
        mono_args: list[Type] = []
        for name in type_params:
            if name not in mapping:
                self.bag.add("E3013", node.span)
                return [], None
            mono_args.append(substitute(mapping[name], mapping))
        if not all(is_concrete(argument) for argument in mono_args):
            return [], None
        specialized = qualified + "$" + "$".join(
            mangle_type(argument) for argument in mono_args
        )
        return mono_args, specialized

    def _enum_construction(
        self,
        node: ast.Call,
        callee: ast.Path,
        enum_sig: EnumSig,
        enum_qualified: str,
        variant: VariantSig,
        expected: Type | None = None,
    ) -> Type:
        callee.binding_kind = "enum_variant"
        callee.enum_type_name = enum_qualified
        callee.variant_tag = variant.tag
        mapping: dict[str, Type] = {}
        type_params = tuple(enum_sig.type_params)
        generic_error = False
        explicit = (
            node.type_args
            if node.type_args is not None
            else getattr(callee, "type_args", None)
        )
        if explicit:
            explicit_types = [
                self._resolve_type(argument, self.type_params)
                for argument in explicit
            ]
            if len(explicit_types) != len(type_params):
                self.bag.add(
                    "E3016",
                    node.span,
                    n=len(type_params),
                    found=len(explicit_types),
                )
                generic_error = True
            else:
                mapping = dict(zip(type_params, explicit_types))
        if type_params and not mapping:
            expected_args = self._expected_enum_args(
                expected, enum_qualified, len(type_params)
            )
            if expected_args is not None:
                mapping = dict(zip(type_params, expected_args))
        if len(node.args) != len(variant.payload):
            self.bag.add(
                "E3005",
                node.span,
                n=len(variant.payload),
                found=len(node.args),
            )
            for argument in node.args:
                self._check_expr(argument)
        else:
            for argument, payload_type in zip(node.args, variant.payload):
                substituted = substitute(payload_type, mapping)
                argument_expected = (
                    None
                    if typesys.contains_type_var(substituted)
                    else substituted
                )
                actual = self._check_expr(
                    argument, expected=argument_expected
                )
                unify(payload_type, actual, mapping)
            for index, (payload_type, argument) in enumerate(
                zip(variant.payload, node.args)
            ):
                expected_type = substitute(payload_type, mapping)
                if not self._is_assignable(expected_type, self._type_of(argument)):
                    self.bag.add(
                        "E3001",
                        argument.span,
                        expected=type_to_str(expected_type),
                        found=type_to_str(self._type_of(argument)),
                    )
        if type_params and not generic_error:
            if any(name not in mapping for name in type_params):
                self.bag.add(
                    "E3016",
                    node.span,
                    n=len(type_params),
                    found=0,
                )
        enum_args: list[Type] = [
            substitute(mapping[name], mapping)
            if name in mapping
            else ErrorType()
            for name in type_params
        ]
        if enum_args and not all(
            is_concrete(argument) for argument in enum_args
        ):
            mono_args: list[Type] = []
        else:
            mono_args = list(enum_args)
        enum_type: Type = NamedType(enum_qualified, tuple(enum_args))
        callee.type = enum_type
        node.call_kind = "enum_variant"
        node.enum_type_name = enum_qualified
        node.variant_tag = variant.tag
        node.payload_count = len(variant.payload)
        node.target_name = ""
        node.mono_args = mono_args
        node.mono_key = None
        node.is_method_call = False
        node.receiver_type = None
        return self._annotate(node, enum_type)

    def _type_of(self, node: ast.Expr) -> Type:
        result = getattr(node, "type", None)
        if isinstance(result, Type):
            return result
        return ErrorType()

    def _check_call_method(
        self,
        node: ast.Call,
        callee: ast.FieldAccess,
        expected: Type | None = None,
    ) -> Type:
        receiver_type = self._check_expr(callee.obj)
        callee.method_name = callee.name
        if isinstance(receiver_type, ErrorType):
            callee.type = ErrorType()
            for argument in node.args:
                self._check_expr(argument)
            node.call_kind = "method"
            node.target_name = ""
            node.mono_args = []
            node.mono_key = None
            node.is_method_call = True
            node.receiver_type = ErrorType()
            return self._annotate(node, ErrorType())
        method = self._find_method(receiver_type, callee.name)
        if method is None:
            self.bag.add(
                "E2015",
                callee.span,
                name=callee.name,
                type=type_to_str(receiver_type),
            )
            callee.type = ErrorType()
            for argument in node.args:
                self._check_expr(argument)
            node.call_kind = "method"
            node.target_name = ""
            node.mono_args = []
            node.mono_key = None
            node.is_method_call = True
            node.receiver_type = receiver_type
            return self._annotate(node, ErrorType())
        signature = method.sig
        callee.resolved_method = method.target
        callee.type = FnType(tuple(signature.params), signature.ret)
        self.used_functions.add(method.target)
        mapping: dict[str, Type] = {}
        type_params = tuple(signature.type_params)
        if node.type_args is not None:
            explicit = [
                self._resolve_type(argument, self.type_params)
                for argument in node.type_args
            ]
            if len(explicit) != len(type_params):
                self.bag.add(
                    "E3016",
                    node.span,
                    n=len(type_params),
                    found=len(explicit),
                )
            else:
                mapping = dict(zip(type_params, explicit))
        if expected is not None and not isinstance(
            expected, (ErrorType, NilType)
        ):
            unify(signature.ret, expected, mapping)
        if not self._check_arguments(
            node, signature.params, mapping
        ):
            node.call_kind = "method"
            node.target_name = method.target
            node.mono_args = []
            node.mono_key = None
            node.is_method_call = True
            node.receiver_type = receiver_type
            return self._annotate(node, ErrorType())
        mono_args, mono_key = self._finalize_mono(
            type_params, mapping, method.target, node
        )
        node.call_kind = "method"
        node.target_name = method.target
        node.virtual_method = method.virtual and not isinstance(
            callee.obj, ast.SuperExpr
        )
        node.method_name = callee.name
        node.mono_args = mono_args
        node.mono_key = mono_key
        node.is_method_call = True
        node.receiver_type = receiver_type
        return self._annotate(node, substitute(signature.ret, mapping))

    def _check_cfg_call(self, node: ast.Call) -> Type:
        """Type-check the compile-time ``cfg("key")`` builtin.

        The key must be a string literal. Missing keys evaluate to ``False`` so
        that optional configuration can be tested without declaring it.
        """
        if len(node.args) != 1:
            self.bag.add("E3005", node.span, n=1, found=len(node.args))
            result: Type = BOOL
        else:
            argument = self._check_expr(node.args[0])
            if isinstance(node.args[0], ast.StrLit):
                key = str(node.args[0].value)
                entry = (
                    self.compile_context.get(key)
                    if self.compile_context is not None
                    else None
                )
                if entry is None:
                    node.cfg_value = False
                    node.cfg_kind = "bool"
                    result = BOOL
                else:
                    node.cfg_value = entry.value
                    node.cfg_kind = entry.kind
                    result = {
                        "bool": BOOL,
                        "str": STR,
                        "int": INT,
                        "float": FLOAT,
                    }[entry.kind]
            else:
                self.bag.add(
                    "E3006",
                    node.args[0].span,
                    expected="Str literal",
                    found=type_to_str(argument),
                )
                result = BOOL
        node.call_kind = "builtin"
        node.target_name = "cfg"
        node.mono_args = []
        node.mono_key = "cfg"
        node.is_method_call = False
        node.receiver_type = None
        return self._annotate(node, result)

    def _builtin_call(self, node: ast.Call, name: str) -> Type:
        if name == "cfg":
            return self._check_cfg_call(node)
        minimum, maximum = _BUILTIN_ARITY[name]
        if not (minimum <= len(node.args) <= maximum):
            self.bag.add(
                "E3005",
                node.span,
                n=minimum if minimum == maximum else maximum,
                found=len(node.args),
            )
            for argument in node.args:
                self._check_expr(argument)
        else:
            self._check_builtin_arguments(node, name)
        node.call_kind = "builtin"
        node.target_name = name
        node.mono_args = []
        node.mono_key = name
        node.is_method_call = False
        node.receiver_type = None
        return self._annotate(node, _BUILTIN_RETS[name])

    def _check_builtin_arguments(self, node: ast.Call, name: str) -> None:
        if name in ("print", "println", "eprintln", "str"):
            self._check_expr(node.args[0])
            return
        if name == "input":
            if node.args:
                argument = self._check_expr(node.args[0])
                if not isinstance(argument, ErrorType) and argument != STR:
                    self.bag.add(
                        "E3006",
                        node.args[0].span,
                        expected="Str",
                        found=type_to_str(argument),
                    )
            return
        if name == "len":
            argument = self._check_expr(node.args[0])
            if isinstance(argument, ErrorType) or argument == ANY:
                return
            if isinstance(argument, ArrayType) or argument == STR:
                return
            self.bag.add(
                "E3006",
                node.args[0].span,
                expected="Str or [T]",
                found=type_to_str(argument),
            )
            return
        if name == "push":
            array_type = self._check_expr(node.args[0])
            element_type = self._check_expr(node.args[1])
            if isinstance(array_type, ArrayType):
                if not self._is_assignable(array_type.elem, element_type):
                    self.bag.add(
                        "E3006",
                        node.args[1].span,
                        expected=type_to_str(array_type.elem),
                        found=type_to_str(element_type),
                    )
                self._require_mutable_root(node.args[0])
            elif not isinstance(array_type, ErrorType):
                self.bag.add(
                    "E3006",
                    node.args[0].span,
                    expected="[T]",
                    found=type_to_str(array_type),
                )
            return
        if name == "panic":
            argument = self._check_expr(node.args[0])
            if not isinstance(argument, ErrorType) and argument != STR:
                self.bag.add(
                    "E3006",
                    node.args[0].span,
                    expected="Str",
                    found=type_to_str(argument),
                )
            return
        if name == "assert":
            condition = self._check_expr(node.args[0])
            if not isinstance(condition, ErrorType) and condition != BOOL:
                self.bag.add(
                    "E3006",
                    node.args[0].span,
                    expected="Bool",
                    found=type_to_str(condition),
                )
            if len(node.args) > 1:
                message = self._check_expr(node.args[1])
                if not isinstance(message, ErrorType) and message != STR:
                    self.bag.add(
                        "E3006",
                        node.args[1].span,
                        expected="Str",
                        found=type_to_str(message),
                    )
            return
        if name == "CustomError":
            kind_arg = node.args[0]
            if isinstance(kind_arg, ast.Var) and kind_arg.name in ("E", "W", "R"):
                kind_arg.binding_kind = "error_kind"
                kind_arg.error_kind = kind_arg.name
                kind_arg.type = ANY
            elif isinstance(kind_arg, ast.StrLit) and kind_arg.value in ("E", "W", "R"):
                pass
            else:
                self.bag.add(
                    "E2002",
                    kind_arg.span,
                    found=type_to_str(self._check_expr(kind_arg)),
                )
            code_type = self._check_expr(node.args[1])
            if not isinstance(code_type, ErrorType) and code_type not in (INT, STR):
                self.bag.add(
                    "E3006",
                    node.args[1].span,
                    expected="Int or Str",
                    found=type_to_str(code_type),
                )
            message_type = self._check_expr(node.args[2], expected=STR)
            if not isinstance(message_type, ErrorType) and message_type != STR:
                self.bag.add(
                    "E3006",
                    node.args[2].span,
                    expected="Str",
                    found=type_to_str(message_type),
                )
            return
        if name in ("int", "float"):
            argument = self._check_expr(node.args[0])
            if isinstance(argument, ErrorType):
                return
            allowed = (
                (INT, FLOAT, CHAR) if name == "int" else (INT, FLOAT)
            )
            if argument == ANY:
                return
            if argument not in allowed:
                self.bag.add(
                    "E3006",
                    node.args[0].span,
                    expected=" or ".join(type_to_str(item) for item in allowed),
                    found=type_to_str(argument),
                )
            return

        # Unknown/standard-library builtins: type-check their arguments so
        # field accesses and nested calls receive annotations.
        for argument in node.args:
            self._check_expr(argument)

    # -- struct / enum construction ------------------------------------
    def _check_struct_lit(self, node: ast.StructLit) -> Type:
        type_expr = node.type_expr
        if not isinstance(type_expr, ast.TypeName):
            self.bag.add(
                "E3021",
                type_expr.span,
                name=type_to_str(
                    getattr(type_expr, "resolved_type", ErrorType())
                ),
            )
            for field_init in node.fields:
                self._check_expr(field_init.value)
            return self._annotate(node, ErrorType())
        reference = self._lookup_type_ref(
            type_expr.name, type_expr.qualifier
        )
        if reference is None:
            self.bag.add(
                "E2003",
                type_expr.span,
                name=_spelling(type_expr.name, type_expr.qualifier),
            )
            for field_init in node.fields:
                self._check_expr(field_init.value)
            return self._annotate(node, ErrorType())
        if reference.kind != "struct":
            if reference.kind == "class" and self._is_team_qualified(
                reference.qualified
            ):
                self.bag.add(
                    "E2024",
                    type_expr.span,
                    name=short_name(reference.qualified),
                )
            else:
                self.bag.add("E3021", type_expr.span, name=reference.qualified)
            for field_init in node.fields:
                self._check_expr(field_init.value)
            return self._annotate(node, ErrorType())
        struct_sig = self._struct_sig(NamedType(reference.qualified))
        if struct_sig is None:
            self.bag.add("E3021", type_expr.span, name=reference.qualified)
            for field_init in node.fields:
                self._check_expr(field_init.value)
            return self._annotate(node, ErrorType())
        explicit_args = [
            self._resolve_type(argument, self.type_params)
            for argument in (type_expr.args or [])
        ]
        type_params = tuple(struct_sig.type_params)
        mapping: dict[str, Type] = {}
        if explicit_args:
            if len(explicit_args) != len(type_params):
                self.bag.add(
                    "E3016",
                    type_expr.span,
                    n=len(type_params),
                    found=len(explicit_args),
                )
            else:
                mapping = dict(zip(type_params, explicit_args))
        # index the initializers
        initializers: dict[str, ast.FieldInit] = {}
        for field_init in node.fields:
            previous = initializers.get(field_init.name)
            if previous is not None:
                self.bag.add(
                    "E2011",
                    field_init.span,
                    field=field_init.name,
                    labels=[Label(previous.span, _LABEL_PREVIOUS)],
                )
                continue
            initializers[field_init.name] = field_init
        declared = struct_sig.field_map()
        for name in initializers:
            if name not in declared:
                self.bag.add(
                    "E2009",
                    initializers[name].span,
                    field=name,
                    type=struct_sig.name,
                )
        # first pass: check values and infer type arguments
        for field_name, field_type in struct_sig.fields:
            field_init = initializers.get(field_name)
            if field_init is None:
                continue
            substituted = substitute(field_type, mapping)
            expected = (
                None
                if typesys.contains_type_var(substituted)
                else substituted
            )
            actual = self._check_expr(field_init.value, expected=expected)
            unify(field_type, actual, mapping)
        for field_name, field_type in struct_sig.fields:
            field_init = initializers.get(field_name)
            if field_init is None:
                labels: list[Label] = []
                declaration = self.structs.get(short_name(struct_sig.name))
                if declaration is not None:
                    for candidate in declaration.fields:
                        if candidate.name == field_name:
                            labels.append(Label(candidate.span, _LABEL_DECLARED))
                            break
                self.bag.add(
                    "E2010",
                    node.span,
                    field=field_name,
                    type=struct_sig.name,
                    labels=labels,
                )
                continue
            expected_type = substitute(field_type, mapping)
            actual = self._type_of(field_init.value)
            self._assignable_or_subcategory_error(
                expected_type, actual, field_init.value.span
            )
        mono_args: list[Type] = []
        for name in type_params:
            if name in mapping:
                mono_args.append(substitute(mapping[name], mapping))
            else:
                mono_args.append(ErrorType())
                self.bag.add("E3013", node.span)
        struct_type: Type = NamedType(struct_sig.name, tuple(mono_args))
        type_expr.resolved_type = struct_type
        node.type_name = struct_sig.name
        node.struct_type = struct_type
        node.field_order = [name for name, _ in struct_sig.fields]
        return self._annotate(node, struct_type)

    # -- field access / indexing ---------------------------------------
    def _check_field_access(self, node: ast.FieldAccess) -> Type:
        object_type = self._check_expr(node.obj)
        if isinstance(object_type, ErrorType):
            return self._annotate(node, ErrorType())
        if isinstance(object_type, SubType):
            object_type = object_type.base
        if isinstance(object_type, TupleType):
            if node.name.isdigit():
                index = int(node.name)
                if 0 <= index < len(object_type.items):
                    node.tuple_index = index
                    return self._annotate(node, object_type.items[index])
                self.bag.add(
                    "E3029",
                    node.span,
                    index=node.name,
                    type=type_to_str(object_type),
                )
                return self._annotate(node, ErrorType())
            self.bag.add(
                "E2009",
                node.span,
                field=node.name,
                type=type_to_str(object_type),
            )
            return self._annotate(node, ErrorType())
        if object_type == ERROR:
            if node.name in ("kind", "message"):
                node.error_field = node.name
                return self._annotate(node, STR)
            if node.name == "code":
                node.error_field = node.name
                return self._annotate(node, ANY)
            self.bag.add(
                "E2009", node.span, field=node.name, type="Error"
            )
            return self._annotate(node, ErrorType())
        if isinstance(object_type, NamedType):
            class_sig = self.class_sigs.get(object_type.name) or self._dep_class_sig(
                object_type.name
            )
            if class_sig is not None:
                for index, (field_name, field_type) in enumerate(class_sig.fields):
                    if field_name == node.name:
                        node.field_index = index
                        node.class_field = True
                        return self._annotate(node, field_type)
                self.bag.add(
                    "E2009",
                    node.span,
                    field=node.name,
                    type=type_to_str(object_type),
                )
                return self._annotate(node, ErrorType())
            struct_sig = self._struct_sig(object_type)
            if struct_sig is not None:
                for index, (field_name, field_type) in enumerate(
                    struct_sig.fields
                ):
                    if field_name != node.name:
                        continue
                    node.field_index = index
                    mapping: dict[str, Type] = {}
                    if len(struct_sig.type_params) == len(object_type.args):
                        mapping = dict(
                            zip(struct_sig.type_params, object_type.args)
                        )
                    return self._annotate(
                        node, substitute(field_type, mapping)
                    )
                method = self._find_method(object_type, node.name)
                if method is not None:
                    node.resolved_method = method.target
                    return self._annotate(
                        node,
                        FnType(tuple(method.sig.params), method.sig.ret),
                    )
                self.bag.add(
                    "E2009",
                    node.span,
                    field=node.name,
                    type=type_to_str(object_type),
                )
                return self._annotate(node, ErrorType())
            self.bag.add(
                "E2009",
                node.span,
                field=node.name,
                type=type_to_str(object_type),
            )
            return self._annotate(node, ErrorType())
        if object_type == ANY:
            self.bag.add("E3003", node.span, op=".", type="Any")
            return self._annotate(node, ErrorType())
        self.bag.add(
            "E2009",
            node.span,
            field=node.name,
            type=type_to_str(object_type),
        )
        return self._annotate(node, ErrorType())

    def _check_index(self, node: ast.Index) -> Type:
        object_type = self._check_expr(node.obj)
        index_type = self._check_expr(node.index, expected=INT)
        if isinstance(object_type, ErrorType):
            return self._annotate(node, ErrorType())
        element: Type
        if isinstance(object_type, ArrayType):
            element = object_type.elem
        elif object_type == STR:
            element = CHAR
        elif object_type == ANY:
            self.bag.add("E3003", node.span, op="[]", type="Any")
            return self._annotate(node, ErrorType())
        else:
            self.bag.add(
                "E3008", node.span, found=type_to_str(object_type)
            )
            return self._annotate(node, ErrorType())
        if not isinstance(index_type, ErrorType) and index_type != INT:
            self.bag.add(
                "E3009", node.index.span, found=type_to_str(index_type)
            )
        return self._annotate(node, element)

    def _check_slice(self, node: ast.Slice) -> Type:
        object_type = self._check_expr(node.obj)
        if node.start is not None:
            start_type = self._check_expr(node.start, expected=INT)
            if not isinstance(start_type, ErrorType) and start_type != INT:
                self.bag.add(
                    "E3009", node.start.span, found=type_to_str(start_type)
                )
        if node.end is not None:
            end_type = self._check_expr(node.end, expected=INT)
            if not isinstance(end_type, ErrorType) and end_type != INT:
                self.bag.add(
                    "E3009", node.end.span, found=type_to_str(end_type)
                )
        if isinstance(object_type, ErrorType):
            return self._annotate(node, ErrorType())
        if isinstance(object_type, ArrayType):
            return self._annotate(node, object_type)
        if object_type == STR:
            return self._annotate(node, STR)
        if object_type == ANY:
            self.bag.add("E3003", node.span, op="[]", type="Any")
            return self._annotate(node, ErrorType())
        self.bag.add("E3008", node.span, found=type_to_str(object_type))
        return self._annotate(node, ErrorType())

    # -- v0.2 error handling / with ------------------------------------
    def _check_raise(self, node: ast.RaiseExpr) -> Type:
        error_type = self._check_expr(node.error, expected=ERROR)
        if not isinstance(error_type, ErrorType) and error_type not in (ERROR, ANY):
            self.bag.add(
                "E3006",
                node.error.span,
                expected="Error",
                found=type_to_str(error_type),
            )
        node.diverges = True
        return self._annotate(node, VOID)

    def _check_error_pattern(self, pattern: ast.ErrorPattern) -> None:
        if pattern.code is not None:
            code_type = self._check_expr(pattern.code)
            if not isinstance(code_type, ErrorType) and code_type not in (INT, STR):
                self.bag.add(
                    "E2002",
                    pattern.code.span,
                    found=type_to_str(code_type),
                )
        if pattern.name is not None:
            self._declare_local(
                pattern.name,
                ERROR,
                pattern.span,
                "error",
                mutable=False,
                warn_shadow=False,
            )

    def _check_believe(self, node: ast.BelieveExpr) -> Type:
        """Type-check both sides of each belief and require compatibility.

        ``believe { 1 + 1 = 3 }`` is intentionally allowed even though the two
        expressions are not equal at runtime; the checker only verifies that the
        replacement expression can stand in for the left-hand expression's type.
        """
        for belief in node.beliefs:
            lhs_type = self._check_expr(belief.lhs)
            rhs_type = self._check_expr(belief.rhs, expected=lhs_type)
            self._assignable_or_subcategory_error(
                lhs_type, rhs_type, belief.rhs.span, code="E3006"
            )
        return self._annotate(node, VOID)

    def _check_try(
        self, node: ast.TryExpr, expected: Type | None = None
    ) -> Type:
        body_type, body_diverges = self._check_block(
            node.body, expected=expected
        )
        types: list[Type] = [] if body_diverges else [body_type]
        for handler in node.handlers:
            self._push_scope()
            self._check_error_pattern(handler.pattern)
            handler_type, handler_diverges = self._check_block(
                handler.body, expected=expected
            )
            self._pop_scope()
            if not handler_diverges:
                types.append(handler_type)
        if node.finally_body is not None:
            self._check_block(node.finally_body)
        if not node.handlers and node.finally_body is None:
            self.bag.add("E2001", node.span)
        if not types:
            node.diverges = True
            return self._annotate(node, VOID)
        if len(types) == 1:
            return self._annotate(node, types[0])
        return self._annotate(
            node, self._join_types(types, node.span, "E3001")
        )

    def _check_with(
        self, node: ast.WithExpr, expected: Type | None = None
    ) -> Type:
        # Check managers inside out; nested lowering keeps evaluation order.
        for binding in node.managers:
            manager_type = self._check_expr(binding.manager)
            enter_type: Type = ANY
            if isinstance(manager_type, PtrType):
                enter_type = manager_type.inner
            elif isinstance(manager_type, ErrorType):
                enter_type = ErrorType()
            elif manager_type != ANY:
                enter = self._find_method(manager_type, "enter")
                exit_method = self._find_method(manager_type, "exit")
                if enter is None or exit_method is None:
                    self.bag.add(
                        "E2007",
                        binding.manager.span,
                        type=type_to_str(manager_type),
                    )
                elif enter is not None:
                    enter_type = enter.sig.ret
            if binding.name is not None:
                self._declare_local(
                    binding.name,
                    enter_type,
                    binding.span,
                    "let",
                    mutable=False,
                )
            if isinstance(binding.manager, ast.Var):
                binding.manager.used = True
        body_type, _ = self._check_block(node.body, expected=expected)
        return self._annotate(node, body_type)

    def _check_addressable(self, target: ast.Expr, *, check_uses: bool = True) -> Type:
        if isinstance(target, ast.Var):
            local = self._find_local(target.name)
            if local is not None:
                local.used = True
                if check_uses:
                    self._borrow_use(local, target.name, target.span)
                target.binding_kind = "local"
                return self._annotate(target, local.type)
            global_decl = self.globals.get(target.name)
            if global_decl is not None:
                target.binding_kind = "global"
                target.global_name = qualify(self.module_path, target.name)
                return self._annotate(
                    target, self.global_types.get(target.name, ErrorType())
                )
            self.bag.add("E2001", target.span, name=target.name)
            return self._annotate(target, ErrorType())
        if isinstance(target, ast.FieldAccess):
            return self._check_field_access(target)
        if isinstance(target, ast.Index):
            return self._check_index(target)
        self.bag.add("E2008", target.span, found=type_to_str(self._type_of(target)))
        return self._annotate(target, ErrorType())

    # -- operators ------------------------------------------------------
    def _check_unary(self, node: ast.Unary) -> Type:
        op = node.op
        if op in ("&", "&mut"):
            # `_record_borrow` performs the full conflict/move check; suppress
            # the generic use-check on the operand to avoid duplicate errors.
            operand = self._check_addressable(node.operand, check_uses=False)
            if isinstance(operand, ErrorType):
                return self._annotate(node, ErrorType())
            self._record_borrow(node, "mut" if op == "&mut" else "shared")
            return self._annotate(node, PtrType(operand))
        if op == "*":
            operand = self._check_expr(node.operand)
            if isinstance(operand, ErrorType):
                return self._annotate(node, ErrorType())
            if isinstance(operand, PtrType):
                node.ptr_deref = True
                return self._annotate(node, operand.inner)
            self.bag.add(
                "E2008", node.span, found=type_to_str(operand)
            )
            return self._annotate(node, ErrorType())
        operand = self._check_expr(node.operand)
        if isinstance(operand, ErrorType):
            return self._annotate(node, ErrorType())
        if operand == ANY:
            self.bag.add("E3003", node.span, op=op, type="Any")
            return self._annotate(node, ErrorType())
        if op in ("-", "+"):
            if operand in (INT, FLOAT):
                return self._annotate(node, operand)
            self.bag.add(
                "E3003", node.span, op=op, type=type_to_str(operand)
            )
            return self._annotate(node, ErrorType())
        if op == "~":
            if operand == INT:
                return self._annotate(node, INT)
            self.bag.add(
                "E3003", node.span, op=op, type=type_to_str(operand)
            )
            return self._annotate(node, ErrorType())
        if op in ("!", "not"):
            if operand == BOOL:
                return self._annotate(node, BOOL)
            self.bag.add(
                "E3003", node.span, op=op, type=type_to_str(operand)
            )
            return self._annotate(node, ErrorType())
        self.bag.add("E3027", node.span, feature=f"unary {op}")
        return self._annotate(node, ErrorType())

    def _check_binary(self, node: ast.Binary) -> Type:
        left_type = self._check_expr(node.left)
        right_type = self._check_expr(node.right, expected=left_type)
        return self._annotate(
            node,
            self._binary_result(
                node.op, left_type, right_type, node.span
            ),
        )

    def _binary_result(
        self, op: str, left: Type, right: Type, span: Span
    ) -> Type:
        if isinstance(left, ErrorType) or isinstance(right, ErrorType):
            return ErrorType()
        if left == ANY or right == ANY:
            self.bag.add("E3003", span, op=op, type="Any")
            return ErrorType()
        if op in ("&&", "||", "and", "or"):
            if left != BOOL:
                self.bag.add(
                    "E3004", span, found=type_to_str(left)
                )
            if right != BOOL:
                self.bag.add(
                    "E3004", span, found=type_to_str(right)
                )
            return BOOL
        if op in ("==", "!="):
            if (
                is_numeric(left)
                and is_numeric(right)
                and base_type(left) != base_type(right)
                and not (
                    {base_type(left), base_type(right)} <= {INT, LONG, FLOAT}
                )
            ):
                self.bag.add(
                    "E3002",
                    span,
                    expected=type_to_str(left),
                    found=type_to_str(right),
                )
                return BOOL
            if not (
                self._is_assignable(left, right)
                or self._is_assignable(right, left)
            ):
                self.bag.add(
                    "E3001",
                    span,
                    expected=type_to_str(left),
                    found=type_to_str(right),
                )
            return BOOL
        if op in ("<", "<=", ">", ">="):
            if is_numeric(left) or is_numeric(right):
                if is_numeric(left) and is_numeric(right):
                    if base_type(left) != base_type(right) and not (
                        {base_type(left), base_type(right)} <= {INT, LONG, FLOAT}
                    ):
                        self.bag.add(
                            "E3002",
                            span,
                            expected=type_to_str(left),
                            found=type_to_str(right),
                        )
                    return BOOL
                self.bag.add(
                    "E3003", span, op=op, type=type_to_str(
                        left if not is_numeric(left) else right
                    )
                )
                return BOOL
            if (
                base_type(left) == base_type(right)
                and base_type(left) in (CHAR, STR)
            ):
                return BOOL
            self.bag.add(
                "E3003",
                span,
                op=op,
                type=f"{type_to_str(left)}, {type_to_str(right)}",
            )
            return BOOL
        if op in ("+", "-", "*", "/", "%", "**"):
            if is_primitive(left, "Long") or is_primitive(right, "Long"):
                numeric = (INT, LONG, FLOAT)
                if base_type(left) in numeric and base_type(right) in numeric:
                    if base_type(left) == FLOAT or base_type(right) == FLOAT:
                        if op == "**":
                            return FLOAT
                        return FLOAT
                    return LONG
                self.bag.add(
                    "E3003",
                    span,
                    op=op,
                    type=f"{type_to_str(left)}, {type_to_str(right)}",
                )
                return ErrorType()
            if is_primitive(left, "Int") and is_primitive(right, "Int"):
                return INT
            if is_primitive(left, "Float") and is_primitive(right, "Float"):
                return FLOAT
            if op == "+" and is_primitive(left, "Str") and is_primitive(right, "Str"):
                return STR
            if (
                is_numeric(left)
                and is_numeric(right)
                and base_type(left) != base_type(right)
            ):
                self.bag.add(
                    "E3002",
                    span,
                    expected=type_to_str(left),
                    found=type_to_str(right),
                )
                return ErrorType()
            self.bag.add(
                "E3003",
                span,
                op=op,
                type=f"{type_to_str(left)}, {type_to_str(right)}",
            )
            return ErrorType()
        if op in ("&", "|", "^", "<<", ">>"):
            if is_primitive(left, "Int") and is_primitive(right, "Int"):
                return INT
            self.bag.add(
                "E3003",
                span,
                op=op,
                type=f"{type_to_str(left)}, {type_to_str(right)}",
            )
            return ErrorType()
        if op == "..":
            if is_primitive(left, "Int") and is_primitive(right, "Int"):
                return RangeType()
            self.bag.add(
                "E3003", span, op="..", type=f"{type_to_str(left)}, {type_to_str(right)}"
            )
            return ErrorType()
        self.bag.add("E3027", span, feature=f"operator `{op}`")
        return ErrorType()

    def _class_base_chain(self, qualified: str) -> list[str]:
        """Return ``[qualified, base, base-of-base, ...]`` for a class type."""
        chain: list[str] = []
        seen: set[str] = set()
        current: str | None = qualified
        while current and current not in seen:
            seen.add(current)
            chain.append(current)
            signature = self.class_sigs.get(current) or self._dep_class_sig(
                current
            )
            if signature is None:
                break
            current = signature.base
        return chain

    def _is_assignable(self, expected: Type, actual: Type) -> bool:
        """Assignability including subclass-to-base class upcasting.

        Everything ``typesys.is_assignable`` accepts is accepted, plus a value
        of a class type may be used where any of its base classes is expected
        (the conversion is an upcast, valid because class values are
        references and layouts share the base prefix).
        """
        if is_assignable(expected, actual):
            return True
        if isinstance(expected, OptionalType):
            if isinstance(actual, OptionalType):
                return self._is_assignable(expected.inner, actual.inner)
            return self._is_assignable(expected.inner, actual)
        if isinstance(expected, ArrayType) and isinstance(actual, ArrayType):
            return self._is_assignable(expected.elem, actual.elem)
        if isinstance(expected, TupleType) and isinstance(actual, TupleType):
            if len(expected.items) != len(actual.items):
                return False
            return all(
                self._is_assignable(item, other)
                for item, other in zip(expected.items, actual.items)
            )
        if isinstance(expected, FnType) and isinstance(actual, FnType):
            if len(expected.params) != len(actual.params):
                return False
            if not all(
                self._is_assignable(param, other)
                for param, other in zip(expected.params, actual.params)
            ):
                return False
            return self._is_assignable(expected.ret, actual.ret)
        if isinstance(expected, NamedType) and isinstance(actual, NamedType):
            if expected.name == actual.name:
                if len(expected.args) != len(actual.args):
                    return False
                return all(
                    self._is_assignable(arg, other)
                    for arg, other in zip(expected.args, actual.args)
                )
            return expected.name in self._class_base_chain(actual.name)
        return False

    def _assignable_or_subcategory_error(
        self, expected: Type, actual: Type, span: Span, code: str = "E3001"
    ) -> bool:
        """True when assignable; emits E0711 for subcategory conversions."""
        if self._is_assignable(expected, actual):
            return True
        if isinstance(expected, SubType) or isinstance(actual, SubType):
            self.bag.add(
                "E0711",
                span,
                found=type_to_str(actual),
                expected=type_to_str(expected),
            )
            return False
        self.bag.add(
            code,
            span,
            expected=type_to_str(expected),
            found=type_to_str(actual),
        )
        return False

    def _check_type_test(self, node: ast.TypeTest) -> Type:
        self._check_expr(node.value)
        target = self._resolve_type(node.target, self.type_params)
        node.target_type = target
        if isinstance(target, ErrorType):
            return self._annotate(node, BOOL)
        descriptor = self._type_test_descriptor(
            target, node.span, allow_optional=True
        )
        if descriptor is not None:
            node.test_desc = descriptor
        return self._annotate(node, BOOL)

    def _type_test_descriptor(
        self, target: Type, span: Span, *, allow_optional: bool
    ) -> Any | None:
        """Return the runtime descriptor for ``is``/``as?`` targets.

        ``None`` means the target is not runtime-testable; an ``E3028``
        diagnostic has been emitted unless the target is already poisoned.
        """
        if isinstance(target, ErrorType):
            return None
        if target == ANY:
            return ["any"]
        if target == INT:
            return ["int"]
        if target == FLOAT:
            return ["float"]
        if target == BOOL:
            return ["bool"]
        if target == STR:
            return ["str"]
        if target == ERROR:
            return ["error"]
        if isinstance(target, OptionalType):
            if allow_optional:
                inner = self._type_test_descriptor(
                    target.inner, span, allow_optional=True
                )
                if inner is not None:
                    return ["optional", inner]
            else:
                self.bag.add("E3028", span, type=type_to_str(target))
            return None
        if isinstance(target, ArrayType):
            inner = self._type_test_descriptor(
                target.elem, span, allow_optional=True
            )
            if inner is not None:
                return ["array", inner]
            return None
        if isinstance(target, TupleType):
            items: list[Any] = []
            for item in target.items:
                descriptor = self._type_test_descriptor(
                    item, span, allow_optional=True
                )
                if descriptor is None:
                    return None
                items.append(descriptor)
            return ["tuple", items]
        if isinstance(target, NamedType):
            if self.class_sigs.get(target.name) is not None or (
                self._dep_class_sig(target.name) is not None
            ):
                return ["class", target.name]
            if self._struct_sig(target) is not None:
                return ["struct", target.name]
            if self._enum_sig(target.name) is not None:
                return ["enum", target.name]
            self.bag.add("E3028", span, type=type_to_str(target))
            return None
        self.bag.add("E3028", span, type=type_to_str(target))
        return None

    def _check_cast(self, node: ast.Cast) -> Type:
        target = self._resolve_type(node.target, self.type_params)
        source = self._check_expr(node.value)
        node.target_type = target
        node.cast_kind = ""
        if isinstance(source, ErrorType) or isinstance(target, ErrorType):
            return self._annotate(node, target)
        if getattr(node, "safe", False):
            descriptor = self._type_test_descriptor(
                target, node.span, allow_optional=False
            )
            if descriptor is None:
                return self._annotate(node, OptionalType(target))
            node.test_desc = descriptor
            return self._annotate(node, OptionalType(target))
        kind: str | None = None
        source_base = base_type(source)
        target_base = base_type(target)
        if isinstance(source, NamedType):
            alias = self.type_aliases.get(short_name(source.name))
            if alias is not None and alias.newtype:
                base_type_of_alias = self._resolve_type(alias.target, {})
                if is_assignable(target_base, base_type_of_alias):
                    node.cast_kind = "newtype"
                    return self._annotate(node, target)
        if isinstance(target, NamedType):
            alias = self.type_aliases.get(short_name(target.name))
            if alias is not None and alias.newtype:
                base_type_of_alias = self._resolve_type(alias.target, {})
                if is_assignable(base_type_of_alias, source_base):
                    node.cast_kind = "newtype"
                    return self._annotate(node, target)
        if source_base == LONG:
            if target_base == INT:
                kind = "long_int"
            elif target_base == LONG:
                kind = "long_long"
            elif target_base == FLOAT:
                kind = "long_float"
        elif target_base == LONG:
            if source_base == INT or source_base == CHAR:
                kind = "int_long"
            elif source_base == FLOAT:
                kind = "float_long"
            elif source_base == LONG:
                kind = "long_long"
        if kind is not None:
            node.cast_kind = kind
            return self._annotate(node, target)
        if source_base == target_base and (
            isinstance(source, SubType) or isinstance(target, SubType)
        ):
            source_path = source.path if isinstance(source, SubType) else ()
            target_path = target.path if isinstance(target, SubType) else ()
            nested = (
                target_path[: len(source_path)] == source_path
                or source_path[: len(target_path)] == target_path
            )
            if not nested:
                self.bag.add(
                    "E3022",
                    node.span,
                    from_type=type_to_str(source),
                    to_type=type_to_str(target),
                )
                return self._annotate(node, target)
            kind = "subtype"
        elif source_base == INT:
            if target_base == FLOAT:
                kind = "int_float"
            elif target_base == CHAR:
                kind = "int_char"
            elif target_base == INT:
                kind = "int_int"
        elif source_base == FLOAT:
            if target_base == INT:
                kind = "float_int"
            elif target_base == FLOAT:
                kind = "float_float"
        elif source_base == CHAR:
            if target_base == INT:
                kind = "char_int"
        if kind is None:
            self.bag.add(
                "E3022",
                node.span,
                from_type=type_to_str(source),
                to_type=type_to_str(target),
            )
            return self._annotate(node, target)
        node.cast_kind = kind
        return self._annotate(node, target)

    def _check_unwrap(self, node: ast.Unwrap) -> Type:
        operand = self._check_expr(node.operand)
        if isinstance(operand, ErrorType):
            return self._annotate(node, ErrorType())
        if isinstance(operand, OptionalType):
            return self._annotate(node, operand.inner)
        self.bag.add("E3018", node.span, found=type_to_str(operand))
        return self._annotate(node, ErrorType())

    def _check_range(self, node: ast.RangeExpr, allowed: bool) -> Type:
        start_type = self._check_expr(node.start, expected=INT)
        end_type = self._check_expr(node.end, expected=INT)
        if isinstance(start_type, ErrorType) or isinstance(end_type, ErrorType):
            return self._annotate(node, RangeType())
        if start_type != INT:
            self.bag.add(
                "E3003", node.start.span, op="..", type=type_to_str(start_type)
            )
        if end_type != INT:
            self.bag.add(
                "E3003", node.end.span, op="..", type=type_to_str(end_type)
            )
        if not allowed:
            self.bag.add(
                "E3003", node.span, op="..", type="Range"
            )
        return self._annotate(node, RangeType())

    # -- control flow ---------------------------------------------------
    def _require_bool(self, type_: Type, span: Span) -> None:
        if isinstance(type_, ErrorType):
            return
        if type_ != BOOL:
            self.bag.add("E3004", span, found=type_to_str(type_))

    def _check_if(
        self, node: ast.IfExpr, expected: Type | None = None
    ) -> Type:
        condition = self._check_expr(node.cond, expected=BOOL)
        self._require_bool(condition, node.cond.span)
        then_type, then_diverges = self._check_block(
            node.then, expected=expected
        )
        if node.else_ is None:
            node.diverges = False
            return self._annotate(node, VOID)
        if isinstance(node.else_, ast.Block):
            else_type, else_diverges = self._check_block(
                node.else_, expected=expected
            )
        elif isinstance(node.else_, ast.IfExpr):
            else_type = self._check_if(node.else_, expected)
            else_diverges = bool(getattr(node.else_, "diverges", False))
        else:
            else_type = self._check_expr(node.else_, expected=expected)
            else_diverges = False
        if then_diverges and else_diverges:
            node.diverges = True
            return self._annotate(node, VOID)
        if then_diverges:
            node.diverges = False
            return self._annotate(node, else_type)
        if else_diverges:
            node.diverges = False
            return self._annotate(node, then_type)
        node.diverges = False
        return self._annotate(
            node,
            self._join_types([then_type, else_type], node.span, "E3010"),
        )

    def _check_match(
        self, node: ast.MatchExpr, expected: Type | None = None
    ) -> Type:
        subject_type = self._check_expr(node.subject)
        node.subject_type = subject_type
        arm_types: list[Type] = []
        for match_arm in node.arms:
            self._push_scope()
            self._check_pattern(match_arm.pattern, subject_type)
            if match_arm.guard is not None:
                guard_type = self._check_expr(
                    match_arm.guard, expected=BOOL
                )
                self._require_bool(guard_type, match_arm.guard.span)
            arm_type = self._check_expr(
                match_arm.body, expected=expected
            )
            self._pop_scope()
            if not self._expr_diverges(match_arm.body):
                arm_types.append(arm_type)
        self._check_match_exhaustive(node, subject_type)
        if not arm_types:
            node.diverges = True
            return self._annotate(node, VOID)
        node.diverges = False
        return self._annotate(
            node, self._join_types(arm_types, node.span, "E3011")
        )

    def _expr_diverges(self, node: ast.Expr) -> bool:
        if isinstance(
            node, (ast.ReturnExpr, ast.BreakExpr, ast.ContinueExpr, ast.RaiseExpr)
        ):
            return True
        return bool(getattr(node, "diverges", False))

    def _join_types(
        self, types: list[Type], span: Span, code: str
    ) -> Type:
        result: Type | None = None
        saw_nil = False
        for type_ in types:
            if isinstance(type_, ErrorType):
                continue
            if isinstance(type_, NilType):
                saw_nil = True
                continue
            if result is None:
                result = type_
                continue
            if result == type_:
                continue
            if self._is_assignable(result, type_):
                continue
            if self._is_assignable(type_, result):
                result = type_
                continue
            self.bag.add(
                code,
                span,
                expected=type_to_str(result),
                found=type_to_str(type_),
            )
            return ErrorType()
        if saw_nil:
            if result is None:
                return NIL
            if isinstance(result, OptionalType):
                return result
            return OptionalType(result)
        return result if result is not None else ErrorType()

    def _check_match_exhaustive(
        self, node: ast.MatchExpr, subject_type: Type
    ) -> None:
        if isinstance(subject_type, ErrorType) or not node.arms:
            if not node.arms:
                self.bag.add("E3012", node.span, type="<empty>")
            return
        patterns = [
            arm.pattern for arm in node.arms if arm.guard is None
        ]
        for pattern in patterns:
            if isinstance(pattern, ast.WildcardPat):
                return
            if isinstance(pattern, ast.BindingPat):
                return
        if subject_type == BOOL:
            covered: set[bool] = set()
            for pattern in patterns:
                if (
                    isinstance(pattern, ast.LitPat)
                    and isinstance(pattern.lit, ast.BoolLit)
                ):
                    covered.add(bool(pattern.lit.value))
            if covered != {True, False}:
                self.bag.add(
                    "E3012", node.span, type=type_to_str(subject_type)
                )
            return
        if isinstance(subject_type, NamedType):
            enum_sig = self._enum_sig(subject_type.name)
            if enum_sig is not None:
                covered_tags = {
                    pattern.tag
                    for pattern in patterns
                    if isinstance(pattern, ast.EnumPat)
                }
                needed = {variant.tag for variant in enum_sig.variants}
                if not needed.issubset(covered_tags):
                    self.bag.add(
                        "E3012", node.span, type=type_to_str(subject_type)
                    )
                return
        self.bag.add("E3012", node.span, type=type_to_str(subject_type))

    # -- patterns -------------------------------------------------------
    def _check_pattern(
        self,
        pattern: ast.Pattern,
        subject_type: Type,
        *,
        mutable: bool = False,
    ) -> None:
        if isinstance(pattern, ast.WildcardPat):
            return
        if isinstance(pattern, ast.BindingPat):
            if pattern.name != "_":
                self._declare_local(
                    pattern.name,
                    subject_type,
                    pattern.span,
                    "pattern",
                    mutable=mutable,
                )
            return
        if isinstance(pattern, ast.StructPat):
            self._check_struct_pattern(pattern, subject_type, mutable=mutable)
            return
        if isinstance(pattern, ast.LitPat):
            literal_type = self._check_expr(pattern.lit)
            if not (
                is_assignable(subject_type, literal_type)
                or is_assignable(literal_type, subject_type)
            ):
                self.bag.add(
                    "E3024",
                    pattern.span,
                    expected=type_to_str(subject_type),
                    found=type_to_str(literal_type),
                )
            return
        if isinstance(pattern, ast.RangePat):
            if isinstance(subject_type, ErrorType):
                return
            if subject_type != INT:
                self.bag.add(
                    "E3024",
                    pattern.span,
                    expected="Int",
                    found=type_to_str(subject_type),
                )
            return
        if isinstance(pattern, ast.NilPat):
            if isinstance(subject_type, ErrorType):
                return
            if not isinstance(subject_type, OptionalType):
                self.bag.add(
                    "E3024",
                    pattern.span,
                    expected=type_to_str(subject_type),
                    found="nil",
                )
            return
        if isinstance(pattern, ast.EnumPat):
            self._check_enum_pattern(pattern, subject_type, mutable=mutable)
            return
        if isinstance(pattern, ast.TuplePat):
            if isinstance(subject_type, ErrorType):
                for item in pattern.items:
                    self._check_pattern(item, ErrorType(), mutable=mutable)
                return
            if not isinstance(subject_type, TupleType) or len(
                subject_type.items
            ) != len(pattern.items):
                self.bag.add(
                    "E3024",
                    pattern.span,
                    expected=type_to_str(subject_type),
                    found="tuple pattern",
                )
                for item in pattern.items:
                    self._check_pattern(item, ErrorType(), mutable=mutable)
                return
            for item, item_type in zip(pattern.items, subject_type.items):
                self._check_pattern(item, item_type, mutable=mutable)
            return
        self.bag.add(
            "E3027", pattern.span, feature=f"pattern {type(pattern).__name__}"
        )

    def _struct_pattern_matches(self, spelling: str, qualified: str) -> bool:
        parts = spelling.split("::")
        name = parts[-1]
        qualifier = parts[:-1]
        if not qualifier:
            return name == short_name(qualified)
        module = self._resolve_module_prefix(qualifier)
        if module is not None:
            return qualify(module, name) == qualified
        return spelling == qualified

    def _check_struct_pattern(
        self,
        pattern: ast.StructPat,
        subject_type: Type,
        *,
        mutable: bool = False,
    ) -> None:
        if isinstance(subject_type, ErrorType):
            for field in pattern.fields:
                self._check_pattern(field.pattern, ErrorType(), mutable=mutable)
            return
        struct_sig: StructSig | None = None
        if isinstance(subject_type, NamedType):
            struct_sig = self._struct_sig(subject_type)
        if struct_sig is None or not self._struct_pattern_matches(
            pattern.type_name, subject_type.name
        ):
            self.bag.add(
                "E3024",
                pattern.span,
                expected=type_to_str(subject_type),
                found=f"`{pattern.type_name}` pattern",
            )
            for field in pattern.fields:
                self._check_pattern(field.pattern, ErrorType(), mutable=mutable)
            return
        mapping: dict[str, Type] = {}
        if len(struct_sig.type_params) == len(subject_type.args):
            mapping = dict(zip(struct_sig.type_params, subject_type.args))
        field_map = {name: (idx, ftype) for idx, (name, ftype) in enumerate(struct_sig.fields)}
        seen: set[str] = set()
        for field in pattern.fields:
            if field.name in seen:
                self.bag.add("E2011", field.span, field=field.name)
                self._check_pattern(field.pattern, ErrorType(), mutable=mutable)
                continue
            seen.add(field.name)
            entry = field_map.get(field.name)
            if entry is None:
                self.bag.add(
                    "E2009",
                    field.span,
                    field=field.name,
                    type=type_to_str(subject_type),
                )
                self._check_pattern(field.pattern, ErrorType(), mutable=mutable)
                continue
            index, field_type = entry
            field.field_index = index
            self._check_pattern(
                field.pattern,
                substitute(field_type, mapping),
                mutable=mutable,
            )

    def _check_enum_pattern(
        self,
        pattern: ast.EnumPat,
        subject_type: Type,
        *,
        mutable: bool = False,
    ) -> None:
        variant_name = pattern.name.rsplit("::", 1)[-1]
        enum_named: NamedType | None = None
        enum_sig: EnumSig | None = None
        if isinstance(subject_type, NamedType):
            candidate = self._enum_sig(subject_type.name)
            if candidate is not None:
                enum_named = subject_type
                enum_sig = candidate
        if enum_named is None or enum_sig is None:
            if isinstance(subject_type, ErrorType):
                pattern.tag = 0
                pattern.enum_type_name = ""
                for item in pattern.payload:
                    self._check_pattern(item, ErrorType(), mutable=mutable)
                return
            self.bag.add(
                "E3024",
                pattern.span,
                expected=type_to_str(subject_type),
                found=variant_name,
            )
            pattern.tag = 0
            pattern.enum_type_name = ""
            for item in pattern.payload:
                self._check_pattern(item, ErrorType(), mutable=mutable)
            return
        variant = enum_sig.variant_map().get(variant_name)
        if variant is None:
            self.bag.add(
                "E2012", pattern.span, name=variant_name
            )
            pattern.tag = 0
            pattern.enum_type_name = enum_named.name
            for item in pattern.payload:
                self._check_pattern(item, ErrorType(), mutable=mutable)
            return
        pattern.tag = variant.tag
        pattern.enum_type_name = enum_named.name
        mapping: dict[str, Type] = {}
        if len(enum_sig.type_params) == len(enum_named.args):
            mapping = dict(zip(enum_sig.type_params, enum_named.args))
        payload_types = tuple(
            substitute(item, mapping) for item in variant.payload
        )
        if len(pattern.payload) != len(payload_types):
            self.bag.add(
                "E3005",
                pattern.span,
                n=len(payload_types),
                found=len(pattern.payload),
            )
        for item, item_type in zip(
            pattern.payload, payload_types
        ):
            self._check_pattern(item, item_type, mutable=mutable)

    # -- loops ----------------------------------------------------------
    def _check_while(self, node: ast.WhileExpr) -> Type:
        condition = self._check_expr(node.cond, expected=BOOL)
        self._require_bool(condition, node.cond.span)
        self.loop_depth += 1
        self._check_block(node.body)
        self.loop_depth -= 1
        return self._annotate(node, VOID)

    def _check_do_while(self, node: ast.DoWhileExpr) -> Type:
        condition = self._check_expr(node.cond, expected=BOOL)
        self._require_bool(condition, node.cond.span)
        self.loop_depth += 1
        self._check_block(node.body)
        self.loop_depth -= 1
        return self._annotate(node, VOID)

    def _check_loop(self, node: ast.LoopExpr) -> Type:
        self.loop_depth += 1
        self._check_block(node.body)
        self.loop_depth -= 1
        return self._annotate(node, VOID)

    def _check_for(self, node: ast.ForExpr) -> Type:
        iterable_type = self._check_expr(node.iterable, allow_range=True)
        element_type: Type = ErrorType()
        iter_kind = "array"
        if isinstance(iterable_type, ArrayType):
            element_type = iterable_type.elem
            iter_kind = "array"
        elif iterable_type == STR:
            element_type = CHAR
            iter_kind = "str"
        elif isinstance(iterable_type, RangeType):
            element_type = INT
            iter_kind = "range"
        elif isinstance(iterable_type, ErrorType):
            element_type = ErrorType()
            iter_kind = "array"
        elif iterable_type == ANY:
            self.bag.add("E3003", node.iterable.span, op="for", type="Any")
            element_type = ErrorType()
        else:
            self.bag.add(
                "E3003",
                node.iterable.span,
                op="for",
                type=type_to_str(iterable_type),
            )
            element_type = ErrorType()
        node.iter_kind = iter_kind
        self._push_scope()
        if node.pattern is not None:
            self._check_pattern(
                node.pattern, element_type,
                mutable=getattr(node, "mutable", False),
            )
        elif node.name != "_":
            self._declare_local(
                node.name, element_type, node.span, "for",
                mutable=getattr(node, "mutable", False),
            )
        self.loop_depth += 1
        self._check_block(node.body)
        self.loop_depth -= 1
        self._pop_scope()
        return self._annotate(node, VOID)

    def _check_break(self, node: ast.BreakExpr) -> Type:
        if self.defer_depth > 0:
            self.bag.add("E2020", node.span, keyword="break")
        elif self.loop_depth == 0:
            self.bag.add("E2006", node.span)
        return self._annotate(node, VOID)

    def _check_continue(self, node: ast.ContinueExpr) -> Type:
        if self.defer_depth > 0:
            self.bag.add("E2020", node.span, keyword="continue")
        elif self.loop_depth == 0:
            self.bag.add("E2007", node.span)
        return self._annotate(node, VOID)

    def _check_return(self, node: ast.ReturnExpr) -> Type:
        if self.defer_depth > 0:
            self.bag.add("E2020", node.span, keyword="return")
        context = self.fn_ctx
        if context is None:
            self.bag.add("E2008", node.span)
            if node.value is not None:
                self._check_expr(node.value)
            return self._annotate(node, VOID)
        if node.value is None:
            if context.ret != VOID and not isinstance(context.ret, ErrorType):
                self.bag.add("E3026", node.span, expected=type_to_str(context.ret))
            return self._annotate(node, VOID)
        expected = context.ret if context.ret != VOID else None
        value_type = self._check_expr(node.value, expected=expected)
        if getattr(node.value, "borrow_owner_id", None) is not None:
            self.bag.add("E4004", node.value.span)
        if context.ret == VOID:
            if not isinstance(value_type, ErrorType):
                self.bag.add(
                    "E3015",
                    node.value.span,
                    expected="Void",
                    found=type_to_str(value_type),
                )
        elif not self._is_assignable(context.ret, value_type):
            self.bag.add(
                "E3015",
                node.value.span,
                expected=type_to_str(context.ret),
                found=type_to_str(value_type),
            )
        return self._annotate(node, VOID)

    # ------------------------------------------------------------------
    # Interface export
    # ------------------------------------------------------------------
    def _build_interface(self) -> Interface:
        interface = Interface(module=self.module_path)
        private_names: list[str] = []
        for name, decl in self.functions.items():
            if not getattr(decl, "exported", False):
                private_names.append(name)
        for name, decl in self.structs.items():
            if not getattr(decl, "exported", False):
                private_names.append(name)
        for name, decl in self.enums.items():
            if not getattr(decl, "exported", False):
                private_names.append(name)
        for name, decl in self.traits.items():
            if not getattr(decl, "exported", False):
                private_names.append(name)
        for name, decl in self.classes.items():
            if not getattr(decl, "exported", False):
                private_names.append(name)
        interface.private_names = tuple(private_names)
        for name, decl in self.functions.items():
            if not getattr(decl, "exported", False):
                continue
            signature = self._fn_sig(decl)
            interface.functions[name] = fn_sig(
                name,
                signature.params,
                signature.ret,
                decl.type_params,
                defaults=signature.defaults,
            )
        exported_structs = {
            name for name, decl in self.structs.items()
            if getattr(decl, "exported", False)
        }
        exported_enums = {
            name for name, decl in self.enums.items()
            if getattr(decl, "exported", False)
        }
        exported_traits = {
            name for name, decl in self.traits.items()
            if getattr(decl, "exported", False)
        }
        for name in exported_structs:
            signature = self.struct_sigs.get(qualify(self.module_path, name))
            if signature is not None:
                interface.structs[name] = signature
        for name in exported_enums:
            signature = self.enum_sigs.get(qualify(self.module_path, name))
            if signature is not None:
                interface.enums[name] = signature
        for name in exported_traits:
            signature = self.trait_sigs.get(qualify(self.module_path, name))
            if signature is not None:
                interface.traits[name] = signature
        for name, decl in self.classes.items():
            if not getattr(decl, "exported", False):
                continue
            signature = self.class_sigs.get(qualify(self.module_path, name))
            if signature is not None:
                interface.classes[name] = signature
        for impl in self.impls:
            if not impl.type_name:
                continue
            target_short = short_name(impl.type_name)
            target_exported = (
                target_short in exported_structs
                or target_short in exported_enums
            )
            trait_exported = (
                impl.trait_name is not None
                and short_name(impl.trait_name) in exported_traits
                and module_of(impl.trait_name) == self.module_path
            )
            if not (target_exported or trait_exported):
                continue
            methods: list[FnSig] = []
            for method_name, method_decl in impl.methods.items():
                signature = self._fn_sig(method_decl)
                methods.append(
                    FnSig(
                        name=method_name,
                        type_params=tuple(method_decl.type_params or ()),
                        params=tuple(signature.params),
                        ret=signature.ret,
                        is_method=signature.is_method,
                        receiver_type=signature.receiver_type,
                        trait_name=impl.trait_name,
                    )
                )
            interface.impls.append(
                ImplSig(
                    type_name=impl.type_name,
                    type_args=impl.type_args,
                    trait_name=impl.trait_name,
                    methods=tuple(methods),
                    type_params=impl.type_params,
                )
            )
        return interface


# ---------------------------------------------------------------------------
# Convenience entry point
# ---------------------------------------------------------------------------


def check_module(
    module: ast.Module,
    dep_interfaces: dict[str, Interface] | None,
    bag: DiagnosticBag,
    entry_function: str | None = None,
    compile_context: Any = None,
) -> Interface:
    """Check one module and return its exported interface.

    ``entry_function`` names the module's entry point (from
    ``head_define::entry``); it is never reported as unused.
    """
    checker = Checker(module, dep_interfaces, bag)
    checker.entry_function = entry_function
    checker.compile_context = compile_context
    start = len(bag.diagnostics)
    interface = checker.check()
    attrs = getattr(module, "inner_attributes", None)
    allowed = set(getattr(attrs, "allow", []) or [])
    if allowed:
        bag.diagnostics[start:] = [
            d for d in bag.diagnostics[start:]
            if getattr(d, "code", "") not in allowed
        ]
    return interface

"""Larkin bytecode: ISA constants, instruction encoding and serialisable units.

This module is the binding implementation of section 5 of
``docs/ARCHITECTURE.md``.  A compiled program is a list of
:class:`UnitObject` values (one per module); :func:`program_bundle` combines
them into the plain-dict bundle consumed by :class:`larkin.vm.VM` and embedded
in native zipapps.

Instruction encoding
--------------------
An instruction is a JSON array ``[op, ...args]``.  Jump operands are absolute
instruction indices inside the enclosing function.  Constants are
``{"t": kind, "v": value}`` mappings with ``kind`` one of ``int``, ``float``,
``str``, ``char``, ``bool``, ``fn`` or ``nil`` (the ``nil`` constant carries
no ``v``).  ``lines[i]`` is the 1-based ``[line, column]`` of instruction
``i``.

A ``fn`` constant holds the qualified name of a callable (``"module::name"``
or ``"builtin::name"``); the VM turns it into a first-class function value so
that ``CALL_VALUE`` can dispatch it.

Call targets are validated by :func:`program_bundle` / :func:`validate_bundle`:
every ``CALL`` name must resolve to a function defined somewhere in the
program or to a known builtin, and the argument count must match the callee's
parameter count.  Struct/enum layouts are carried in :class:`UnitObject` but
field indices are checked by the checker/codegen, not by the linker.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

from .span import Span

# ---------------------------------------------------------------------------
# Opcodes (ARCHITECTURE section 5)
# ---------------------------------------------------------------------------

OP_HALT = 0
OP_CONST = 1
OP_NIL = 2
OP_POP = 3
OP_DUP = 4
OP_SWAP = 5
OP_LOAD_LOCAL = 6
OP_STORE_LOCAL = 7
OP_MAKE_ARRAY = 8
OP_INDEX = 9
OP_INDEX_SET = 10
OP_SLICE = 11
OP_MAKE_TUPLE = 12
OP_TUPLE_GET = 13
OP_MAKE_STRUCT = 14
OP_FIELD_GET = 15
OP_FIELD_SET = 16
OP_MAKE_ENUM = 17
OP_ENUM_TAG = 18
OP_ENUM_GET = 19
OP_CALL = 20
OP_CALL_VALUE = 21
OP_RETURN = 22
OP_JUMP = 23
OP_JUMP_IF_FALSE = 24
OP_JUMP_IF_TRUE = 25
OP_ADD = 26
OP_SUB = 27
OP_MUL = 28
OP_DIV = 29
OP_MOD = 30
OP_POW = 31
OP_NEG = 32
OP_NOT = 33
OP_BITNOT = 34
OP_EQ = 35
OP_NE = 36
OP_LT = 37
OP_LE = 38
OP_GT = 39
OP_GE = 40
OP_BITAND = 41
OP_BITOR = 42
OP_BITXOR = 43
OP_SHL = 44
OP_SHR = 45
OP_CAST = 46
OP_UNWRAP = 47
OP_ITER_NEW = 48
OP_ITER_NEXT = 49
OP_MAKE_RANGE = 50
OP_JUMP_IF_NOT_NIL = 51
OP_GLOBAL_GET = 52
OP_GLOBAL_SET = 53
OP_LAZY_GET = 54
OP_RAISE = 55
OP_ERROR_KIND = 56
OP_ERROR_CODE = 57
OP_ERROR_FIELD = 58
OP_NEW_CLASS = 59
OP_CALL_METHOD = 60
OP_LADD = 61
OP_LSUB = 62
OP_LMUL = 63
OP_LDIV = 64
OP_LMOD = 65
OP_LPOW = 66
OP_LNEG = 67
OP_LBITAND = 68
OP_LBITOR = 69
OP_LBITXOR = 70
OP_LSHL = 71
OP_LSHR = 72
OP_LBITNOT = 73
OP_ADDR_LOCAL = 74
OP_ADDR_GLOBAL = 75
OP_LOAD_PTR = 76
OP_STORE_PTR = 77
OP_ADDR_FIELD = 78
OP_TYPE_IS = 79
OP_SAFE_CAST = 80
OP_MAKE_CLOSURE = 81
#: v0.2.5-PreRelease2 contract assertion; operand is a label string.
OP_ASSERT = 82

OPCODE_NAMES: dict[int, str] = {
    OP_HALT: "HALT",
    OP_CONST: "CONST",
    OP_NIL: "NIL",
    OP_POP: "POP",
    OP_DUP: "DUP",
    OP_SWAP: "SWAP",
    OP_LOAD_LOCAL: "LOAD_LOCAL",
    OP_STORE_LOCAL: "STORE_LOCAL",
    OP_MAKE_ARRAY: "MAKE_ARRAY",
    OP_INDEX: "INDEX",
    OP_INDEX_SET: "INDEX_SET",
    OP_SLICE: "SLICE",
    OP_MAKE_TUPLE: "MAKE_TUPLE",
    OP_TUPLE_GET: "TUPLE_GET",
    OP_MAKE_STRUCT: "MAKE_STRUCT",
    OP_FIELD_GET: "FIELD_GET",
    OP_FIELD_SET: "FIELD_SET",
    OP_MAKE_ENUM: "MAKE_ENUM",
    OP_ENUM_TAG: "ENUM_TAG",
    OP_ENUM_GET: "ENUM_GET",
    OP_CALL: "CALL",
    OP_CALL_VALUE: "CALL_VALUE",
    OP_RETURN: "RETURN",
    OP_JUMP: "JUMP",
    OP_JUMP_IF_FALSE: "JUMP_IF_FALSE",
    OP_JUMP_IF_TRUE: "JUMP_IF_TRUE",
    OP_ADD: "ADD",
    OP_SUB: "SUB",
    OP_MUL: "MUL",
    OP_DIV: "DIV",
    OP_MOD: "MOD",
    OP_POW: "POW",
    OP_NEG: "NEG",
    OP_NOT: "NOT",
    OP_BITNOT: "BITNOT",
    OP_EQ: "EQ",
    OP_NE: "NE",
    OP_LT: "LT",
    OP_LE: "LE",
    OP_GT: "GT",
    OP_GE: "GE",
    OP_BITAND: "BITAND",
    OP_BITOR: "BITOR",
    OP_BITXOR: "BITXOR",
    OP_SHL: "SHL",
    OP_SHR: "SHR",
    OP_CAST: "CAST",
    OP_UNWRAP: "UNWRAP",
    OP_ITER_NEW: "ITER_NEW",
    OP_ITER_NEXT: "ITER_NEXT",
    OP_MAKE_RANGE: "MAKE_RANGE",
    OP_JUMP_IF_NOT_NIL: "JUMP_IF_NOT_NIL",
    OP_GLOBAL_GET: "GLOBAL_GET",
    OP_GLOBAL_SET: "GLOBAL_SET",
    OP_LAZY_GET: "LAZY_GET",
    OP_RAISE: "RAISE",
    OP_ERROR_KIND: "ERROR_KIND",
    OP_ERROR_CODE: "ERROR_CODE",
    OP_ERROR_FIELD: "ERROR_FIELD",
    OP_NEW_CLASS: "NEW_CLASS",
    OP_CALL_METHOD: "CALL_METHOD",
    OP_LADD: "LADD",
    OP_LSUB: "LSUB",
    OP_LMUL: "LMUL",
    OP_LDIV: "LDIV",
    OP_LMOD: "LMOD",
    OP_LPOW: "LPOW",
    OP_LNEG: "LNEG",
    OP_LBITAND: "LBITAND",
    OP_LBITOR: "LBITOR",
    OP_LBITXOR: "LBITXOR",
    OP_LSHL: "LSHL",
    OP_LSHR: "LSHR",
    OP_LBITNOT: "LBITNOT",
    OP_ADDR_LOCAL: "ADDR_LOCAL",
    OP_ADDR_GLOBAL: "ADDR_GLOBAL",
    OP_LOAD_PTR: "LOAD_PTR",
    OP_STORE_PTR: "STORE_PTR",
    OP_ADDR_FIELD: "ADDR_FIELD",
    OP_TYPE_IS: "TYPE_IS",
    OP_SAFE_CAST: "SAFE_CAST",
    OP_MAKE_CLOSURE: "MAKE_CLOSURE",
    OP_ASSERT: "ASSERT",
}

#: Operand kinds per opcode, used by validation and the disassembler.
#:
#: ``u``      non-negative integer (generic count/index)
#: ``const``  index into ``function.consts``
#: ``local``  index into the frame's local slots
#: ``name``   non-empty string (type/function name)
#: ``call``   non-empty call target name (``mod::fn`` / ``builtin::x``)
#: ``target`` absolute instruction index inside the function
#: ``flags``  SLICE flags (bit0 has_start, bit1 has_end)
#: ``cast``   CAST kind, 0..5
#: ``tag``    enum variant tag (non-negative integer)
OPCODE_OPERANDS: dict[int, tuple[str, ...]] = {
    OP_HALT: (),
    OP_CONST: ("const",),
    OP_NIL: (),
    OP_POP: (),
    OP_DUP: (),
    OP_SWAP: (),
    OP_LOAD_LOCAL: ("local",),
    OP_STORE_LOCAL: ("local",),
    OP_MAKE_ARRAY: ("u",),
    OP_INDEX: (),
    OP_INDEX_SET: (),
    OP_SLICE: ("flags",),
    OP_MAKE_TUPLE: ("u",),
    OP_TUPLE_GET: ("u",),
    OP_MAKE_STRUCT: ("name", "u"),
    OP_FIELD_GET: ("u",),
    OP_FIELD_SET: ("u",),
    OP_MAKE_ENUM: ("name", "tag", "u"),
    OP_ENUM_TAG: (),
    OP_ENUM_GET: ("u",),
    OP_CALL: ("call", "u"),
    OP_CALL_VALUE: ("u",),
    OP_RETURN: (),
    OP_JUMP: ("target",),
    OP_JUMP_IF_FALSE: ("target",),
    OP_JUMP_IF_TRUE: ("target",),
    OP_ADD: (),
    OP_SUB: (),
    OP_MUL: (),
    OP_DIV: (),
    OP_MOD: (),
    OP_POW: (),
    OP_NEG: (),
    OP_NOT: (),
    OP_BITNOT: (),
    OP_EQ: (),
    OP_NE: (),
    OP_LT: (),
    OP_LE: (),
    OP_GT: (),
    OP_GE: (),
    OP_BITAND: (),
    OP_BITOR: (),
    OP_BITXOR: (),
    OP_SHL: (),
    OP_SHR: (),
    OP_CAST: ("cast",),
    OP_UNWRAP: (),
    OP_ITER_NEW: (),
    OP_ITER_NEXT: ("target",),
    OP_MAKE_RANGE: (),
    OP_JUMP_IF_NOT_NIL: ("target",),
    OP_GLOBAL_GET: ("call",),
    OP_GLOBAL_SET: ("call",),
    OP_LAZY_GET: ("call", "call"),
    OP_RAISE: (),
    OP_ERROR_KIND: (),
    OP_ERROR_CODE: (),
    OP_ERROR_FIELD: ("call",),
    OP_NEW_CLASS: ("name",),
    OP_CALL_METHOD: ("call", "u"),
    OP_LADD: (),
    OP_LSUB: (),
    OP_LMUL: (),
    OP_LDIV: (),
    OP_LMOD: (),
    OP_LPOW: (),
    OP_LNEG: (),
    OP_LBITAND: (),
    OP_LBITOR: (),
    OP_LBITXOR: (),
    OP_LSHL: (),
    OP_LSHR: (),
    OP_LBITNOT: (),
    OP_ADDR_LOCAL: ("local",),
    OP_ADDR_GLOBAL: ("call",),
    OP_LOAD_PTR: (),
    OP_STORE_PTR: (),
    OP_ADDR_FIELD: ("u",),
    OP_TYPE_IS: ("type",),
    OP_SAFE_CAST: ("type",),
    OP_MAKE_CLOSURE: ("call", "u"),
    OP_ASSERT: ("name",),
}

CAST_INT_TO_FLOAT = 0
CAST_FLOAT_TO_INT = 1
CAST_INT_TO_CHAR = 2
CAST_CHAR_TO_INT = 3
CAST_INT_TO_INT = 4
CAST_FLOAT_TO_FLOAT = 5

# ---------------------------------------------------------------------------
# Builtins
# ---------------------------------------------------------------------------

BUILTIN_PREFIX = "builtin::"

#: Short builtin names (``print``, ``println``, …).
BUILTIN_SHORT_NAMES: frozenset[str] = frozenset(
    {
        "print",
        "println",
        "eprintln",
        "input",
        "len",
        "push",
        "panic",
        "assert",
        "str",
        "int",
        "float",
        "CustomError",
        "CustomError",
        "__with_enter",
        "__with_exit",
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
        "_zip_entries",
        "_zip_has",
        "_zip_read",
        "_zip_read_b64",
        "_zip_write",
        "_zip_write_b64",
        "_zip_add_file",
        "_zip_extract",
    }
)

#: Fully qualified builtin names as they appear in bytecode (``builtin::print``).
BUILTIN_NAMES: frozenset[str] = frozenset(
    BUILTIN_PREFIX + name for name in BUILTIN_SHORT_NAMES
)

#: Accepted argument counts per short builtin name, inclusive.
BUILTIN_ARITIES: dict[str, tuple[int, int]] = {
    "print": (1, 1),
    # osdev: architecture-neutral bare-metal bootstrap hooks. The AOT
    # backend lowers these per target; the host VM mirrors them on stdout.
    "_osdev_boot": (0, 0),
    "_osdev_arch": (0, 0),
    "_osdev_halt": (0, 0),
    # osdev/<arch> component hooks: each AOT backend lowers these to the
    # real UART / MMU / exception-table / panic instructions for its ISA.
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
    "CustomError": (3, 3),
    "__with_enter": (1, 1),
    "__with_exit": (1, 1),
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

#: Bundle format version written by :func:`program_bundle`.
BUNDLE_FORMAT = 1

#: Fallback compiler version when the package does not expose ``__version__``.
DEFAULT_COMPILER_VERSION = "0.1.0"

CONST_KINDS: tuple[str, ...] = (
    "int",
    "long",
    "float",
    "str",
    "char",
    "bool",
    "fn",
    "nil",
)

#: Smallest/largest signed 64-bit integer (integer constants must fit).
MIN_I64 = -(1 << 63)
MAX_I64 = (1 << 63) - 1


class BytecodeError(ValueError):
    """Raised for malformed bytecode, units or program bundles."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    """``True`` for a real ``int``; ``bool`` is deliberately excluded."""
    return type(value) is int


def _as_count(value: Any, what: str) -> int:
    if type(value) is bool or not _is_int(value):
        raise BytecodeError(f"{what} must be an integer, got {type(value).__name__}")
    if value < 0:
        raise BytecodeError(f"{what} must be non-negative, got {value}")
    return value


def opcode_name(op: int) -> str:
    """Return the mnemonic for ``op``; raise :class:`BytecodeError` if unknown."""
    name = OPCODE_NAMES.get(op) if _is_int(op) else None
    if name is None:
        raise BytecodeError(f"unknown opcode {op!r}")
    return name


def instr(op: int, *args: Any) -> list[Any]:
    """Build one instruction list, checking the operand count."""
    name = opcode_name(op)
    expected = len(OPCODE_OPERANDS[op])
    if len(args) != expected:
        raise BytecodeError(
            f"{name} takes {expected} operand(s), got {len(args)}"
        )
    return [op, *args]


def builtin_call(name: str) -> str:
    """Normalise ``print`` / ``builtin::print`` to the qualified bytecode name."""
    if not isinstance(name, str):
        raise BytecodeError(f"builtin name must be a string, got {name!r}")
    if name in BUILTIN_NAMES:
        return name
    if name in BUILTIN_SHORT_NAMES:
        return BUILTIN_PREFIX + name
    raise BytecodeError(f"unknown builtin {name!r}")


def compiler_version() -> str:
    """Compiler version stamped into bundles (``larkin.__version__`` if any)."""
    try:
        from . import __version__  # type: ignore[attr-defined]
    except ImportError:
        return DEFAULT_COMPILER_VERSION
    return str(__version__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------


def _normalise_const(const: Any) -> dict[str, Any]:
    """Validate one constant and return an isolated, normalised copy."""
    if not isinstance(const, Mapping):
        raise BytecodeError(f"constant must be a mapping, got {const!r}")
    tag = const.get("t")
    if not isinstance(tag, str):
        raise BytecodeError(f"constant is missing its string 't' kind: {const!r}")
    tag = tag.lower()
    if tag not in CONST_KINDS:
        raise BytecodeError(
            f"unknown constant kind {tag!r}; expected one of {', '.join(CONST_KINDS)}"
        )
    if tag == "nil":
        value = const.get("v", None)
        if value is not None:
            raise BytecodeError("the nil constant does not carry a value")
        return {"t": "nil"}
    if "v" not in const:
        raise BytecodeError(f"constant {tag!r} is missing its 'v' value")
    value = const["v"]
    if tag == "int":
        if not _is_int(value):
            raise BytecodeError(f"int constant value must be int, got {type(value).__name__}")
        if not MIN_I64 <= value <= MAX_I64:
            raise BytecodeError(f"int constant {value} does not fit in a signed 64-bit integer")
        return {"t": "int", "v": value}
    if tag == "long":
        if isinstance(value, str):
            try:
                value = int(value, 10)
            except ValueError:
                raise BytecodeError(f"invalid long constant {value!r}") from None
        if not _is_int(value):
            raise BytecodeError(
                f"long constant value must be int or decimal string, got "
                f"{type(value).__name__}"
            )
        return {"t": "long", "v": str(value)}
    if tag == "float":
        if type(value) is bool or not isinstance(value, (int, float)):
            raise BytecodeError(
                f"float constant value must be a number, got {type(value).__name__}"
            )
        return {"t": "float", "v": float(value)}
    if tag == "str":
        if not isinstance(value, str):
            raise BytecodeError(f"str constant value must be str, got {type(value).__name__}")
        return {"t": "str", "v": value}
    if tag == "char":
        if not _is_int(value):
            raise BytecodeError(f"char constant value must be int, got {type(value).__name__}")
        if not 0 <= value <= 0x10FFFF:
            raise BytecodeError(f"char constant {value} is outside the Unicode range")
        return {"t": "char", "v": value}
    if tag == "bool":
        if type(value) is not bool:
            raise BytecodeError(f"bool constant value must be bool, got {type(value).__name__}")
        return {"t": "bool", "v": value}
    # tag == "fn"
    if not isinstance(value, str) or not value:
        raise BytecodeError("fn constant value must be a non-empty qualified name")
    return {"t": "fn", "v": value}


def make_const(value: Any, type_tag: str) -> dict[str, Any]:
    """Build a constant ``{"t": tag, "v": value}``.

    ``type_tag`` is one of ``int float str char bool fn nil``.  A ``char``
    value may also be a single-character string.  ``nil`` ignores ``value``.
    """
    if not isinstance(type_tag, str):
        raise BytecodeError(f"constant type tag must be a string, got {type_tag!r}")
    tag = type_tag.strip().lower()
    if tag == "nil":
        return _normalise_const({"t": "nil"})
    if tag == "char" and isinstance(value, str):
        if len(value) != 1:
            raise BytecodeError("char constant from a string needs exactly one character")
        value = ord(value)
    return _normalise_const({"t": tag, "v": value})


def make_const_from_value(value: Any) -> dict[str, Any]:
    """Build a constant by inferring its kind from a Python value.

    ``bool`` must be checked before ``int`` because ``bool`` subclasses
    ``int``; characters cannot be inferred (use :func:`make_const`).
    """
    return make_const(value, infer_const_kind(value))


def infer_const_kind(value: Any) -> str:
    """Infer the constant kind for a Python value (``Char`` cannot be inferred)."""
    if value is None:
        return "nil"
    if type(value) is bool:
        return "bool"
    if type(value) is int:
        return "int"
    if type(value) is float:
        return "float"
    if isinstance(value, str):
        return "str"
    raise BytecodeError(
        f"cannot infer a constant kind for {value!r}; use make_const(value, tag)"
    )


def const_kind(const: Any) -> str:
    """Validate ``const`` and return its normalised kind tag."""
    return _normalise_const(const)["t"]


def const_to_value(const: Any) -> Any:
    """Decode a constant to a plain Python value (``nil`` becomes ``None``)."""
    data = _normalise_const(const)
    tag = data["t"]
    if tag == "nil":
        return None
    value = data["v"]
    if tag == "long":
        if isinstance(value, str):
            try:
                value = int(value, 10)
            except ValueError:
                raise BytecodeError(f"invalid long constant {value!r}") from None
        if not _is_int(value):
            raise BytecodeError(
                f"long constant value must be int or decimal string, got "
                f"{type(value).__name__}"
            )
        return {"t": "long", "v": str(value)}
    if tag == "float":
        return float(value)
    return value


def _format_float(value: float) -> str:
    return repr(value)


def _char_literal(codepoint: int) -> str:
    char = chr(codepoint)
    if 0x20 <= codepoint < 0x7F and char not in ("'", "\\"):
        return "'" + char + "'"
    return f"'\\u{{{codepoint:x}}}'"


def format_const(const: Any) -> str:
    """Human-readable constant, used by :func:`disassemble`."""
    data = _normalise_const(const)
    tag = data["t"]
    if tag == "nil":
        return "nil"
    value = data["v"]
    if tag == "long":
        if isinstance(value, str):
            try:
                value = int(value, 10)
            except ValueError:
                raise BytecodeError(f"invalid long constant {value!r}") from None
        if not _is_int(value):
            raise BytecodeError(
                f"long constant value must be int or decimal string, got "
                f"{type(value).__name__}"
            )
        return {"t": "long", "v": str(value)}
    if tag == "float":
        return f"float {_format_float(float(value))}"
    if tag == "str":
        return "str " + json.dumps(value, ensure_ascii=False)
    if tag == "char":
        return f"char {int(value)} {_char_literal(int(value))}"
    if tag == "bool":
        return "bool " + ("true" if value else "false")
    if tag == "fn":
        return f"fn {value}"
    return f"int {value}"


# ---------------------------------------------------------------------------
# Function
# ---------------------------------------------------------------------------


@dataclass
class Function:
    """One compiled function.

    ``locals`` is the total number of frame slots *including* the parameters;
    a value smaller than ``params`` is raised to ``params`` so that
    light-weight construction from codegen never produces an invalid frame.
    """

    name: str
    file: str = ""
    params: int = 0
    locals: int = 0
    consts: list[dict[str, Any]] = field(default_factory=list)
    code: list[list[Any]] = field(default_factory=list)
    lines: list[list[int]] = field(default_factory=list)
    handlers: list[list[int]] = field(default_factory=list)
    local_names: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise BytecodeError("function name must be a non-empty string")
        if self.file is None:
            self.file = ""
        if not isinstance(self.file, str):
            raise BytecodeError(f"function {self.name!r}: file must be a string")
        self.params = _as_count(self.params, f"function {self.name!r}: params")
        self.locals = _as_count(self.locals, f"function {self.name!r}: locals")
        if self.locals < self.params:
            self.locals = self.params
        self.consts = self._normalise_consts()
        self.code = self._normalise_code()
        self.lines = self._normalise_lines()
        self.handlers = self._normalise_handlers()
        self.local_names = self._normalise_local_names()
        self._validate(strict=False)

    # -- normalisation -------------------------------------------------
    def _normalise_consts(self) -> list[dict[str, Any]]:
        if not isinstance(self.consts, (list, tuple)):
            raise BytecodeError(f"function {self.name!r}: consts must be a list")
        return [_normalise_const(const) for const in self.consts]

    def _normalise_code(self) -> list[list[Any]]:
        if not isinstance(self.code, (list, tuple)):
            raise BytecodeError(f"function {self.name!r}: code must be a list")
        instructions: list[list[Any]] = []
        for item in self.code:
            if isinstance(item, tuple):
                instructions.append(list(item))
            else:
                instructions.append(item)
        return instructions

    def _normalise_local_names(self) -> list[str]:
        if not self.local_names:
            return []
        if not isinstance(self.local_names, (list, tuple)):
            raise BytecodeError(
                f"function {self.name!r}: local_names must be a list"
            )
        return [str(name) for name in self.local_names]

    def _normalise_handlers(self) -> list[list[int]]:
        if not self.handlers:
            return []
        if not isinstance(self.handlers, (list, tuple)):
            raise BytecodeError(f"function {self.name!r}: handlers must be a list")
        result: list[list[int]] = []
        for entry in self.handlers:
            if not isinstance(entry, (list, tuple)) or len(entry) != 4:
                raise BytecodeError(
                    f"function {self.name!r}: handler entries must be "
                    "[start, end, target, depth]"
                )
            result.append([int(value) for value in entry])
        return result

    def _normalise_lines(self) -> list[list[int]]:
        if self.lines is None:
            return []
        if not isinstance(self.lines, (list, tuple)):
            raise BytecodeError(f"function {self.name!r}: lines must be a list")
        normalised: list[list[int]] = []
        for pair in self.lines:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                raise BytecodeError(
                    f"function {self.name!r}: each lines entry must be [line, col]"
                )
            line, col = pair
            if not _is_int(line) or not _is_int(col):
                raise BytecodeError(
                    f"function {self.name!r}: line and column must be integers"
                )
            normalised.append([line, col])
        return normalised

    # -- validation ----------------------------------------------------
    def validate(self) -> None:
        """Strict validation used by the linker and the VM."""
        self._validate(strict=True)

    def _validate(self, *, strict: bool) -> None:
        label = f"function {self.name!r}"
        if strict and not self.code:
            raise BytecodeError(f"{label}: code must contain at least one instruction")
        for index, instruction in enumerate(self.code):
            if not isinstance(instruction, list):
                raise BytecodeError(
                    f"{label}: instruction {index} must be a list, "
                    f"got {type(instruction).__name__}"
                )
            self._validate_instruction(index, instruction)
        if self.handlers:
            for start, end, target, depth in self.handlers:
                if not 0 <= start <= end <= len(self.code):
                    raise BytecodeError(
                        f"{label}: handler range {start}..{end} is invalid"
                    )
                if not 0 <= target < len(self.code):
                    raise BytecodeError(
                        f"{label}: handler target {target} is out of range"
                    )
                if depth < 0 or depth > self.locals:
                    raise BytecodeError(
                        f"{label}: handler depth {depth} is out of range"
                    )
        if self.lines:
            if len(self.lines) != len(self.code):
                raise BytecodeError(
                    f"{label}: lines has {len(self.lines)} entries for "
                    f"{len(self.code)} instructions"
                )
        elif strict and self.code:
            # Missing debug info is legal but unusual; do not fail on it.
            pass

    def _validate_instruction(self, index: int, instruction: list[Any]) -> None:
        label = f"function {self.name!r} instruction {index}"
        op = instruction[0] if instruction else None
        if not _is_int(op) or op not in OPCODE_NAMES:
            raise BytecodeError(f"{label}: unknown opcode {op!r}")
        operands = OPCODE_OPERANDS[op]
        if len(instruction) != 1 + len(operands):
            raise BytecodeError(
                f"{label}: {OPCODE_NAMES[op]} expects {len(operands)} operand(s), "
                f"got {len(instruction) - 1}"
            )
        for kind, value in zip(operands, instruction[1:]):
            self._validate_operand(label, kind, value, op)

    def _validate_operand(self, label: str, kind: str, value: Any, op: int) -> None:
        if kind in ("u", "const", "local", "target", "flags", "cast", "tag"):
            if not _is_int(value):
                raise BytecodeError(
                    f"{label}: operand {value!r} must be an integer"
                )
            if kind == "u" and value < 0:
                raise BytecodeError(f"{label}: operand must be non-negative, got {value}")
            if kind == "const" and not 0 <= value < len(self.consts):
                raise BytecodeError(
                    f"{label}: constant index {value} is out of range "
                    f"(function has {len(self.consts)} constants)"
                )
            if kind == "local" and not 0 <= value < self.locals:
                raise BytecodeError(
                    f"{label}: local slot {value} is out of range "
                    f"(function has {self.locals} slots)"
                )
            if kind == "target" and not 0 <= value < len(self.code):
                raise BytecodeError(
                    f"{label}: jump target {value} is outside the function "
                    f"(0..{len(self.code) - 1})"
                )
            if kind == "flags" and not 0 <= value <= 3:
                raise BytecodeError(f"{label}: SLICE flags must be 0..3, got {value}")
            if kind == "cast" and not 0 <= value <= 12:
                raise BytecodeError(f"{label}: CAST kind must be 0..12, got {value}")
            if kind == "tag" and value < 0:
                raise BytecodeError(f"{label}: enum tag must be non-negative, got {value}")
            return
        if kind in ("name", "call"):
            if not isinstance(value, str) or not value:
                raise BytecodeError(f"{label}: {kind} operand must be a non-empty string")
            return
        if kind == "type":
            if not isinstance(value, (str, list)):
                raise BytecodeError(
                    f"{label}: type operand must be a string or list descriptor"
                )
            return
        raise BytecodeError(f"{label}: internal error, unknown operand kind {kind!r}")

    # -- source locations ---------------------------------------------
    def span_at(self, index: int) -> Span:
        """Source span of instruction ``index`` (1:1 when debug info is absent)."""
        file = self.file or "<bytecode>"
        line = 1
        column = 1
        if 0 <= index < len(self.lines):
            line = self.lines[index][0] or 1
            column = self.lines[index][1] or 1
        return Span(file, line, column, line, column + 1, 0, 0)

    # -- serialisation -------------------------------------------------
    def to_json(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict."""
        return {
            "name": self.name,
            "file": self.file,
            "params": self.params,
            "locals": self.locals,
            "consts": [dict(const) for const in self.consts],
            "code": [list(instruction) for instruction in self.code],
            "lines": [list(pair) for pair in self.lines],
            "handlers": [list(entry) for entry in self.handlers],
            "local_names": list(self.local_names),
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "Function":
        """Rebuild a function from :meth:`to_json` output."""
        if not isinstance(data, Mapping):
            raise BytecodeError(f"function object must be a mapping, got {data!r}")
        if "name" not in data:
            raise BytecodeError("function object is missing 'name'")
        params = data.get("params", 0)
        return cls(
            name=data["name"],
            file=data.get("file", ""),
            params=params,
            locals=data.get("locals", params),
            consts=data.get("consts") or [],
            code=data.get("code") or [],
            lines=data.get("lines") or [],
            handlers=data.get("handlers") or [],
            local_names=data.get("local_names") or [],
        )


def make_function(
    name: str,
    file: str,
    params: int,
    consts: Iterable[Mapping[str, Any]],
    code: Iterable[Iterable[Any]],
    lines: Iterable[Iterable[int]],
    locals: int = 0,
    handlers: Iterable[Iterable[int]] = (),
    local_names: Iterable[str] = (),
) -> Function:
    """Convenience constructor used by codegen.

    ``locals`` is accepted as either the total slot count or ``0`` (meaning
    "just the parameters"); it is always raised to at least ``params``.
    """
    return Function(
        name=name,
        file=file,
        params=params,
        locals=locals,
        consts=list(consts),
        code=[list(instruction) for instruction in code],
        lines=[list(pair) for pair in lines],
        handlers=[list(entry) for entry in handlers],
        local_names=list(local_names),
    )


# ---------------------------------------------------------------------------
# Unit
# ---------------------------------------------------------------------------


def _normalise_structs(structs: Any) -> dict[str, list[str]]:
    if structs is None:
        return {}
    if not isinstance(structs, Mapping):
        raise BytecodeError("structs must be a mapping of qualified name -> field list")
    normalised: dict[str, list[str]] = {}
    for type_name, fields in structs.items():
        if not isinstance(type_name, str) or not type_name:
            raise BytecodeError("struct names must be non-empty strings")
        if not isinstance(fields, (list, tuple)):
            raise BytecodeError(f"struct {type_name!r}: fields must be a list")
        field_names: list[str] = []
        seen: set[str] = set()
        for field_name in fields:
            if not isinstance(field_name, str) or not field_name:
                raise BytecodeError(
                    f"struct {type_name!r}: field names must be non-empty strings"
                )
            if field_name in seen:
                raise BytecodeError(
                    f"struct {type_name!r}: duplicate field {field_name!r}"
                )
            seen.add(field_name)
            field_names.append(field_name)
        normalised[type_name] = field_names
    return normalised


def _normalise_enums(enums: Any) -> dict[str, dict[str, Any]]:
    if enums is None:
        return {}
    if not isinstance(enums, Mapping):
        raise BytecodeError("enums must be a mapping of qualified name -> variants")
    normalised: dict[str, dict[str, Any]] = {}
    for type_name, info in enums.items():
        if not isinstance(type_name, str) or not type_name:
            raise BytecodeError("enum names must be non-empty strings")
        if not isinstance(info, Mapping):
            raise BytecodeError(f"enum {type_name!r}: definition must be a mapping")
        variants = info.get("variants")
        if not isinstance(variants, Mapping):
            raise BytecodeError(
                f"enum {type_name!r}: expected {{\"variants\": {{...}}}}"
            )
        normalised_variants: dict[str, dict[str, int]] = {}
        used_tags: set[int] = set()
        for variant_name, variant in variants.items():
            if not isinstance(variant_name, str) or not variant_name:
                raise BytecodeError(f"enum {type_name!r}: variant names must be strings")
            if not isinstance(variant, Mapping):
                raise BytecodeError(
                    f"enum {type_name!r} variant {variant_name!r}: expected a mapping"
                )
            tag = variant.get("tag")
            payload = variant.get("payload", 0)
            if not _is_int(tag) or tag < 0:
                raise BytecodeError(
                    f"enum {type_name!r} variant {variant_name!r}: tag must be a "
                    "non-negative integer"
                )
            if tag in used_tags:
                raise BytecodeError(
                    f"enum {type_name!r}: duplicate tag {tag} "
                    f"(variant {variant_name!r})"
                )
            used_tags.add(tag)
            if not _is_int(payload) or payload < 0:
                raise BytecodeError(
                    f"enum {type_name!r} variant {variant_name!r}: payload must be "
                    "a non-negative integer field count"
                )
            normalised_variants[variant_name] = {"tag": tag, "payload": payload}
        normalised[type_name] = {"variants": normalised_variants}
    return normalised


def _normalise_classes(value: Any) -> dict[str, dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise BytecodeError("classes must be a mapping")
    result: dict[str, dict[str, Any]] = {}
    for name, layout in value.items():
        if not isinstance(name, str) or not name:
            raise BytecodeError("class names must be non-empty strings")
        if not isinstance(layout, Mapping):
            raise BytecodeError(f"class {name!r}: layout must be a mapping")
        base = layout.get("base")
        methods = layout.get("methods") or {}
        fields = layout.get("fields") or []
        if base is not None and not isinstance(base, str):
            raise BytecodeError(f"class {name!r}: base must be a string or null")
        if not isinstance(methods, Mapping):
            raise BytecodeError(f"class {name!r}: methods must be a mapping")
        if not isinstance(fields, list) or not all(
            isinstance(item, str) for item in fields
        ):
            raise BytecodeError(f"class {name!r}: fields must be a list of names")
        clean_methods: dict[str, str] = {}
        for method_name, target in methods.items():
            if not isinstance(method_name, str) or not isinstance(target, str):
                raise BytecodeError(f"class {name!r}: method names/targets must be strings")
            clean_methods[method_name] = target
        result[name] = {
            "base": base,
            "fields": list(fields),
            "methods": clean_methods,
        }
    return result


@dataclass
class UnitObject:
    """One compiled module (a unit of the incremental cache)."""

    module: str
    functions: list[Function] = field(default_factory=list)
    structs: dict[str, list[str]] = field(default_factory=dict)
    enums: dict[str, dict[str, Any]] = field(default_factory=dict)
    classes: dict[str, dict[str, Any]] = field(default_factory=dict)
    deps: list[str] = field(default_factory=list)
    interface_json: dict[str, Any] | None = None
    globals: list[dict[str, Any]] = field(default_factory=list)
    init_function: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.module, str) or not self.module:
            raise BytecodeError("unit object must have a non-empty module name")
        if not isinstance(self.functions, (list, tuple)):
            raise BytecodeError(f"unit {self.module!r}: functions must be a list")
        functions: list[Function] = []
        for function in self.functions:
            if isinstance(function, Function):
                functions.append(function)
            elif isinstance(function, Mapping):
                functions.append(Function.from_json(function))
            else:
                raise BytecodeError(
                    f"unit {self.module!r}: functions must contain Function objects"
                )
        self.functions = functions
        self.structs = _normalise_structs(self.structs)
        self.enums = _normalise_enums(self.enums)
        self.classes = _normalise_classes(self.classes)
        if self.deps is None:
            self.deps = []
        if not isinstance(self.deps, (list, tuple)):
            raise BytecodeError(f"unit {self.module!r}: deps must be a list")
        for dep in self.deps:
            if not isinstance(dep, str) or not dep:
                raise BytecodeError(
                    f"unit {self.module!r}: dependencies must be module names"
                )
        self.deps = list(self.deps)
        normalised_globals: list[dict[str, Any]] = []
        for entry in self.globals or []:
            if not isinstance(entry, Mapping):
                raise BytecodeError(
                    f"unit {self.module!r}: globals must be mappings"
                )
            name = entry.get("name")
            if not isinstance(name, str) or not name:
                raise BytecodeError(
                    f"unit {self.module!r}: global names must be non-empty"
                )
            normalised_globals.append(
                {
                    "name": name,
                    "mutable": bool(entry.get("mutable", False)),
                    "lazy": bool(entry.get("lazy", False)),
                    "thunk": entry.get("thunk"),
                }
            )
        self.globals = normalised_globals
        if self.init_function is not None and not isinstance(
            self.init_function, str
        ):
            raise BytecodeError(
                f"unit {self.module!r}: init_function must be a string"
            )
        if self.interface_json is None:
            pass
        elif not isinstance(self.interface_json, Mapping):
            raise BytecodeError(f"unit {self.module!r}: interface must be a mapping")
        else:
            self.interface_json = dict(self.interface_json)

    # -- lookup helpers ------------------------------------------------
    def get_function(self, name: str) -> Function | None:
        for function in self.functions:
            if function.name == name:
                return function
        return None

    def function_names(self) -> list[str]:
        return [function.name for function in self.functions]

    def struct_fields(self, type_name: str) -> list[str] | None:
        fields = self.structs.get(type_name)
        return list(fields) if fields is not None else None

    def enum_variant(self, type_name: str, variant_name: str) -> dict[str, int] | None:
        info = self.enums.get(type_name)
        if info is None:
            return None
        variant = info["variants"].get(variant_name)
        return dict(variant) if variant is not None else None

    # -- validation ----------------------------------------------------
    def validate(self) -> None:
        """Strictly validate every function in the unit."""
        for function in self.functions:
            function.validate()

    # -- serialisation -------------------------------------------------
    def to_json(self) -> dict[str, Any]:
        """Return a JSON-serialisable dict (cache-object shape)."""
        enums: dict[str, dict[str, Any]] = {}
        for type_name, info in self.enums.items():
            variants = {
                variant_name: {"tag": int(variant["tag"]), "payload": int(variant["payload"])}
                for variant_name, variant in info["variants"].items()
            }
            enums[type_name] = {"variants": variants}
        return {
            "module": self.module,
            "functions": [function.to_json() for function in self.functions],
            "structs": {name: list(fields) for name, fields in self.structs.items()},
            "enums": enums,
            "classes": {name: dict(layout) for name, layout in self.classes.items()},
            "deps": list(self.deps),
            "interface": self.interface_json,
            "globals": [dict(entry) for entry in self.globals],
            "init_function": self.init_function,
        }

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> "UnitObject":
        """Rebuild a unit from :meth:`to_json` output."""
        if not isinstance(data, Mapping):
            raise BytecodeError(f"unit object must be a mapping, got {data!r}")
        if "module" not in data:
            raise BytecodeError("unit object is missing 'module'")
        interface = data.get("interface", data.get("interface_json"))
        return cls(
            module=data["module"],
            functions=[
                function if isinstance(function, Function) else Function.from_json(function)
                for function in (data.get("functions") or [])
            ],
            structs=data.get("structs") or {},
            enums=data.get("enums") or {},
            classes=data.get("classes") or {},
            deps=list(data.get("deps") or []),
            interface_json=interface,
            globals=list(data.get("globals") or []),
            init_function=data.get("init_function"),
        )


# ---------------------------------------------------------------------------
# Program bundle
# ---------------------------------------------------------------------------


def _validate_call_targets(function: Function, functions: Mapping[str, Function]) -> None:
    for index, instruction in enumerate(function.code):
        if instruction[0] == OP_CALL:
            target, argc = instruction[1], instruction[2]
            where = f"function {function.name!r} instruction {index}"
            if target.startswith(BUILTIN_PREFIX):
                short = target[len(BUILTIN_PREFIX):]
                arity = BUILTIN_ARITIES.get(short)
                if arity is None:
                    raise BytecodeError(f"{where}: unknown builtin {target!r}")
                low, high = arity
                if not low <= argc <= high:
                    raise BytecodeError(
                        f"{where}: builtin {target!r} takes {low}..{high} argument(s), "
                        f"got {argc}"
                    )
            else:
                callee = functions.get(target)
                if callee is None:
                    raise BytecodeError(
                        f"{where}: call to unknown function {target!r}"
                    )
                if callee.params != argc:
                    raise BytecodeError(
                        f"{where}: function {target!r} takes {callee.params} "
                        f"argument(s), got {argc}"
                    )
        elif instruction[0] == OP_CONST:
            const = function.consts[instruction[1]]
            if const["t"] == "fn":
                target = const["v"]
                if target.startswith(BUILTIN_PREFIX):
                    if target not in BUILTIN_NAMES:
                        raise BytecodeError(
                            f"function {function.name!r}: fn constant references "
                            f"unknown builtin {target!r}"
                        )
                elif target not in functions:
                    raise BytecodeError(
                        f"function {function.name!r}: fn constant references "
                        f"unknown function {target!r}"
                    )


def validate_program(
    units: Sequence[UnitObject], entry: str
) -> dict[str, Function]:
    """Validate a whole program; return the qualified-name -> function map."""
    if not isinstance(entry, str) or not entry:
        raise BytecodeError("program entry module must be a non-empty string")
    modules: dict[str, UnitObject] = {}
    functions: dict[str, Function] = {}
    for unit in units:
        if not isinstance(unit, UnitObject):
            raise BytecodeError("program units must be UnitObject instances")
        unit.validate()
        if unit.module in modules:
            raise BytecodeError(f"duplicate module {unit.module!r} in program")
        modules[unit.module] = unit
        for function in unit.functions:
            if function.name in functions:
                raise BytecodeError(
                    f"duplicate function {function.name!r} in program"
                )
            functions[function.name] = function
    if entry not in modules:
        raise BytecodeError(f"entry module {entry!r} is not part of the program")
    for function in functions.values():
        _validate_call_targets(function, functions)
    return functions


def program_bundle(
    units: Sequence[UnitObject],
    entry: str,
    entry_function: str = "main",
    init_functions: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Combine compiled units into the serialisable program bundle.

    Result shape::

        {"format": 1, "compiler": "0.1.0", "entry": "main",
         "entry_function": "main", "modules": [<unit JSON>, ...]}

    Raises :class:`BytecodeError` when a call target cannot be resolved or an
    argument count does not match the callee.
    """
    unit_list = list(units)
    validate_program(unit_list, entry)
    return {
        "format": BUNDLE_FORMAT,
        "compiler": compiler_version(),
        "entry": entry,
        "entry_function": entry_function,
        "init_functions": list(init_functions or []),
        "globals": [
            dict(entry)
            for unit in unit_list
            for entry in unit.globals
        ],
        "modules": [unit.to_json() for unit in unit_list],
        "classes": {
            name: dict(layout)
            for unit in unit_list
            for name, layout in unit.classes.items()
        },
    }


def validate_bundle(bundle: Mapping[str, Any]) -> dict[str, Function]:
    """Validate a program bundle; return the qualified-name -> function map.

    Raises :class:`BytecodeError` with a precise message on any problem
    (cross-references, arities, jump targets, duplicate names, missing entry).
    """
    if not isinstance(bundle, Mapping):
        raise BytecodeError(f"program bundle must be a mapping, got {type(bundle).__name__}")
    if "format" in bundle and bundle["format"] != BUNDLE_FORMAT:
        raise BytecodeError(
            f"unsupported bundle format {bundle['format']!r}; "
            f"this compiler writes format {BUNDLE_FORMAT}"
        )
    entry = bundle.get("entry")
    if not isinstance(entry, str) or not entry:
        raise BytecodeError("program bundle is missing its 'entry' module name")
    modules = bundle.get("modules")
    if not isinstance(modules, (list, tuple)):
        raise BytecodeError("program bundle is missing its 'modules' list")
    units = [UnitObject.from_json(module) for module in modules]
    return validate_program(units, entry)


# ---------------------------------------------------------------------------
# Disassembler
# ---------------------------------------------------------------------------


def _format_instruction(instruction: list[Any], function: Function) -> str:
    op = instruction[0]
    name = opcode_name(op)
    operands = instruction[1:]
    kinds = OPCODE_OPERANDS[op]
    parts = [name]
    for kind, value in zip(kinds, operands):
        if kind == "const":
            parts.append(f"{value}  ; {format_const(function.consts[value])}")
        else:
            parts.append(str(value))
    return " ".join(parts)


def disassemble(function: Function) -> str:
    """Human-readable listing of ``function`` with constants inlined."""
    source = function.file or "<unknown>"
    out = [
        f"function {function.name} ({source}) "
        f"params={function.params} locals={function.locals}"
    ]
    if function.consts:
        out.append("  consts:")
        for index, const in enumerate(function.consts):
            out.append(f"    [{index}] {format_const(const)}")
    else:
        out.append("  consts: (none)")
    out.append("  code:")
    if not function.code:
        out.append("    (empty)")
        return "\n".join(out)
    width = len(str(len(function.code) - 1))
    for index, instruction in enumerate(function.code):
        text = _format_instruction(instruction, function)
        if index < len(function.lines):
            line, column = function.lines[index]
            text += f"  ; {source}:{line}:{column}"
        out.append(f"    {index:>{width}}  {text}")
    return "\n".join(out)


__all__ = [
    "BUNDLE_FORMAT",
    "BUILTIN_ARITIES",
    "BUILTIN_NAMES",
    "BUILTIN_PREFIX",
    "BUILTIN_SHORT_NAMES",
    "BytecodeError",
    "CAST_CHAR_TO_INT",
    "CAST_FLOAT_TO_FLOAT",
    "CAST_FLOAT_TO_INT",
    "CAST_INT_TO_CHAR",
    "CAST_INT_TO_FLOAT",
    "CAST_INT_TO_INT",
    "CONST_KINDS",
    "DEFAULT_COMPILER_VERSION",
    "Function",
    "MAX_I64",
    "MIN_I64",
    "OPCODE_NAMES",
    "OPCODE_OPERANDS",
    "UnitObject",
    "builtin_call",
    "compiler_version",
    "const_kind",
    "const_to_value",
    "disassemble",
    "format_const",
    "infer_const_kind",
    "instr",
    "make_const",
    "make_const_from_value",
    "make_function",
    "opcode_name",
    "program_bundle",
    "validate_bundle",
    "validate_program",
]

__all__ += [f"OP_{name}" for name in OPCODE_NAMES.values()]

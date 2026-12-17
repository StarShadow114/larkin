"""VirtualASM (``vas``): a small, self-contained virtual assembler and machine.

This module implements the engine described in ``VASM_SPEC.md`` (Larkin
0.2.4-PreRelease1).  It has no Larkin dependencies: the Larkin-facing
``vas::`` module and the ``_vas_*`` builtins are thin facades over the public
API defined here.

Instruction set
---------------
One instruction per line.  ``;`` and ``#`` start comments that run to the end
of the line.  Labels (``name:``) are case-sensitive and may sit on their own
line or before an instruction; mnemonics and register names (``r0``..``rN``)
are case-insensitive.  Immediates are decimal or ``0x`` hex with an optional
sign and must fit a signed 64-bit word.  Instruction addresses (labels, PC,
jump/call targets) are instruction indices ``0..size-1``; a label at the very
end of the program has address ``size`` and is legal (jumping there faults
with ``VASM205`` on the next step).

``PC`` is advanced to the next instruction before the current one executes,
so ``GET_PC`` observes the next PC and ``CALL`` pushes the next PC.

Errors
------
All engine errors are :class:`VasError` with ``.code``, ``.line`` and
``.message``; ``str(err)`` is always ``"line {line}: {message}"``.  Assembly
errors use the offending source line; runtime errors use the faulting
instruction's line; API calls with no instruction use the line of the current
(or last executed) instruction, or line 1 before any instruction.

Assembly (``VASM1xx``)
    ``VASM101`` syntax error (malformed line/label/mnemonic text)
    ``VASM102`` unknown mnemonic
    ``VASM103`` invalid operand (count, register, immediate, vector, form)
    ``VASM104`` undefined label
    ``VASM105`` duplicate label

Runtime (``VASM2xx``)
    ``VASM201`` stack overflow / stack underflow / invalid stack pointer
    ``VASM202`` division or modulo by zero
    ``VASM203`` invalid memory access (LOAD/STORE and memory API)
    ``VASM204`` step limit exceeded (``steps`` includes ``HALT`` itself)
    ``VASM205`` invalid instruction pointer / jump target / past end
    ``VASM206`` invalid register index (register API and instruction operands)
    ``VASM207`` invalid or unregistered interrupt vector
    ``VASM208`` reserved (never raised)
    ``VASM209`` no program loaded
    ``VASM210`` privilege violation (no privilege-trap handler registered)
    ``VASM211`` unknown Larkin symbol / ``CALL_LK`` callback failure
    ``VASM212`` pending interrupt queue overflow (more than 256 queued)

Machine model
-------------
Word-addressed memory (default 65536 cells) and registers (default 16) hold
signed 64-bit two's-complement integers that wrap on overflow.  The stack
grows downward from ``sp = memory_size`` and shares memory with data.  The
interrupt vector table occupies ``vector_table_base .. vector_table_base+255``
(default ``0x100``); a zero entry means "unregistered".  A new VM starts
privileged with interrupts disabled.

Decisions on points the specification leaves open
-------------------------------------------------
* Registers in source are accepted for indices ``0..65535``; whether an index
  exists is a machine property, checked when an instruction executes (or when
  the register API is called) and reported as ``VASM206``.
* ``VASM101`` covers structural problems (text that cannot begin a label or
  mnemonic, an invalid label name, junk glued to a mnemonic).  Operand
  problems — wrong count, bad register, immediate, vector or shape — are
  ``VASM103``.
* ``HLT`` is canonicalised to ``HALT``.  ``JZ`` and ``JEQ`` are distinct
  mnemonics with identical behaviour and are preserved verbatim.
* ``disassemble`` emits decimal immediates and synthetic labels ``L0``,
  ``L1``, ... assigned in ascending target-address order (including trailing
  labels for targets at ``size``); it never emits comments.
* An external interrupt is delivered only at an instruction boundary of a
  valid PC and before the step-limit check; delivery does not count as a step.
* A privilege trap (unprivileged privileged instruction with a handler) is
  delivered like an interrupt and does **not** count as an executed step;
  its return address is the instruction after the faulting one.
* Interrupt/trap frames require two free stack words; on overflow the stack
  pointer is left unchanged (``VASM201``).  A handler address that is out of
  range raises ``VASM205`` when it is about to be entered.
* ``CALL_LK``/``call_larkin``: only an exact Python ``int`` return value is
  written (wrapped to 64 bits) into ``r0``; ``bool`` and everything else is
  ignored.  ``CALL_LK`` converts any callback exception into ``VASM211``;
  ``call_larkin`` lets callback exceptions propagate unchanged.
* ``set_interrupt_handler`` validates the vector (``VASM207`` at the call) and
  writes the handler address (``0`` unregisters); the address is validated
  when it is about to be entered, where an out-of-range value raises
  ``VASM205`` at the faulting ``INT``/trap/boundary line.  ``VASM208`` is
  reserved and never raised.
* ``set_pc`` validates bounds (``VASM205``) and needs a loaded program
  (``VASM209``); ``set_sp`` validates ``0..memory_size`` (``VASM201``).
* Not thread-safe: one VM/Program is meant to be used from one thread at a
  time.  The per-thread default VM (:func:`thread_vm`) and the active-VM
  stack (:func:`activate`) are thread-local so separate threads do not share
  default state.
"""

from __future__ import annotations

import re
import threading
from collections import abc as _abc
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Tuple

__all__ = [
    "DEFAULT_MEMORY_SIZE",
    "DEFAULT_PRIVILEGE_VECTOR",
    "DEFAULT_REGISTER_COUNT",
    "DEFAULT_STEP_LIMIT",
    "DEFAULT_VECTOR_TABLE_BASE",
    "INTERRUPT_QUEUE_CAP",
    "MAX_WORD",
    "MIN_WORD",
    "Program",
    "StepResult",
    "VM",
    "VasError",
    "activate",
    "assemble",
    "current_active",
    "disassemble",
    "execute",
    "lookup_program",
    "pop_active",
    "push_active",
    "register_program",
    "reset_thread_vm",
    "set_thread_vm",
    "thread_vm",
]

# ---------------------------------------------------------------------------
# Word / machine constants
# ---------------------------------------------------------------------------

WORD_BITS = 64
_MASK64 = (1 << 64) - 1
_SIGN64 = 1 << 63
#: Smallest signed 64-bit integer.
MIN_WORD = -(1 << 63)
#: Largest signed 64-bit integer.
MAX_WORD = (1 << 63) - 1

DEFAULT_MEMORY_SIZE = 65536
DEFAULT_REGISTER_COUNT = 16
DEFAULT_STEP_LIMIT = 1_000_000
DEFAULT_VECTOR_TABLE_BASE = 0x100
DEFAULT_PRIVILEGE_VECTOR = 13

#: Number of words in the interrupt vector table.
VECTOR_COUNT = 256
#: Maximum number of externally queued interrupts.
INTERRUPT_QUEUE_CAP = 256

#: Largest register index the assembler accepts syntactically (r0..r65535).
_MAX_ASSEMBLY_REGISTER = 65535


def _wrap_word(value: int) -> int:
    """Wrap an integer to a signed 64-bit two's-complement word."""
    value &= _MASK64
    if value >= _SIGN64:
        value -= 1 << 64
    return value


# ---------------------------------------------------------------------------
# Errors and results
# ---------------------------------------------------------------------------


class VasError(Exception):
    """VirtualASM assembly or runtime error.

    Attributes:
        code: ``VASM1xx`` (assembly) or ``VASM2xx`` (runtime) code.
        line: 1-based source line the error is attributed to.
        message: Detail text *without* the ``"line N: "`` prefix.
        ``str(err)`` is always ``"line {line}: {message}"``.
    """

    def __init__(self, code: str, message: str, line: int) -> None:
        self.code = str(code)
        self.line = int(line)
        self.message = str(message)
        super().__init__(f"line {self.line}: {self.message}")

    def __str__(self) -> str:
        return f"line {self.line}: {self.message}"


@dataclass(frozen=True)
class StepResult:
    """Snapshot of the machine state after a step/resume/run."""

    halted: bool
    pc: int
    steps: int
    privileged: bool
    interrupts_enabled: bool


# ---------------------------------------------------------------------------
# Instruction tables
# ---------------------------------------------------------------------------

#: Operand kinds per canonical mnemonic:
#: ``reg`` register, ``imm`` signed 64-bit immediate, ``mem`` ``[rN]``,
#: ``label`` jump/call label, ``sym`` CALL_LK symbol name, ``vector`` 0..255.
_INSTRUCTION_FORMS: Dict[str, Tuple[str, ...]] = {
    "MOVI": ("reg", "imm"),
    "MOV": ("reg", "reg"),
    "ADD": ("reg", "reg", "reg"),
    "SUB": ("reg", "reg", "reg"),
    "MUL": ("reg", "reg", "reg"),
    "DIV": ("reg", "reg", "reg"),
    "MOD": ("reg", "reg", "reg"),
    "AND": ("reg", "reg", "reg"),
    "OR": ("reg", "reg", "reg"),
    "XOR": ("reg", "reg", "reg"),
    "NEG": ("reg", "reg"),
    "NOT": ("reg", "reg"),
    "CMP": ("reg", "reg"),
    "JMP": ("label",),
    "JZ": ("label",),
    "JEQ": ("label",),
    "JNZ": ("label",),
    "JGT": ("label",),
    "JLT": ("label",),
    "LOAD": ("reg", "mem"),
    "STORE": ("mem", "reg"),
    "PUSH": ("reg",),
    "POP": ("reg",),
    "CALL": ("label",),
    "RET": (),
    "SET_SP": ("imm",),
    "GET_SP": ("reg",),
    "SET_PC": ("imm",),
    "GET_PC": ("reg",),
    "PRIV_ON": (),
    "PRIV_OFF": (),
    "CALL_LK": ("sym",),
    "INT": ("vector",),
    "IRET": (),
    "EI": (),
    "DI": (),
    "HALT": (),
    "NOP": (),
}

#: Mnemonic aliases (upper-case) mapped to their canonical mnemonic.
_MNEMONIC_ALIASES: Dict[str, str] = {"HLT": "HALT"}

_BINARY_MNEMONICS = frozenset({"ADD", "SUB", "MUL", "DIV", "MOD", "AND", "OR", "XOR"})
_JUMP_MNEMONICS = frozenset({"JMP", "JZ", "JEQ", "JNZ", "JGT", "JLT", "CALL"})

#: Instructions that require privileged mode.
_PRIVILEGED_MNEMONICS = frozenset(
    {
        "SET_SP",
        "SET_PC",
        "PRIV_ON",
        "PRIV_OFF",
        "CALL_LK",
        "IRET",
        "EI",
        "DI",
        "HALT",
    }
)

#: Internal operand positions that hold register indices (``mem`` operands
#: store the register index directly).
_REGISTER_POSITIONS: Dict[str, Tuple[int, ...]] = {}
for _mnemonic, _kinds in _INSTRUCTION_FORMS.items():
    _REGISTER_POSITIONS[_mnemonic] = tuple(
        _index for _index, _kind in enumerate(_kinds) if _kind in ("reg", "mem")
    )

# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------

_LABEL_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_LABEL_PREFIX_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:")
_BAD_LABEL_PREFIX_RE = re.compile(r"^([^\s:]+)\s*:")
_MNEMONIC_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)")
_REGISTER_RE = re.compile(r"^[rR]([0-9]+)$")
_INT_RE = re.compile(r"^([+-]?)(0[xX][0-9a-fA-F]+|[0-9]+)$")
_MEM_OPERAND_RE = re.compile(r"^\[\s*([^\s\[\]]+)\s*\]$")


class _ParseIssue(Exception):
    """Internal carrier for a per-line assembly error."""

    def __init__(self, code: str, message: str, line: int) -> None:
        super().__init__(message)
        self.error = VasError(code, message, line)


def _strip_comment(line: str) -> str:
    cut = len(line)
    for marker in (";", "#"):
        position = line.find(marker)
        if position != -1 and position < cut:
            cut = position
    return line[:cut]


def _parse_int_text(text: str) -> Optional[int]:
    """Parse a decimal/``0x`` hex integer with optional sign; ``None`` on error."""
    match = _INT_RE.match(text)
    if match is None:
        return None
    sign = -1 if match.group(1) == "-" else 1
    body = match.group(2)
    if body[:2].lower() == "0x":
        value = int(body[2:], 16)
    else:
        value = int(body, 10)
    return sign * value


def _split_labels(text: str, line: int) -> Tuple[List[str], str]:
    """Peel leading ``name:`` labels; return (labels, remaining text)."""
    labels: List[str] = []
    rest = text.strip()
    while rest:
        match = _LABEL_PREFIX_RE.match(rest)
        if match is not None:
            labels.append(match.group(1))
            rest = rest[match.end():].lstrip()
            continue
        bad = _BAD_LABEL_PREFIX_RE.match(rest)
        if bad is not None:
            raise _ParseIssue(
                "VASM101", f"syntax error: invalid label name {bad.group(1)!r}", line
            )
        break
    return labels, rest


def _parse_register(text: str, line: int) -> int:
    match = _REGISTER_RE.match(text)
    if match is None:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: {text!r} is not a register (expected r0..rN)",
            line,
        )
    index = int(match.group(1), 10)
    if index > _MAX_ASSEMBLY_REGISTER:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: register index r{index} is out of range",
            line,
        )
    return index


def _parse_immediate(text: str, line: int) -> int:
    value = _parse_int_text(text)
    if value is None:
        raise _ParseIssue(
            "VASM103", f"invalid operand: {text!r} is not an immediate", line
        )
    if not MIN_WORD <= value <= MAX_WORD:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: immediate {text!r} is outside the signed 64-bit range",
            line,
        )
    return value


def _parse_vector(text: str, line: int) -> int:
    value = _parse_int_text(text)
    if value is None:
        raise _ParseIssue(
            "VASM103", f"invalid operand: {text!r} is not an interrupt vector", line
        )
    if not 0 <= value <= 255:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: interrupt vector {text!r} is outside 0..255",
            line,
        )
    return value


def _parse_label_operand(text: str, line: int) -> str:
    if not _LABEL_RE.match(text):
        raise _ParseIssue(
            "VASM103", f"invalid operand: expected a label, got {text!r}", line
        )
    return text


def _parse_symbol(text: str, line: int) -> str:
    if not _LABEL_RE.match(text):
        raise _ParseIssue(
            "VASM103", f"invalid operand: expected a symbol name, got {text!r}", line
        )
    return text


def _parse_memory_operand(text: str, line: int) -> int:
    match = _MEM_OPERAND_RE.match(text)
    if match is None:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: {text!r} is not a memory operand (expected [rN])",
            line,
        )
    inner = match.group(1)
    register_match = _REGISTER_RE.match(inner)
    if register_match is None:
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: {text!r} is not a memory operand (expected [rN])",
            line,
        )
    return _parse_register(inner, line)


_OPERAND_PARSERS: Dict[str, Callable[[str, int], Any]] = {
    "reg": _parse_register,
    "imm": _parse_immediate,
    "vector": _parse_vector,
    "label": _parse_label_operand,
    "sym": _parse_symbol,
    "mem": _parse_memory_operand,
}


def _parse_instruction(rest: str, line: int) -> Tuple[str, Tuple[Any, ...]]:
    """Parse ``[mnemonic] [operands]`` (labels/comments already removed)."""
    match = _MNEMONIC_RE.match(rest)
    if match is None:
        raise _ParseIssue(
            "VASM101",
            f"syntax error: expected a label or instruction, got {rest!r}",
            line,
        )
    word = match.group(1)
    tail = rest[match.end():]
    if tail and not tail[0].isspace():
        raise _ParseIssue(
            "VASM101",
            f"syntax error: unexpected text {tail!r} after mnemonic {word!r}",
            line,
        )
    mnemonic = word.upper()
    mnemonic = _MNEMONIC_ALIASES.get(mnemonic, mnemonic)
    kinds = _INSTRUCTION_FORMS.get(mnemonic)
    if kinds is None:
        raise _ParseIssue("VASM102", f"unknown mnemonic {word!r}", line)
    tail = tail.strip()
    if tail == "":
        operand_texts: List[str] = []
    else:
        operand_texts = [part.strip() for part in tail.split(",")]
    if len(operand_texts) != len(kinds):
        raise _ParseIssue(
            "VASM103",
            f"invalid operand: {mnemonic} expects {len(kinds)} operand(s), "
            f"got {len(operand_texts)}",
            line,
        )
    operands: List[Any] = []
    for kind, text in zip(kinds, operand_texts):
        parser = _OPERAND_PARSERS[kind]
        operands.append(parser(text, line))
    return mnemonic, tuple(operands)


class Program:
    """An immutable assembled program.

    Public surface: :attr:`size` (number of instructions) and :attr:`ops`
    (canonical mnemonic per instruction).  The internal instruction encoding
    is private to this module.
    """

    __slots__ = ("_instructions", "_lines")

    def __init__(
        self,
        instructions: List[Tuple[str, Tuple[Any, ...]]],
        lines: List[int],
    ) -> None:
        if len(instructions) != len(lines):
            raise ValueError("instruction/line table length mismatch")
        self._instructions = list(instructions)
        self._lines = list(lines)

    @property
    def size(self) -> int:
        """Number of instructions in the program."""
        return len(self._instructions)

    @property
    def ops(self) -> List[str]:
        """Readable canonical mnemonic per instruction (e.g. ``["HALT"]``)."""
        return [mnemonic for mnemonic, _ in self._instructions]

    def __len__(self) -> int:
        return len(self._instructions)

    def __repr__(self) -> str:
        return f"Program(size={self.size})"


def assemble(text: str) -> Program:
    """Assemble VirtualASM source text into a :class:`Program`.

    Two-pass: labels are collected while every line is parsed (pass 1), then
    label operands are resolved (pass 2).  Errors are raised as
    :class:`VasError` with the earliest offending line; a line with both a
    syntax error and an undefined label reports the syntax error.
    """
    if not isinstance(text, str):
        raise TypeError("assemble() expects source text as str")
    labels: Dict[str, Tuple[int, int]] = {}
    parsed: List[Tuple[int, str, Tuple[Any, ...], int]] = []
    errors: List[Tuple[int, int, VasError]] = []
    order = 0
    address = 0

    for index, raw_line in enumerate(text.splitlines()):
        line = index + 1
        try:
            stripped = _strip_comment(raw_line)
            if not stripped.strip():
                continue
            line_labels, rest = _split_labels(stripped, line)
            for name in line_labels:
                if name in labels:
                    errors.append(
                        (
                            line,
                            order,
                            VasError(
                                "VASM105",
                                f"duplicate label {name!r} "
                                f"(first defined on line {labels[name][1]})",
                                line,
                            ),
                        )
                    )
                    order += 1
                else:
                    labels[name] = (address, line)
            if not rest:
                continue
            mnemonic, operands = _parse_instruction(rest, line)
            parsed.append((line, mnemonic, operands, address))
            address += 1
        except _ParseIssue as issue:
            error = issue.error
            errors.append((error.line, order, error))
            order += 1

    instructions: List[Tuple[str, Tuple[Any, ...]]] = []
    lines: List[int] = []
    for line, mnemonic, operands, _addr in parsed:
        if mnemonic in _JUMP_MNEMONICS:
            name = operands[0]
            if name not in labels:
                errors.append(
                    (
                        line,
                        order,
                        VasError("VASM104", f"undefined label {name!r}", line),
                    )
                )
                order += 1
                instructions.append((mnemonic, (0,)))
            else:
                instructions.append((mnemonic, (labels[name][0],)))
        else:
            instructions.append((mnemonic, operands))
        lines.append(line)

    if errors:
        errors.sort(key=lambda item: (item[0], item[1]))
        raise errors[0][2]

    return Program(instructions, lines)


# ---------------------------------------------------------------------------
# Disassembler
# ---------------------------------------------------------------------------


def _format_instruction(
    mnemonic: str, operands: Tuple[Any, ...], labels: Mapping[int, str]
) -> str:
    if mnemonic == "MOVI":
        return f"MOVI r{operands[0]}, {operands[1]}"
    if mnemonic == "MOV":
        return f"MOV r{operands[0]}, r{operands[1]}"
    if mnemonic in _BINARY_MNEMONICS:
        return f"{mnemonic} r{operands[0]}, r{operands[1]}, r{operands[2]}"
    if mnemonic in ("NEG", "NOT"):
        return f"{mnemonic} r{operands[0]}, r{operands[1]}"
    if mnemonic == "CMP":
        return f"CMP r{operands[0]}, r{operands[1]}"
    if mnemonic in _JUMP_MNEMONICS:
        return f"{mnemonic} {labels[operands[0]]}"
    if mnemonic == "LOAD":
        return f"LOAD r{operands[0]}, [r{operands[1]}]"
    if mnemonic == "STORE":
        return f"STORE [r{operands[0]}], r{operands[1]}"
    if mnemonic == "PUSH":
        return f"PUSH r{operands[0]}"
    if mnemonic == "POP":
        return f"POP r{operands[0]}"
    if mnemonic in ("SET_SP", "SET_PC"):
        return f"{mnemonic} {operands[0]}"
    if mnemonic in ("GET_SP", "GET_PC"):
        return f"{mnemonic} r{operands[0]}"
    if mnemonic == "CALL_LK":
        return f"CALL_LK {operands[0]}"
    if mnemonic == "INT":
        return f"INT {operands[0]}"
    return mnemonic


def disassemble(program: Program) -> str:
    """Disassemble ``program`` into canonical, re-assemblable text.

    Jump/call targets get synthetic labels ``L0``, ``L1``, ... (ascending
    target address).  ``HLT`` is normalised to ``HALT``; no comments and no
    trailing newline are emitted.  ``disassemble(assemble(disassemble(p))) ==
    disassemble(p)`` always holds.
    """
    if not isinstance(program, Program):
        raise TypeError("disassemble() expects a Program")
    instructions = program._instructions
    targets = set()
    for mnemonic, operands in instructions:
        if mnemonic in _JUMP_MNEMONICS:
            targets.add(operands[0])
    label_for: Dict[int, str] = {
        address: f"L{index}" for index, address in enumerate(sorted(targets))
    }
    out: List[str] = []
    for address, (mnemonic, operands) in enumerate(instructions):
        label = label_for.get(address)
        if label is not None:
            out.append(label + ":")
        out.append(_format_instruction(mnemonic, operands, label_for))
    size = len(instructions)
    for address in sorted(target for target in targets if target >= size):
        out.append(label_for[address] + ":")
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Virtual machine
# ---------------------------------------------------------------------------


def _config_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    return value


def _api_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    return value


def _api_word(name: str, value: Any) -> int:
    if not isinstance(value, int):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    return _wrap_word(value)


class VM:
    """A VirtualASM machine.

    Configuration is supplied once at construction (invalid values raise
    ``ValueError``).  :meth:`load` resets all execution state; exported
    symbols are kept.  The machine is not thread-safe.
    """

    def __init__(
        self,
        *,
        memory_size: int = DEFAULT_MEMORY_SIZE,
        register_count: int = DEFAULT_REGISTER_COUNT,
        step_limit: int = DEFAULT_STEP_LIMIT,
        start_privileged: bool = True,
        vector_table_base: int = DEFAULT_VECTOR_TABLE_BASE,
        interrupts_enabled: bool = False,
        privilege_vector: int = DEFAULT_PRIVILEGE_VECTOR,
        symbols: Optional[Mapping[str, Callable[[], Any]]] = None,
    ) -> None:
        memory_size = _config_int("memory_size", memory_size)
        register_count = _config_int("register_count", register_count)
        step_limit = _config_int("step_limit", step_limit)
        vector_table_base = _config_int("vector_table_base", vector_table_base)
        privilege_vector = _config_int("privilege_vector", privilege_vector)
        if vector_table_base < 0:
            raise ValueError("vector_table_base must be non-negative")
        if memory_size < vector_table_base + VECTOR_COUNT:
            raise ValueError(
                "memory_size must be at least vector_table_base + 256 "
                f"({vector_table_base + VECTOR_COUNT}), got {memory_size}"
            )
        if register_count < 1:
            raise ValueError("register_count must be at least 1")
        if step_limit < 0:
            raise ValueError("step_limit must be non-negative")
        if not 0 <= privilege_vector <= 255:
            raise ValueError("privilege_vector must be in 0..255")
        if not isinstance(start_privileged, bool):
            raise ValueError("start_privileged must be a bool")
        if not isinstance(interrupts_enabled, bool):
            raise ValueError("interrupts_enabled must be a bool")
        if symbols is None:
            normalized_symbols: Dict[str, Callable[[], Any]] = {}
        else:
            if not isinstance(symbols, _abc.Mapping):
                raise ValueError("symbols must be a mapping of name -> callable")
            normalized_symbols = {}
            for name, fn in symbols.items():
                if not isinstance(name, str):
                    raise ValueError("symbol names must be strings")
                if not callable(fn):
                    raise ValueError(f"symbol {name!r} is not callable")
                normalized_symbols[name] = fn

        self._memory_size = memory_size
        self._register_count = register_count
        self._step_limit = step_limit
        self._start_privileged = start_privileged
        self._vector_table_base = vector_table_base
        self._initial_interrupts_enabled = interrupts_enabled
        self._privilege_vector = privilege_vector
        self._symbols = normalized_symbols
        self._program: Optional[Program] = None
        self._reset_machine_state()

    # -- readable state ------------------------------------------------
    @property
    def pc(self) -> int:
        """Program counter (next instruction index)."""
        return self._pc

    @property
    def sp(self) -> int:
        """Stack pointer (memory address, ``0..memory_size``)."""
        return self._sp

    @property
    def privileged(self) -> bool:
        """Whether the machine is in privileged mode."""
        return self._privileged

    @property
    def interrupts_enabled(self) -> bool:
        """Whether interrupts are enabled (IF flag)."""
        return self._interrupts_enabled

    @property
    def halted(self) -> bool:
        """Whether the machine has halted."""
        return self._halted

    @property
    def steps(self) -> int:
        """Number of instructions executed since :meth:`load`."""
        return self._steps

    @property
    def registers(self) -> List[int]:
        """The live register file (read-only by convention)."""
        return self._registers

    @property
    def memory(self) -> List[int]:
        """The live word-addressed memory (read-only by convention)."""
        return self._memory

    # -- configuration queries (used by the Larkin facade) -------------
    def memory_size(self) -> int:
        return self._memory_size

    def register_count(self) -> int:
        return self._register_count

    def step_limit(self) -> int:
        return self._step_limit

    # -- lifecycle -----------------------------------------------------
    def _reset_machine_state(self) -> None:
        self._pc = 0
        self._sp = self._memory_size
        self._registers = [0] * self._register_count
        self._memory = [0] * self._memory_size
        self._privileged = self._start_privileged
        self._interrupts_enabled = self._initial_interrupts_enabled
        self._halted = False
        self._steps = 0
        self._cmp_flag = 0
        self._pending: List[int] = []
        self._last_line: Optional[int] = None

    def load(self, program: Program) -> None:
        """Install ``program`` and reset execution state (exported symbols stay)."""
        if not isinstance(program, Program):
            raise TypeError("load() expects a Program")
        self._program = program
        self._reset_machine_state()

    def _current_line(self) -> int:
        """Line used for API errors: current pc's line, else last executed, else 1."""
        program = self._program
        if program is not None and 0 <= self._pc < program.size:
            return program._lines[self._pc]
        if self._last_line is not None:
            return self._last_line
        return 1

    def _result(self) -> StepResult:
        return StepResult(
            halted=self._halted,
            pc=self._pc,
            steps=self._steps,
            privileged=self._privileged,
            interrupts_enabled=self._interrupts_enabled,
        )

    # -- execution -----------------------------------------------------
    def step(self) -> StepResult:
        """Execute one instruction, or deliver a pending interrupt / trap.

        A halted VM returns its current result unchanged.  If a pending
        external interrupt is deliverable, it is delivered and the method
        returns immediately without executing an instruction or counting a
        step.  A privilege trap with a registered handler behaves the same
        way (the faulting instruction is not executed and does not count).
        """
        with activate(self):
            return self._step_impl()

    def resume(self) -> StepResult:
        """Run until the machine halts, returning the final state."""
        with activate(self):
            if self._program is None:
                raise VasError("VASM209", "no program loaded", self._current_line())
            while True:
                result = self.step()
                if result.halted:
                    return result

    def run(self, program: Optional[Program] = None) -> StepResult:
        """Load ``program`` (when given) and run until HALT."""
        with activate(self):
            if program is not None:
                self.load(program)
            if self._program is None:
                raise VasError("VASM209", "no program loaded", self._current_line())
            return self.resume()

    def _step_impl(self) -> StepResult:
        program = self._program
        if program is None:
            raise VasError("VASM209", "no program loaded", self._current_line())
        if self._halted:
            return self._result()
        size = program.size
        if not 0 <= self._pc < size:
            raise VasError(
                "VASM205",
                f"instruction pointer {self._pc} is outside the program (size {size})",
                self._current_line(),
            )
        line = program._lines[self._pc]

        # 1. External interrupt delivery happens at an instruction boundary.
        if self._pending and self._interrupts_enabled:
            vector = self._pending.pop(0)
            self._deliver_interrupt(vector, self._pc, line, self._privileged)
            return self._result()

        # 2. Step limit: counts executed instructions, including HALT.
        if self._steps >= self._step_limit:
            raise VasError(
                "VASM204",
                f"step limit exceeded ({self._step_limit} steps)",
                line,
            )

        mnemonic, operands = program._instructions[self._pc]

        # 3. Privilege check (trap to the privilege vector when registered).
        if mnemonic in _PRIVILEGED_MNEMONICS and not self._privileged:
            handler = self._memory[self._vector_table_base + self._privilege_vector]
            if handler == 0:
                raise VasError(
                    "VASM210",
                    f"privilege violation: {mnemonic} requires privileged mode",
                    line,
                )
            self._enter_handler(handler, self._pc + 1, line, previous_privileged=False)
            return self._result()

        # 4. Register indices must exist in this machine.
        for position in _REGISTER_POSITIONS[mnemonic]:
            index = operands[position]
            if not 0 <= index < self._register_count:
                raise VasError(
                    "VASM206",
                    f"invalid register index {index} "
                    f"(valid 0..{self._register_count - 1})",
                    line,
                )

        # 5. Execute: PC advances before the instruction's side effects.
        self._steps += 1
        self._last_line = line
        self._pc += 1
        self._execute_instruction(mnemonic, operands, line)
        return self._result()

    # -- interrupt/trap machinery --------------------------------------
    def _enter_handler(
        self,
        handler: int,
        return_pc: int,
        line: int,
        previous_privileged: bool,
    ) -> None:
        """Push return_pc then flags and enter ``handler`` (privileged, IF=0)."""
        program = self._program
        size = program.size if program is not None else 0
        if not 0 <= handler < size:
            raise VasError(
                "VASM205",
                f"handler address {handler} is outside the program (size {size})",
                line,
            )
        if self._sp < 2:
            raise VasError(
                "VASM201", "stack overflow while pushing interrupt frame", line
            )
        flags = (1 if previous_privileged else 0) | (
            2 if self._interrupts_enabled else 0
        )
        self._sp -= 1
        self._memory[self._sp] = return_pc
        self._sp -= 1
        self._memory[self._sp] = flags
        self._pc = handler
        self._privileged = True
        self._interrupts_enabled = False

    def _deliver_interrupt(
        self, vector: int, return_pc: int, line: int, previous_privileged: bool
    ) -> None:
        if not 0 <= vector <= 255:
            raise VasError(
                "VASM207", f"invalid interrupt vector {vector} (valid 0..255)", line
            )
        handler = self._memory[self._vector_table_base + vector]
        if handler == 0:
            raise VasError("VASM207", f"unregistered interrupt vector {vector}", line)
        self._enter_handler(handler, return_pc, line, previous_privileged)

    # -- instruction execution -----------------------------------------
    def _execute_instruction(
        self, mnemonic: str, operands: Tuple[Any, ...], line: int
    ) -> None:
        regs = self._registers
        memory = self._memory
        memory_size = self._memory_size

        if mnemonic == "MOVI":
            regs[operands[0]] = _wrap_word(operands[1])
        elif mnemonic == "MOV":
            regs[operands[0]] = regs[operands[1]]
        elif mnemonic in _BINARY_MNEMONICS:
            destination, left_index, right_index = operands
            left = regs[left_index]
            right = regs[right_index]
            if mnemonic == "ADD":
                result = _wrap_word(left + right)
            elif mnemonic == "SUB":
                result = _wrap_word(left - right)
            elif mnemonic == "MUL":
                result = _wrap_word(left * right)
            elif mnemonic == "DIV":
                if right == 0:
                    raise VasError("VASM202", "division by zero", line)
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                result = _wrap_word(quotient)
            elif mnemonic == "MOD":
                if right == 0:
                    raise VasError("VASM202", "modulo by zero", line)
                quotient = abs(left) // abs(right)
                if (left < 0) != (right < 0):
                    quotient = -quotient
                result = _wrap_word(left - right * quotient)
            elif mnemonic == "AND":
                result = _wrap_word(left & right)
            elif mnemonic == "OR":
                result = _wrap_word(left | right)
            else:  # XOR
                result = _wrap_word(left ^ right)
            regs[destination] = result
        elif mnemonic == "NEG":
            regs[operands[0]] = _wrap_word(-regs[operands[1]])
        elif mnemonic == "NOT":
            regs[operands[0]] = _wrap_word(~regs[operands[1]])
        elif mnemonic == "CMP":
            left = regs[operands[0]]
            right = regs[operands[1]]
            self._cmp_flag = (left > right) - (left < right)
        elif mnemonic == "JMP":
            self._pc = operands[0]
        elif mnemonic in ("JZ", "JEQ"):
            if self._cmp_flag == 0:
                self._pc = operands[0]
        elif mnemonic == "JNZ":
            if self._cmp_flag != 0:
                self._pc = operands[0]
        elif mnemonic == "JGT":
            if self._cmp_flag > 0:
                self._pc = operands[0]
        elif mnemonic == "JLT":
            if self._cmp_flag < 0:
                self._pc = operands[0]
        elif mnemonic == "LOAD":
            address = regs[operands[1]]
            if not 0 <= address < memory_size:
                raise VasError(
                    "VASM203",
                    f"memory read out of bounds at address {address} "
                    f"(valid 0..{memory_size - 1})",
                    line,
                )
            regs[operands[0]] = memory[address]
        elif mnemonic == "STORE":
            address = regs[operands[0]]
            value = regs[operands[1]]
            if not 0 <= address < memory_size:
                raise VasError(
                    "VASM203",
                    f"memory write out of bounds at address {address} "
                    f"(valid 0..{memory_size - 1})",
                    line,
                )
            memory[address] = value
        elif mnemonic == "PUSH":
            if self._sp <= 0:
                raise VasError("VASM201", "stack overflow", line)
            self._sp -= 1
            memory[self._sp] = regs[operands[0]]
        elif mnemonic == "POP":
            if self._sp >= memory_size:
                raise VasError("VASM201", "stack underflow", line)
            value = memory[self._sp]
            self._sp += 1
            regs[operands[0]] = value
        elif mnemonic == "CALL":
            if self._sp <= 0:
                raise VasError("VASM201", "stack overflow", line)
            self._sp -= 1
            memory[self._sp] = self._pc  # next instruction
            self._pc = operands[0]
        elif mnemonic == "RET":
            if self._sp >= memory_size:
                raise VasError("VASM201", "stack underflow", line)
            return_address = memory[self._sp]
            if not 0 <= return_address < self._program.size:
                raise VasError(
                    "VASM205",
                    f"return address {return_address} is outside the program "
                    f"(size {self._program.size})",
                    line,
                )
            self._sp += 1
            self._pc = return_address
        elif mnemonic == "SET_SP":
            address = operands[0]
            if not 0 <= address <= memory_size:
                raise VasError(
                    "VASM201",
                    f"invalid stack pointer {address} (valid 0..{memory_size})",
                    line,
                )
            self._sp = address
        elif mnemonic == "GET_SP":
            regs[operands[0]] = self._sp
        elif mnemonic == "SET_PC":
            address = operands[0]
            if not 0 <= address < self._program.size:
                raise VasError(
                    "VASM205",
                    f"instruction pointer {address} is outside the program "
                    f"(size {self._program.size})",
                    line,
                )
            self._pc = address
        elif mnemonic == "GET_PC":
            regs[operands[0]] = self._pc
        elif mnemonic == "PRIV_ON":
            self._privileged = True
        elif mnemonic == "PRIV_OFF":
            self._privileged = False
        elif mnemonic == "CALL_LK":
            self._call_larkin_instruction(operands[0], line)
        elif mnemonic == "INT":
            self._deliver_interrupt(operands[0], self._pc, line, self._privileged)
        elif mnemonic == "IRET":
            if self._sp + 2 > memory_size:
                raise VasError("VASM201", "stack underflow", line)
            flags = memory[self._sp]
            return_address = memory[self._sp + 1]
            if not 0 <= return_address < self._program.size:
                raise VasError(
                    "VASM205",
                    f"return address {return_address} is outside the program "
                    f"(size {self._program.size})",
                    line,
                )
            self._sp += 2
            self._pc = return_address
            self._privileged = bool(flags & 1)
            self._interrupts_enabled = bool(flags & 2)
        elif mnemonic == "EI":
            self._interrupts_enabled = True
        elif mnemonic == "DI":
            self._interrupts_enabled = False
        elif mnemonic == "HALT":
            self._halted = True
        elif mnemonic == "NOP":
            pass
        else:  # pragma: no cover - the assembler rejects unknown mnemonics
            raise ValueError(f"internal error: unknown mnemonic {mnemonic!r}")

    def _call_larkin_instruction(self, name: str, line: int) -> None:
        fn = self._symbols.get(name)
        if fn is None:
            raise VasError("VASM211", f"unknown Larkin symbol {name!r}", line)
        try:
            result = fn()
        except Exception as exc:  # callback failure -> VASM211
            raise VasError(
                "VASM211", f"CALL_LK callback {name!r} failed: {exc}", line
            ) from exc
        if type(result) is int:
            self._registers[0] = _wrap_word(result)

    # -- exports -------------------------------------------------------
    def export(self, name: str, fn: Callable[[], Any]) -> None:
        """Register a Python callable as a Larkin symbol callable by CALL_LK."""
        if not isinstance(name, str):
            raise ValueError("export() expects a symbol name string")
        if not callable(fn):
            raise ValueError("export() expects a callable")
        self._symbols[name] = fn

    def call_larkin(self, name: str) -> Any:
        """Invoke a registered symbol directly and return its result.

        A missing symbol raises ``VASM211``; exceptions raised by the callback
        propagate unchanged.
        """
        if not isinstance(name, str):
            raise ValueError("call_larkin() expects a symbol name string")
        fn = self._symbols.get(name)
        if fn is None:
            raise VasError(
                "VASM211", f"unknown Larkin symbol {name!r}", self._current_line()
            )
        return fn()

    # -- API primitives ------------------------------------------------
    def set_sp(self, addr: int) -> None:
        """Set the stack pointer (must be in ``0..memory_size``)."""
        addr = _api_int("addr", addr)
        if not 0 <= addr <= self._memory_size:
            raise VasError(
                "VASM201",
                f"invalid stack pointer {addr} (valid 0..{self._memory_size})",
                self._current_line(),
            )
        self._sp = addr

    def get_sp(self) -> int:
        """Return the stack pointer."""
        return self._sp

    def set_pc(self, addr: int) -> None:
        """Set the program counter (must address a loaded instruction)."""
        addr = _api_int("addr", addr)
        if self._program is None:
            raise VasError("VASM209", "no program loaded", self._current_line())
        if not 0 <= addr < self._program.size:
            raise VasError(
                "VASM205",
                f"instruction pointer {addr} is outside the program "
                f"(size {self._program.size})",
                self._current_line(),
            )
        self._pc = addr

    def get_pc(self) -> int:
        """Return the program counter."""
        return self._pc

    def set_privileged(self, flag: bool) -> None:
        """Switch privileged mode (API bypasses the privilege check)."""
        if not isinstance(flag, bool):
            raise ValueError("flag must be a bool")
        self._privileged = flag

    def is_privileged(self) -> bool:
        """Return whether the machine is privileged."""
        return self._privileged

    def halt(self) -> None:
        """Halt the machine (the PC is left where it is)."""
        self._halted = True

    def mem_read(self, addr: int) -> int:
        """Read one memory word; out of range raises ``VASM203``."""
        addr = _api_int("addr", addr)
        if not 0 <= addr < self._memory_size:
            raise VasError(
                "VASM203",
                f"memory read out of bounds at address {addr} "
                f"(valid 0..{self._memory_size - 1})",
                self._current_line(),
            )
        return self._memory[addr]

    def mem_write(self, addr: int, value: int) -> None:
        """Write one memory word (value wrapped to 64 bits); out-of-range ``VASM203``."""
        addr = _api_int("addr", addr)
        word = _api_word("value", value)
        if not 0 <= addr < self._memory_size:
            raise VasError(
                "VASM203",
                f"memory write out of bounds at address {addr} "
                f"(valid 0..{self._memory_size - 1})",
                self._current_line(),
            )
        self._memory[addr] = word

    def reg_read(self, index: int) -> int:
        """Read one register; invalid index raises ``VASM206``."""
        index = _api_int("index", index)
        self._check_register(index, self._current_line())
        return self._registers[index]

    def reg_write(self, index: int, value: int) -> None:
        """Write one register (value wrapped to 64 bits); invalid index ``VASM206``."""
        index = _api_int("index", index)
        word = _api_word("value", value)
        self._check_register(index, self._current_line())
        self._registers[index] = word

    def _check_register(self, index: int, line: int) -> None:
        if not 0 <= index < self._register_count:
            raise VasError(
                "VASM206",
                f"invalid register index {index} "
                f"(valid 0..{self._register_count - 1})",
                line,
            )

    def inject_interrupt(self, vector: int) -> None:
        """Queue an external interrupt for delivery when IF is set (FIFO)."""
        vector = _api_int("vector", vector)
        line = self._current_line()
        if not 0 <= vector <= 255:
            raise VasError(
                "VASM207", f"invalid interrupt vector {vector} (valid 0..255)", line
            )
        if len(self._pending) >= INTERRUPT_QUEUE_CAP:
            raise VasError(
                "VASM212",
                f"interrupt queue is full ({INTERRUPT_QUEUE_CAP} pending)",
                line,
            )
        self._pending.append(vector)

    def set_interrupt_handler(self, vector: int, address: int) -> None:
        """Write ``address`` into the vector table for ``vector`` (0 unregisters).

        Only the vector is validated here (``VASM207``).  The handler address
        is checked when the handler is entered: an address outside the loaded
        program raises ``VASM205`` at the ``INT``/trap/delivery line.
        """
        vector = _api_int("vector", vector)
        address = _api_int("address", address)
        line = self._current_line()
        if not 0 <= vector <= 255:
            raise VasError(
                "VASM207", f"invalid interrupt vector {vector} (valid 0..255)", line
            )
        self._memory[self._vector_table_base + vector] = _wrap_word(address)


# ---------------------------------------------------------------------------
# Module-level convenience API
# ---------------------------------------------------------------------------


def execute(text: str, **vm_kwargs: Any) -> StepResult:
    """Assemble ``text``, run it on a fresh VM with ``vm_kwargs``, return its state."""
    program = assemble(text)
    vm = VM(**vm_kwargs)
    return vm.run(program)


# -- per-thread default VM --------------------------------------------------

_thread_state = threading.local()


def thread_vm() -> VM:
    """Return the calling thread's default VM, creating it lazily."""
    vm = getattr(_thread_state, "vm", None)
    if vm is None:
        vm = VM()
        _thread_state.vm = vm
    return vm


def set_thread_vm(vm: VM) -> None:
    """Replace the calling thread's default VM (e.g. after ``configure``)."""
    if not isinstance(vm, VM):
        raise TypeError("set_thread_vm() expects a VM")
    _thread_state.vm = vm


def reset_thread_vm() -> None:
    """Forget the calling thread's default VM; the next call creates a fresh one."""
    _thread_state.vm = None


# -- active-VM stack (used by CALL_LK callbacks such as vas::halt) ----------

_active_state = threading.local()


def _active_stack() -> List[VM]:
    stack = getattr(_active_state, "stack", None)
    if stack is None:
        stack = []
        _active_state.stack = stack
    return stack


def push_active(vm: VM) -> None:
    """Push ``vm`` as the calling thread's active VM."""
    if not isinstance(vm, VM):
        raise TypeError("push_active() expects a VM")
    _active_stack().append(vm)


def pop_active() -> Optional[VM]:
    """Pop and return the active VM, or ``None`` when the stack is empty."""
    stack = _active_stack()
    if not stack:
        return None
    return stack.pop()


def current_active() -> Optional[VM]:
    """Return the calling thread's active VM, or ``None`` when none is active."""
    stack = _active_stack()
    return stack[-1] if stack else None


@contextmanager
def activate(vm: VM) -> Iterator[VM]:
    """Context manager making ``vm`` the active VM for the duration of the block."""
    push_active(vm)
    try:
        yield vm
    finally:
        pop_active()


# -- Program handle registry (for the Larkin builtins) ----------------------

_program_lock = threading.Lock()
_program_registry: Dict[int, Program] = {}
_next_program_handle = 0


def register_program(program: Program) -> int:
    """Store ``program`` and return a unique, increasing integer handle."""
    if not isinstance(program, Program):
        raise TypeError("register_program() expects a Program")
    global _next_program_handle
    with _program_lock:
        _next_program_handle += 1
        handle = _next_program_handle
        _program_registry[handle] = program
        return handle


def lookup_program(handle: int) -> Program:
    """Return the program registered under ``handle`` (``KeyError`` if missing)."""
    with _program_lock:
        try:
            return _program_registry[handle]
        except KeyError:
            raise KeyError(f"unknown program handle {handle!r}") from None

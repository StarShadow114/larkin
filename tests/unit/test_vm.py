"""Unit tests for the Larkin bytecode format and stack VM.

The tests build functions and units by hand through :mod:`larkin.bytecode`
(no parser or checker dependency) and execute them with :class:`larkin.vm.VM`.
"""

from __future__ import annotations

import io
import json
import math
import unittest

from larkin import bytecode as bc
from larkin.bytecode import (
    BytecodeError,
    Function,
    UnitObject,
    builtin_call,
    const_to_value,
    disassemble,
    infer_const_kind,
    instr,
    make_const,
    make_const_from_value,
    make_function,
    program_bundle,
    validate_bundle,
)
from larkin.diag import Renderer
from larkin.i18n import I18n
from larkin.vm import (
    NIL,
    EnumVal,
    FnVal,
    IteratorVal,
    LarkinRuntimeError,
    RangeVal,
    StructVal,
    VM,
    format_value,
)

MAX_I64 = (1 << 63) - 1
MIN_I64 = -(1 << 63)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def I(value: int) -> dict:
    return make_const(value, "int")


def F(value: float) -> dict:
    return make_const(value, "float")


def S(value: str) -> dict:
    return make_const(value, "str")


def B(value: bool) -> dict:
    return make_const(value, "bool")


def C(value: int) -> dict:
    return make_const(value, "char")


def FN(name: str) -> dict:
    return make_const(name, "fn")


def build(name, code, consts=(), params=0, slots=None, lines=()):
    """Build a Function with sensible ``locals`` (total frame slots)."""
    return Function(
        name=name,
        file="test.lk",
        params=params,
        locals=params if slots is None else slots,
        consts=list(consts),
        code=[list(instruction) for instruction in code],
        lines=[list(pair) for pair in lines],
    )


def make_vm(functions, structs=None, enums=None, entry="main", **kwargs):
    unit = UnitObject(
        module=entry,
        functions=list(functions),
        structs=structs or {},
        enums=enums or {},
    )
    bundle = program_bundle([unit], entry)
    return VM(bundle, **kwargs)


def run(functions, name, args=None, **kwargs):
    vm = make_vm(functions, **kwargs)
    return vm.run_function(name, list(args or []))


# ---------------------------------------------------------------------------
# Constants and opcode metadata
# ---------------------------------------------------------------------------


class ConstantTests(unittest.TestCase):
    def test_make_const(self):
        self.assertEqual(make_const(5, "int"), {"t": "int", "v": 5})
        self.assertEqual(make_const(1.5, "float"), {"t": "float", "v": 1.5})
        self.assertEqual(make_const("hi", "str"), {"t": "str", "v": "hi"})
        self.assertEqual(make_const(True, "bool"), {"t": "bool", "v": True})
        self.assertEqual(make_const(97, "char"), {"t": "char", "v": 97})
        self.assertEqual(make_const("a", "char"), {"t": "char", "v": 97})
        self.assertEqual(make_const(None, "nil"), {"t": "nil"})
        self.assertEqual(make_const("main::f", "fn"), {"t": "fn", "v": "main::f"})

    def test_infer_const_kind(self):
        self.assertEqual(infer_const_kind(None), "nil")
        self.assertEqual(infer_const_kind(True), "bool")
        self.assertEqual(infer_const_kind(3), "int")
        self.assertEqual(infer_const_kind(3.5), "float")
        self.assertEqual(infer_const_kind("x"), "str")
        self.assertEqual(make_const_from_value(True), {"t": "bool", "v": True})
        with self.assertRaises(BytecodeError):
            infer_const_kind(object())

    def test_const_to_value(self):
        self.assertEqual(const_to_value(I(3)), 3)
        self.assertEqual(const_to_value(F(2.5)), 2.5)
        self.assertEqual(const_to_value(S("x")), "x")
        self.assertIsNone(const_to_value(make_const(None, "nil")))
        self.assertEqual(const_to_value(FN("main::f")), "main::f")

    def test_invalid_constants(self):
        with self.assertRaises(BytecodeError):
            make_const(1, "nope")
        with self.assertRaises(BytecodeError):
            make_const(True, "int")
        with self.assertRaises(BytecodeError):
            make_const(1 << 100, "int")
        with self.assertRaises(BytecodeError):
            make_const(-1, "char")

    def test_opcode_metadata(self):
        self.assertEqual(bc.OP_HALT, 0)
        self.assertEqual(bc.OP_CONST, 1)
        self.assertEqual(bc.OP_JUMP_IF_NOT_NIL, 51)
        self.assertEqual(len(bc.OPCODE_NAMES), 83)
        self.assertEqual(bc.opcode_name(bc.OP_TYPE_IS), "TYPE_IS")
        self.assertEqual(bc.opcode_name(bc.OP_SAFE_CAST), "SAFE_CAST")
        self.assertEqual(bc.opcode_name(bc.OP_MAKE_CLOSURE), "MAKE_CLOSURE")
        self.assertEqual(bc.OPCODE_OPERANDS[bc.OP_MAKE_CLOSURE], ("call", "u"))
        self.assertEqual(bc.opcode_name(bc.OP_ASSERT), "ASSERT")
        self.assertEqual(bc.OPCODE_OPERANDS[bc.OP_ASSERT], ("name",))
        self.assertEqual(bc.opcode_name(bc.OP_ADD), "ADD")
        self.assertEqual(bc.OPCODE_NAMES[bc.OP_ITER_NEXT], "ITER_NEXT")
        with self.assertRaises(BytecodeError):
            bc.opcode_name(999)

    def test_builtin_names(self):
        self.assertIn("builtin::print", bc.BUILTIN_NAMES)
        self.assertIn("builtin::float", bc.BUILTIN_NAMES)
        self.assertEqual(builtin_call("print"), "builtin::print")
        self.assertEqual(builtin_call("builtin::len"), "builtin::len")
        with self.assertRaises(BytecodeError):
            builtin_call("nope")

    def test_instr_helper(self):
        self.assertEqual(instr(bc.OP_ADD), [bc.OP_ADD])
        self.assertEqual(
            instr(bc.OP_CALL, "main::f", 1), [bc.OP_CALL, "main::f", 1]
        )
        with self.assertRaises(BytecodeError):
            instr(bc.OP_ADD, 1)


# ---------------------------------------------------------------------------
# Arithmetic
# ---------------------------------------------------------------------------


class ArithmeticTests(unittest.TestCase):
    def test_add_mul_constants(self):
        fn = build(
            "main::calc",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MUL),
                instr(bc.OP_RETURN),
            ],
            consts=[I(2), I(3), I(4)],
        )
        self.assertEqual(run([fn], "main::calc"), 20)

    def test_integer_wrapping(self):
        fn = build(
            "main::wrap",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            consts=[I(MAX_I64), I(1)],
        )
        self.assertEqual(run([fn], "main::wrap"), MIN_I64)

    def test_neg_wraps(self):
        fn = build(
            "main::neg",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_NEG),
                instr(bc.OP_RETURN),
            ],
            consts=[I(MIN_I64)],
        )
        self.assertEqual(run([fn], "main::neg"), MIN_I64)

    def test_int_division_truncates(self):
        fn = build(
            "main::div",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_DIV),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::div", [7, 2]), 3)
        self.assertEqual(vm.run_function("main::div", [-7, 2]), -3)
        self.assertEqual(vm.run_function("main::div", [7, -2]), -3)
        self.assertEqual(vm.run_function("main::div", [MIN_I64, -1]), MIN_I64)

    def test_integer_division_by_zero(self):
        fn = build(
            "main::div",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_DIV),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([fn])
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::div", [1, 0])
        self.assertEqual(caught.exception.code, "R0003")

    def test_integer_modulo_sign(self):
        fn = build(
            "main::mod",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_MOD),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::mod", [7, 2]), 1)
        self.assertEqual(vm.run_function("main::mod", [-7, 2]), -1)
        self.assertEqual(vm.run_function("main::mod", [7, -2]), 1)
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::mod", [1, 0])
        self.assertEqual(caught.exception.code, "R0003")

    def test_float_arithmetic_and_ieee_zero(self):
        add = build(
            "main::addf",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        div = build(
            "main::divf",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_DIV),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([add, div])
        self.assertEqual(vm.run_function("main::addf", [1.5, 2.25]), 3.75)
        self.assertTrue(math.isinf(vm.run_function("main::divf", [1.0, 0.0])))
        self.assertGreater(vm.run_function("main::divf", [1.0, 0.0]), 0.0)
        self.assertTrue(math.isnan(vm.run_function("main::divf", [0.0, 0.0])))

    def test_pow(self):
        fn = build(
            "main::pow",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_POW),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::pow", [2, 10]), 1024)
        self.assertEqual(vm.run_function("main::pow", [2, 64]), 0)
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::pow", [2, -1])
        self.assertEqual(caught.exception.code, "R0008")

    def test_bitwise(self):
        functions = []
        for suffix, op in (("and", bc.OP_BITAND), ("or", bc.OP_BITOR), ("xor", bc.OP_BITXOR)):
            functions.append(
                build(
                    f"main::{suffix}",
                    [
                        instr(bc.OP_LOAD_LOCAL, 0),
                        instr(bc.OP_LOAD_LOCAL, 1),
                        instr(op),
                        instr(bc.OP_RETURN),
                    ],
                    params=2,
                )
            )
        vm = make_vm(functions)
        self.assertEqual(vm.run_function("main::and", [-1, 5]), 5)
        self.assertEqual(vm.run_function("main::or", [8, 3]), 11)
        self.assertEqual(vm.run_function("main::xor", [12, 10]), 6)

    def test_shifts_mask_count(self):
        shl = build(
            "main::shl",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_SHL),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        shr = build(
            "main::shr",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_SHR),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([shl, shr])
        self.assertEqual(vm.run_function("main::shl", [1, 64]), 1)
        self.assertEqual(vm.run_function("main::shl", [1, 63]), MIN_I64)
        self.assertEqual(vm.run_function("main::shr", [-8, 1]), -4)
        self.assertEqual(vm.run_function("main::shr", [8, 64]), 8)

    def test_unary_not_and_bitnot(self):
        not_fn = build(
            "main::not",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_NOT),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        bitnot = build(
            "main::bitnot",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_BITNOT),
                instr(bc.OP_RETURN),
            ],
            consts=[I(0)],
        )
        vm = make_vm([not_fn, bitnot])
        self.assertIs(vm.run_function("main::not", [True]), False)
        self.assertIs(vm.run_function("main::not", [False]), True)
        self.assertEqual(vm.run_function("main::bitnot", []), -1)
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::not", [1])
        self.assertEqual(caught.exception.code, "R0008")

    def test_casts(self):
        functions = []
        cases = [
            ("to_float", bc.CAST_INT_TO_FLOAT, I(3)),
            ("float_to_int", bc.CAST_FLOAT_TO_INT, F(3.9)),
            ("neg_float_to_int", bc.CAST_FLOAT_TO_INT, F(-3.9)),
            ("to_char", bc.CAST_INT_TO_CHAR, I(65)),
            ("char_to_int", bc.CAST_CHAR_TO_INT, C(65)),
            ("int_to_int", bc.CAST_INT_TO_INT, I(7)),
            ("float_to_float", bc.CAST_FLOAT_TO_FLOAT, F(2.5)),
        ]
        for name, kind, const in cases:
            functions.append(
                build(
                    f"main::{name}",
                    [
                        instr(bc.OP_CONST, 0),
                        instr(bc.OP_CAST, kind),
                        instr(bc.OP_RETURN),
                    ],
                    consts=[const],
                )
            )
        vm = make_vm(functions)
        self.assertEqual(vm.run_function("main::to_float", []), 3.0)
        self.assertIsInstance(vm.run_function("main::to_float", []), float)
        self.assertEqual(vm.run_function("main::float_to_int", []), 3)
        self.assertEqual(vm.run_function("main::neg_float_to_int", []), -3)
        self.assertEqual(vm.run_function("main::to_char", []), 65)
        self.assertEqual(vm.run_function("main::char_to_int", []), 65)
        self.assertEqual(vm.run_function("main::int_to_int", []), 7)
        self.assertEqual(vm.run_function("main::float_to_float", []), 2.5)


# ---------------------------------------------------------------------------
# Comparisons and control flow
# ---------------------------------------------------------------------------


class ComparisonTests(unittest.TestCase):
    def _binary(self, name, op):
        return build(
            f"main::{name}",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(op),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )

    def test_structural_equality(self):
        vm = make_vm([self._binary("eq", bc.OP_EQ), self._binary("ne", bc.OP_NE)])
        eq = lambda a, b: vm.run_function("main::eq", [a, b])  # noqa: E731
        self.assertIs(eq(1, 1), True)
        self.assertIs(eq(1, 2), False)
        self.assertIs(eq("ab", "ab"), True)
        self.assertIs(eq([1, [2, 3]], [1, [2, 3]]), True)
        self.assertIs(eq([1, 2], [1, 3]), False)
        self.assertIs(eq((1, 2), (1, 2)), True)
        self.assertIs(eq([1, 2], (1, 2)), False)
        pair_a = StructVal("main::Pair", [1, 2])
        pair_b = StructVal("main::Pair", [1, 2])
        pair_c = StructVal("main::Pair", [1, 3])
        self.assertIs(eq(pair_a, pair_b), True)
        self.assertIs(eq(pair_a, pair_c), False)
        enum_a = EnumVal("main::Shape", 0, [5])
        enum_b = EnumVal("main::Shape", 0, [5])
        enum_c = EnumVal("main::Shape", 0, [6])
        self.assertIs(eq(enum_a, enum_b), True)
        self.assertIs(eq(enum_a, enum_c), False)
        self.assertIs(eq(NIL, NIL), True)
        self.assertIs(eq(NIL, 0), False)
        self.assertIs(vm.run_function("main::ne", [1, 2]), True)

    def test_ordering(self):
        vm = make_vm(
            [
                self._binary("lt", bc.OP_LT),
                self._binary("le", bc.OP_LE),
                self._binary("gt", bc.OP_GT),
                self._binary("ge", bc.OP_GE),
            ]
        )
        self.assertIs(vm.run_function("main::lt", [1, 2]), True)
        self.assertIs(vm.run_function("main::le", [2, 2]), True)
        self.assertIs(vm.run_function("main::gt", ["b", "a"]), True)
        self.assertIs(vm.run_function("main::ge", [2.0, 2.0]), True)
        self.assertIs(vm.run_function("main::lt", [3, 2]), False)
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::lt", [[1], [2]])
        self.assertEqual(caught.exception.code, "R0008")
        self.assertEqual(caught.exception.args["op"], "<")


class ControlFlowTests(unittest.TestCase):
    def test_jump_if_false_max(self):
        fn = build(
            "main::max",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_GT),
                instr(bc.OP_JUMP_IF_FALSE, 6),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::max", [3, 7]), 7)
        self.assertEqual(vm.run_function("main::max", [9, 2]), 9)

    def test_while_loop_sum(self):
        fn = build(
            "main::sum_to",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_STORE_LOCAL, 2),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_STORE_LOCAL, 1),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LE),
                instr(bc.OP_JUMP_IF_FALSE, 17),
                instr(bc.OP_LOAD_LOCAL, 2),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_STORE_LOCAL, 2),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_STORE_LOCAL, 1),
                instr(bc.OP_JUMP, 4),
                instr(bc.OP_LOAD_LOCAL, 2),
                instr(bc.OP_RETURN),
            ],
            consts=[I(0), I(1)],
            params=1,
            slots=3,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::sum_to", [5]), 15)
        self.assertEqual(vm.run_function("main::sum_to", [0]), 0)

    def test_dup_swap_pop(self):
        dup = build(
            "main::dup",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_DUP),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
        )
        swap = build(
            "main::swap",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_SWAP),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2)],
        )
        pop = build(
            "main::pop",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_POP),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2)],
        )
        vm = make_vm([dup, swap, pop])
        self.assertEqual(vm.run_function("main::dup", []), 2)
        self.assertEqual(vm.run_function("main::swap", []), 1)
        self.assertEqual(vm.run_function("main::pop", []), 1)

    def test_jump_if_not_nil(self):
        nil_case = build(
            "main::nil_case",
            [
                instr(bc.OP_NIL),
                instr(bc.OP_JUMP_IF_NOT_NIL, 2),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(7)],
        )
        value_case = build(
            "main::value_case",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_JUMP_IF_NOT_NIL, 3),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(7), I(99)],
        )
        vm = make_vm([nil_case, value_case])
        self.assertEqual(vm.run_function("main::nil_case", []), 7)
        self.assertEqual(vm.run_function("main::value_case", []), 99)


# ---------------------------------------------------------------------------
# Calls
# ---------------------------------------------------------------------------


class CallTests(unittest.TestCase):
    def test_recursion_factorial(self):
        fn = build(
            "main::fact",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_LE),
                instr(bc.OP_JUMP_IF_FALSE, 6),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_RETURN),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_SUB),
                instr(bc.OP_CALL, "main::fact", 1),
                instr(bc.OP_MUL),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
            params=1,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::fact", [10]), 3628800)
        self.assertEqual(vm.run_function("main::fact", [0]), 1)

    def test_call_value_user_function(self):
        add = build(
            "main::add",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        caller = build(
            "main::caller",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_CALL_VALUE, 2),
                instr(bc.OP_RETURN),
            ],
            consts=[FN("main::add"), I(2), I(3)],
        )
        vm = make_vm([add, caller])
        self.assertEqual(vm.run_function("main::caller", []), 5)

    def test_call_value_builtin(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CALL_VALUE, 1),
                instr(bc.OP_POP),
                instr(bc.OP_NIL),
                instr(bc.OP_RETURN),
            ],
            consts=[FN("builtin::println"), S("hello")],
        )
        stdout = io.StringIO()
        vm = make_vm([fn], stdout=stdout)
        self.assertEqual(vm.run(), 0)
        self.assertEqual(stdout.getvalue(), "hello\n")

    def test_stack_overflow(self):
        boom = build(
            "main::boom",
            [
                instr(bc.OP_CALL, "main::boom", 0),
                instr(bc.OP_RETURN),
            ],
        )
        vm = make_vm([boom])
        vm.max_call_depth = 100
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::boom", [])
        error = caught.exception
        self.assertEqual(error.code, "R0004")
        self.assertEqual(error.args["limit"], 100)
        self.assertEqual(len(error.trace), 100)

    def test_run_entry_main(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::println", 1),
                instr(bc.OP_POP),
                instr(bc.OP_NIL),
                instr(bc.OP_RETURN),
            ],
            consts=[S("from main")],
        )
        stdout = io.StringIO()
        vm = make_vm([fn], stdout=stdout)
        self.assertEqual(vm.run(), 0)
        self.assertEqual(stdout.getvalue(), "from main\n")

    def test_run_ignores_main_return_value(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(7)],
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run(), 0)


# ---------------------------------------------------------------------------
# Arrays, strings and tuples
# ---------------------------------------------------------------------------


class ArrayStringTests(unittest.TestCase):
    def _array(self, code, consts, params=0, slots=None):
        return build("main::main", code, consts=consts, params=params, slots=slots)

    def test_index(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_INDEX),
                instr(bc.OP_RETURN),
            ],
            [I(10), I(20), I(30), I(1)],
        )
        self.assertEqual(run([fn], "main::main"), 20)

    def test_index_set(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_CONST, 4),
                instr(bc.OP_INDEX_SET),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            [I(10), I(20), I(30), I(1), I(99)],
            slots=1,
        )
        self.assertEqual(run([fn], "main::main"), [10, 99, 30])

    def test_slices(self):
        both = build(
            "main::both",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_CONST, 4),
                instr(bc.OP_SLICE, 3),
                instr(bc.OP_RETURN),
            ],
            consts=[I(10), I(20), I(30), I(1), I(3)],
        )
        start_only = build(
            "main::start_only",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_SLICE, 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(10), I(20), I(30), I(1)],
        )
        end_only = build(
            "main::end_only",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_SLICE, 2),
                instr(bc.OP_RETURN),
            ],
            consts=[I(10), I(20), I(30), I(2)],
        )
        copy_all = build(
            "main::copy_all",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_SLICE, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(10), I(20), I(30)],
        )
        self.assertEqual(run([both], "main::both"), [20, 30])
        self.assertEqual(run([start_only], "main::start_only"), [20, 30])
        self.assertEqual(run([end_only], "main::end_only"), [10, 20])
        self.assertEqual(run([copy_all], "main::copy_all"), [10, 20, 30])

    def test_slice_out_of_range(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_CONST, 3),
                instr(bc.OP_CONST, 4),
                instr(bc.OP_SLICE, 3),
                instr(bc.OP_RETURN),
            ],
            [I(10), I(20), I(30), I(2), I(1)],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::main")
        self.assertEqual(caught.exception.code, "R0007")
        self.assertEqual(caught.exception.args["start"], 2)
        self.assertEqual(caught.exception.args["end"], 1)
        self.assertEqual(caught.exception.args["len"], 3)

    def test_index_out_of_bounds(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_MAKE_ARRAY, 1),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_INDEX),
                instr(bc.OP_RETURN),
            ],
            [I(10), I(5)],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::main")
        error = caught.exception
        self.assertEqual(error.code, "R0002")
        self.assertEqual(error.args["index"], 5)
        self.assertEqual(error.args["len"], 1)

    def test_string_index_is_char(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_INDEX),
                instr(bc.OP_RETURN),
            ],
            [S("abc"), I(1)],
        )
        self.assertEqual(run([fn], "main::main"), ord("b"))

    def test_string_slice_and_len_and_concat(self):
        slice_fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_SLICE, 3),
                instr(bc.OP_RETURN),
            ],
            [S("abcdef"), I(1), I(4)],
        )
        len_fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::len", 1),
                instr(bc.OP_RETURN),
            ],
            [S("abcdef")],
        )
        concat = build(
            "main::concat",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        self.assertEqual(run([slice_fn], "main::main"), "bcd")
        self.assertEqual(run([len_fn], "main::main"), 6)
        self.assertEqual(run([concat], "main::concat", ["foo", "bar"]), "foobar")

    def test_tuple_make_and_get(self):
        fn = self._array(
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_TUPLE, 2),
                instr(bc.OP_TUPLE_GET, 1),
                instr(bc.OP_RETURN),
            ],
            [I(10), I(20), I(1)],
        )
        self.assertEqual(run([fn], "main::main"), 20)


# ---------------------------------------------------------------------------
# Structs and enums
# ---------------------------------------------------------------------------


class StructEnumTests(unittest.TestCase):
    STRUCTS = {"main::Pair": ["left", "right"]}
    ENUMS = {
        "main::Shape": {
            "variants": {
                "Circle": {"tag": 0, "payload": 1},
                "Empty": {"tag": 2, "payload": 0},
            }
        }
    }

    def test_struct_make_and_field_get(self):
        make = build(
            "main::make",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_STRUCT, "main::Pair", 2),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2)],
        )
        vm = make_vm([make], structs=self.STRUCTS)
        self.assertEqual(
            vm.run_function("main::make", []), StructVal("main::Pair", [1, 2])
        )

        get = build(
            "main::get",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_STRUCT, "main::Pair", 2),
                instr(bc.OP_FIELD_GET, 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2)],
        )
        self.assertEqual(run([get], "main::get", structs=self.STRUCTS), 2)

    def test_struct_field_set(self):
        fn = build(
            "main::set",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_STRUCT, "main::Pair", 2),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_FIELD_SET, 1),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_FIELD_GET, 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2), I(99)],
            slots=1,
        )
        self.assertEqual(run([fn], "main::set", structs=self.STRUCTS), 99)

    def test_enum_ops(self):
        make = build(
            "main::make",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_MAKE_ENUM, "main::Shape", 0, 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(5)],
        )
        tag = build(
            "main::tag",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_MAKE_ENUM, "main::Shape", 0, 1),
                instr(bc.OP_ENUM_TAG),
                instr(bc.OP_RETURN),
            ],
            consts=[I(5)],
        )
        payload = build(
            "main::payload",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_MAKE_ENUM, "main::Shape", 0, 1),
                instr(bc.OP_ENUM_GET, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(5)],
        )
        vm = make_vm([make, tag, payload], enums=self.ENUMS)
        expected = EnumVal("main::Shape", 0, [5])
        self.assertEqual(vm.run_function("main::make", []), expected)
        self.assertEqual(vm.run_function("main::tag", []), 0)
        self.assertEqual(vm.run_function("main::payload", []), 5)


# ---------------------------------------------------------------------------
# Ranges and iterators
# ---------------------------------------------------------------------------


class IteratorTests(unittest.TestCase):
    def test_range_iteration_sum(self):
        fn = build(
            "main::sum_range",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_RANGE),
                instr(bc.OP_ITER_NEW),
                instr(bc.OP_ITER_NEXT, 13),
                instr(bc.OP_STORE_LOCAL, 1),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_JUMP, 6),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(0), I(5)],
            slots=2,
        )
        self.assertEqual(run([fn], "main::sum_range"), 10)

    def test_array_iteration_sum(self):
        fn = build(
            "main::sum_array",
            [
                instr(bc.OP_CONST, 3),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CONST, 2),
                instr(bc.OP_MAKE_ARRAY, 3),
                instr(bc.OP_ITER_NEW),
                instr(bc.OP_ITER_NEXT, 14),
                instr(bc.OP_STORE_LOCAL, 1),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_JUMP, 7),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2), I(3), I(0)],
            slots=2,
        )
        self.assertEqual(run([fn], "main::sum_array"), 6)

    def test_str_iteration_yields_chars(self):
        fn = build(
            "main::sum_str",
            [
                instr(bc.OP_CONST, 1),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_ITER_NEW),
                instr(bc.OP_ITER_NEXT, 11),
                instr(bc.OP_STORE_LOCAL, 1),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_JUMP, 4),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[S("ab"), I(0)],
            slots=2,
        )
        self.assertEqual(run([fn], "main::sum_str"), ord("a") + ord("b"))

    def test_range_value(self):
        fn = build(
            "main::range",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_RANGE),
                instr(bc.OP_RETURN),
            ],
            consts=[I(2), I(7)],
        )
        self.assertEqual(run([fn], "main::range"), RangeVal(2, 7))

    def test_intermediate_iterator_value(self):
        fn = build(
            "main::iter",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_MAKE_ARRAY, 2),
                instr(bc.OP_ITER_NEW),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1), I(2)],
        )
        result = run([fn], "main::iter")
        self.assertIsInstance(result, IteratorVal)
        self.assertEqual(result.kind, "array")


# ---------------------------------------------------------------------------
# Optional values
# ---------------------------------------------------------------------------


class OptionalTests(unittest.TestCase):
    def _functions(self):
        inner = build(
            "main::inner",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_UNWRAP),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        outer = build(
            "main::outer",
            [
                instr(bc.OP_NIL),
                instr(bc.OP_CALL, "main::inner", 1),
                instr(bc.OP_RETURN),
            ],
        )
        return inner, outer

    def test_unwrap_success(self):
        inner, _ = self._functions()
        self.assertEqual(run([inner], "main::inner", [42]), 42)

    def test_unwrap_nil_has_trace(self):
        inner, outer = self._functions()
        vm = make_vm([inner, outer])
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::outer", [])
        error = caught.exception
        self.assertEqual(error.code, "R0001")
        self.assertGreaterEqual(len(error.trace), 2)
        self.assertEqual(error.trace[0].function, "main::inner")
        self.assertEqual(error.trace[1].function, "main::outer")
        self.assertIsNotNone(error.span)
        self.assertEqual(error.span.file, "test.lk")

    def test_runtime_error_renders_stack_trace(self):
        inner, outer = self._functions()
        vm = make_vm([inner, outer])
        with self.assertRaises(LarkinRuntimeError) as caught:
            vm.run_function("main::outer", [])
        renderer = Renderer(I18n("en"), color="never")
        text = caught.exception.render(renderer)
        self.assertIn("R0001", text)
        self.assertIn("stack trace:", text)
        self.assertIn("main::inner", text)
        self.assertIn("main::outer", text)


# ---------------------------------------------------------------------------
# Builtins
# ---------------------------------------------------------------------------


class BuiltinTests(unittest.TestCase):
    def test_print_has_no_trailing_newline(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::print", 1),
                instr(bc.OP_POP),
                instr(bc.OP_HALT),
            ],
            consts=[S("hi")],
        )
        stdout = io.StringIO()
        vm = make_vm([fn], stdout=stdout)
        self.assertEqual(vm.run(), 0)
        self.assertEqual(stdout.getvalue(), "hi")

    def test_println_and_eprintln(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::println", 1),
                instr(bc.OP_POP),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CALL, "builtin::eprintln", 1),
                instr(bc.OP_POP),
                instr(bc.OP_HALT),
            ],
            consts=[S("out"), S("err")],
        )
        stdout = io.StringIO()
        stderr = io.StringIO()
        vm = make_vm([fn], stdout=stdout, stderr=stderr)
        self.assertEqual(vm.run(), 0)
        self.assertEqual(stdout.getvalue(), "out\n")
        self.assertEqual(stderr.getvalue(), "err\n")

    def test_len(self):
        fn = build(
            "main::len",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::len", 1),
                instr(bc.OP_RETURN),
            ],
            consts=[S("abcd")],
        )
        self.assertEqual(run([fn], "main::len"), 4)

    def test_push_mutates_array(self):
        fn = build(
            "main::push",
            [
                instr(bc.OP_MAKE_ARRAY, 0),
                instr(bc.OP_STORE_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::push", 2),
                instr(bc.OP_POP),
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
            slots=1,
        )
        self.assertEqual(run([fn], "main::push"), [1])

    def test_panic(self):
        fn = build(
            "main::panic",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::panic", 1),
                instr(bc.OP_RETURN),
            ],
            consts=[S("boom")],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::panic")
        self.assertEqual(caught.exception.code, "R0006")
        self.assertEqual(caught.exception.args["msg"], "boom")

    def test_assert(self):
        passing = build(
            "main::ok",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::assert", 1),
                instr(bc.OP_RETURN),
            ],
            consts=[B(True)],
        )
        self.assertIs(run([passing], "main::ok"), NIL)

        failing = build(
            "main::bad",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CONST, 1),
                instr(bc.OP_CALL, "builtin::assert", 2),
                instr(bc.OP_RETURN),
            ],
            consts=[B(False), S("nope")],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([failing], "main::bad")
        self.assertEqual(caught.exception.code, "R0005")
        self.assertEqual(caught.exception.args["msg"], "nope")

    def test_assert_requires_bool(self):
        fn = build(
            "main::bad",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::assert", 1),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::bad")
        self.assertEqual(caught.exception.code, "R0008")
        self.assertEqual(caught.exception.args["op"], "assert")

    def test_str_builtin(self):
        fn = build(
            "main::to_str",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CALL, "builtin::str", 1),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        vm = make_vm([fn])
        self.assertEqual(vm.run_function("main::to_str", [42]), "42")
        self.assertEqual(vm.run_function("main::to_str", [True]), "true")
        self.assertEqual(vm.run_function("main::to_str", [NIL]), "nil")
        self.assertEqual(vm.run_function("main::to_str", [1.5]), "1.5")
        self.assertEqual(vm.run_function("main::to_str", [[1, "a"]]), '[1, "a"]')
        self.assertEqual(
            vm.run_function("main::to_str", [StructVal("main::Pair", [1, 2])]),
            "main::Pair(1, 2)",
        )

    def test_int_and_float_builtins(self):
        to_int = build(
            "main::to_int",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CALL, "builtin::int", 1),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        to_float = build(
            "main::to_float",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_CALL, "builtin::float", 1),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        vm = make_vm([to_int, to_float])
        self.assertEqual(vm.run_function("main::to_int", [3.9]), 3)
        self.assertEqual(vm.run_function("main::to_int", [-3.9]), -3)
        self.assertEqual(vm.run_function("main::to_int", [7]), 7)
        self.assertEqual(vm.run_function("main::to_float", [3]), 3.0)
        self.assertEqual(vm.run_function("main::to_float", [2.5]), 2.5)
        with self.assertRaises(LarkinRuntimeError):
            vm.run_function("main::to_int", ["x"])
        with self.assertRaises(LarkinRuntimeError):
            vm.run_function("main::to_float", ["x"])

    def test_format_value(self):
        self.assertEqual(format_value(NIL), "nil")
        self.assertEqual(format_value(True), "true")
        self.assertEqual(format_value(3), "3")
        self.assertEqual(format_value(2.0), "2.0")
        self.assertEqual(format_value("x"), "x")
        self.assertEqual(format_value([1, "x"]), '[1, "x"]')
        self.assertEqual(format_value((1,)), "(1,)")
        self.assertEqual(format_value(EnumVal("main::Shape", 0, [5])), "main::Shape::0(5)")
        self.assertEqual(format_value(RangeVal(1, 3)), "1..3")
        self.assertEqual(format_value(FnVal("main::f")), "<fn main::f>")


# ---------------------------------------------------------------------------
# Runtime error details
# ---------------------------------------------------------------------------


class RuntimeErrorTests(unittest.TestCase):
    def test_dynamic_type_error_details(self):
        add = build(
            "main::add",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            params=2,
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([add], "main::add", ["a", 1])
        error = caught.exception
        self.assertEqual(error.code, "R0008")
        self.assertEqual(error.args["op"], "+")
        self.assertEqual(error.args["types"], "Str, Int")
        self.assertIn("msg", error.args)
        self.assertIsNotNone(error.span)
        self.assertEqual(len(error.trace), 1)

    def test_error_span_uses_line_table(self):
        fn = build(
            "main::div",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_DIV),
                instr(bc.OP_RETURN),
            ],
            params=2,
            lines=[[3, 5], [3, 9], [3, 13], [3, 15]],
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::div", [1, 0])
        self.assertEqual(caught.exception.span.start_line, 3)
        self.assertEqual(caught.exception.span.start_col, 13)

    def test_condition_must_be_bool(self):
        fn = build(
            "main::cond",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_JUMP_IF_FALSE, 2),
                instr(bc.OP_NIL),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        with self.assertRaises(LarkinRuntimeError) as caught:
            run([fn], "main::cond", [1])
        self.assertEqual(caught.exception.code, "R0008")
        self.assertEqual(caught.exception.args["op"], "condition")


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


class SerializationTests(unittest.TestCase):
    def test_function_json_round_trip(self):
        fn = build(
            "main::add",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
            params=2,
            lines=[[2, 5], [2, 5], [2, 8], [2, 8]],
        )
        data = fn.to_json()
        reloaded = Function.from_json(json.loads(json.dumps(data)))
        self.assertEqual(reloaded.to_json(), data)
        self.assertEqual(reloaded.name, "main::add")
        self.assertEqual(reloaded.params, 2)
        self.assertEqual(reloaded.locals, 2)

    def test_unit_json_round_trip(self):
        fn = build(
            "main::main",
            [instr(bc.OP_NIL), instr(bc.OP_RETURN)],
        )
        unit = UnitObject(
            module="main",
            functions=[fn],
            structs={"main::Pair": ["left", "right"]},
            enums={
                "main::Shape": {
                    "variants": {"Circle": {"tag": 0, "payload": 1}}
                }
            },
            deps=["util"],
            interface_json={"module": "main"},
        )
        data = unit.to_json()
        reloaded = UnitObject.from_json(json.loads(json.dumps(data)))
        self.assertEqual(reloaded.to_json(), data)
        self.assertEqual(reloaded.struct_fields("main::Pair"), ["left", "right"])
        self.assertEqual(
            reloaded.enum_variant("main::Shape", "Circle"),
            {"tag": 0, "payload": 1},
        )
        self.assertIsNone(reloaded.enum_variant("main::Shape", "nope"))

    def test_bundle_json_round_trip_and_execution(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_CALL, "builtin::println", 1),
                instr(bc.OP_POP),
                instr(bc.OP_NIL),
                instr(bc.OP_RETURN),
            ],
            consts=[S("round trip")],
        )
        unit = UnitObject(module="main", functions=[fn])
        bundle = program_bundle([unit], "main")
        self.assertEqual(bundle["format"], 1)
        self.assertEqual(bundle["entry"], "main")
        self.assertIsInstance(bundle["compiler"], str)
        loaded = json.loads(json.dumps(bundle))
        functions = validate_bundle(loaded)
        self.assertIn("main::main", functions)
        stdout = io.StringIO()
        self.assertEqual(VM(loaded, stdout=stdout).run(), 0)
        self.assertEqual(stdout.getvalue(), "round trip\n")

    def test_make_function_forgiving_inputs(self):
        fn = make_function(
            "main::add",
            "test.lk",
            2,
            (),
            [
                (bc.OP_LOAD_LOCAL, 0),
                (bc.OP_LOAD_LOCAL, 1),
                (bc.OP_ADD,),
                (bc.OP_RETURN,),
            ],
            (),
        )
        self.assertEqual(fn.params, 2)
        self.assertEqual(fn.locals, 2)
        self.assertEqual(fn.code[0], [bc.OP_LOAD_LOCAL, 0])
        self.assertEqual(fn.lines, [])

    def test_unit_accepts_plain_function_dicts(self):
        fn = build("main::main", [instr(bc.OP_NIL), instr(bc.OP_RETURN)])
        unit = UnitObject(module="main", functions=[fn.to_json()])
        self.assertIsInstance(unit.functions[0], Function)
        self.assertEqual(unit.functions[0].name, "main::main")

    def test_unit_rejects_duplicate_struct_fields(self):
        with self.assertRaises(BytecodeError):
            UnitObject(
                module="main",
                functions=[],
                structs={"main::Pair": ["x", "x"]},
            )

    def test_unit_rejects_duplicate_enum_tags(self):
        with self.assertRaises(BytecodeError):
            UnitObject(
                module="main",
                functions=[],
                enums={
                    "main::E": {
                        "variants": {
                            "A": {"tag": 0, "payload": 0},
                            "B": {"tag": 0, "payload": 0},
                        }
                    }
                },
            )


# ---------------------------------------------------------------------------
# Bundle validation
# ---------------------------------------------------------------------------


class BundleValidationTests(unittest.TestCase):
    def _unit(self, functions):
        return UnitObject(module="main", functions=functions)

    def test_unknown_call_target(self):
        fn = build(
            "main::bad",
            [
                instr(bc.OP_CALL, "main::missing", 0),
                instr(bc.OP_RETURN),
            ],
        )
        with self.assertRaises(BytecodeError) as caught:
            program_bundle([self._unit([fn])], "main")
        self.assertIn("unknown function", str(caught.exception))

    def test_call_arity_mismatch(self):
        callee = build(
            "main::f",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_RETURN),
            ],
            params=1,
        )
        caller = build(
            "main::caller",
            [
                instr(bc.OP_CALL, "main::f", 0),
                instr(bc.OP_RETURN),
            ],
        )
        with self.assertRaises(BytecodeError) as caught:
            program_bundle([self._unit([callee, caller])], "main")
        self.assertIn("argument(s)", str(caught.exception))

    def test_builtin_wrong_arity(self):
        fn = build(
            "main::bad",
            [
                instr(bc.OP_CALL, "builtin::print", 0),
                instr(bc.OP_RETURN),
            ],
        )
        with self.assertRaises(BytecodeError):
            program_bundle([self._unit([fn])], "main")

    def test_unknown_builtin(self):
        fn = build(
            "main::bad",
            [
                instr(bc.OP_CALL, "builtin::nope", 0),
                instr(bc.OP_RETURN),
            ],
        )
        with self.assertRaises(BytecodeError):
            program_bundle([self._unit([fn])], "main")

    def test_duplicate_function_name(self):
        first = build("main::f", [instr(bc.OP_NIL), instr(bc.OP_RETURN)])
        second = build("main::f", [instr(bc.OP_NIL), instr(bc.OP_RETURN)])
        with self.assertRaises(BytecodeError):
            program_bundle([self._unit([first, second])], "main")

    def test_missing_entry_module(self):
        fn = build("main::f", [instr(bc.OP_NIL), instr(bc.OP_RETURN)])
        unit = UnitObject(module="other", functions=[fn])
        with self.assertRaises(BytecodeError) as caught:
            program_bundle([unit], "main")
        self.assertIn("entry module", str(caught.exception))

    def test_fn_constant_unknown_target(self):
        fn = build(
            "main::bad",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[FN("nope::f")],
        )
        with self.assertRaises(BytecodeError) as caught:
            program_bundle([self._unit([fn])], "main")
        self.assertIn("fn constant", str(caught.exception))

    def test_validate_bundle_rejects_bad_opcode(self):
        bundle = {
            "format": 1,
            "entry": "main",
            "modules": [
                {
                    "module": "main",
                    "functions": [
                        {
                            "name": "main::bad",
                            "file": "t.lk",
                            "params": 0,
                            "locals": 0,
                            "consts": [],
                            "code": [[999]],
                            "lines": [],
                        }
                    ],
                    "structs": {},
                    "enums": {},
                    "deps": [],
                    "interface": None,
                }
            ],
        }
        with self.assertRaises(BytecodeError) as caught:
            validate_bundle(bundle)
        self.assertIn("unknown opcode", str(caught.exception))

    def test_validate_bundle_rejects_missing_entry(self):
        with self.assertRaises(BytecodeError):
            validate_bundle({"format": 1, "modules": []})

    def test_validate_bundle_rejects_bad_format(self):
        with self.assertRaises(BytecodeError):
            validate_bundle({"format": 2, "entry": "main", "modules": []})

    def test_jump_target_out_of_range(self):
        with self.assertRaises(BytecodeError):
            build(
                "main::jump",
                [
                    instr(bc.OP_JUMP, 5),
                    instr(bc.OP_RETURN),
                ],
            )

    def test_local_slot_out_of_range(self):
        with self.assertRaises(BytecodeError):
            build(
                "main::bad",
                [
                    instr(bc.OP_LOAD_LOCAL, 3),
                    instr(bc.OP_RETURN),
                ],
                slots=1,
            )

    def test_constant_index_out_of_range(self):
        with self.assertRaises(BytecodeError):
            build(
                "main::bad",
                [
                    instr(bc.OP_CONST, 1),
                    instr(bc.OP_RETURN),
                ],
                consts=[I(1)],
            )


# ---------------------------------------------------------------------------
# Disassembler
# ---------------------------------------------------------------------------


class DisassemblerTests(unittest.TestCase):
    def test_disassemble_layout(self):
        fn = build(
            "main::add",
            [
                instr(bc.OP_LOAD_LOCAL, 0),
                instr(bc.OP_LOAD_LOCAL, 1),
                instr(bc.OP_ADD),
                instr(bc.OP_RETURN),
            ],
            consts=[I(1)],
            params=2,
            lines=[[2, 5], [2, 5], [2, 8], [2, 8]],
        )
        text = disassemble(fn)
        self.assertIn("function main::add (test.lk) params=2 locals=2", text)
        self.assertIn("[0] int 1", text)
        self.assertIn("LOAD_LOCAL 0", text)
        self.assertIn("ADD", text)
        self.assertIn("test.lk:2:5", text)

    def test_disassemble_inlines_constants(self):
        fn = build(
            "main::main",
            [
                instr(bc.OP_CONST, 0),
                instr(bc.OP_RETURN),
            ],
            consts=[I(42)],
        )
        text = disassemble(fn)
        self.assertIn("CONST 0", text)
        self.assertIn("int 42", text)

    def test_disassemble_handles_empty_code(self):
        fn = Function(name="main::empty", file="test.lk")
        self.assertIn("(empty)", disassemble(fn))


if __name__ == "__main__":
    unittest.main()

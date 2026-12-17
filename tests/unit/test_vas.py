"""Unit tests for VirtualASM (``larkin.vas``): assembler, disassembler and VM.

The tests exercise the engine directly (no Larkin parser/compiler dependency).
Everything is hand-written assembly text so the expected line numbers are
explicit.
"""

from __future__ import annotations

import threading
import unittest

from larkin import vas
from larkin.vas import (
    MAX_WORD,
    MIN_WORD,
    Program,
    StepResult,
    VM,
    VasError,
    activate,
    assemble,
    current_active,
    disassemble,
    execute,
    lookup_program,
    pop_active,
    push_active,
    register_program,
    reset_thread_vm,
    set_thread_vm,
    thread_vm,
)

DEFAULT_MEMORY = 65536


def expect_vas_error(test, code, func, *, line=None, contains=None, endswith=None):
    """Assert that ``func()`` raises VasError with the given code/line contract."""
    with test.assertRaises(VasError) as caught:
        func()
    err = caught.exception
    test.assertEqual(err.code, code, str(err))
    if line is not None:
        test.assertEqual(err.line, line, str(err))
    test.assertTrue(str(err).startswith(f"line {err.line}: "), str(err))
    test.assertEqual(str(err), f"line {err.line}: {err.message}")
    if contains is not None:
        test.assertIn(contains, err.message)
    if endswith is not None:
        test.assertTrue(err.message.endswith(endswith), err.message)
    return err


def assemble_error(test, code, text, line, contains=None):
    return expect_vas_error(
        test, code, lambda: assemble(text), line=line, contains=contains
    )


# ---------------------------------------------------------------------------
# Assembler basics
# ---------------------------------------------------------------------------


class AssemblerBasicsTests(unittest.TestCase):
    def test_boot_program(self):
        source = (
            "; FakeOS bootloader\n"
            "# enters privileged mode and calls the kernel\n"
            "SET_SP 65536\n"
            "PRIV_ON\n"
            "CALL_LK kernel_main\n"
            "HALT\n"
        )
        program = assemble(source)
        self.assertIsInstance(program, Program)
        self.assertEqual(program.size, 4)
        self.assertEqual(
            program.ops, ["SET_SP", "PRIV_ON", "CALL_LK", "HALT"]
        )
        self.assertEqual(
            disassemble(program),
            "SET_SP 65536\nPRIV_ON\nCALL_LK kernel_main\nHALT",
        )

    def test_empty_program(self):
        program = assemble("")
        self.assertEqual(program.size, 0)
        self.assertEqual(program.ops, [])
        self.assertEqual(disassemble(program), "")
        # Empty source has no instruction line; runtime errors report line 1.
        expect_vas_error(self, "VASM205", lambda: execute(""), line=1)

    def test_hlt_alias_and_case_insensitivity(self):
        program = assemble("hlt\n")
        self.assertEqual(program.ops, ["HALT"])
        self.assertEqual(disassemble(program), "HALT")
        program = assemble(
            "  ; comment\n"
            "start : MOVI R0 , 0XFF\n"
            "\tmOvI   r1 , +2\n"
            "        MOVI r2, -0x10\n"
            "        HLT     # done\n"
        )
        self.assertEqual(program.ops, ["MOVI", "MOVI", "MOVI", "HALT"])
        vm = VM()
        vm.load(program)
        result = vm.run()
        self.assertTrue(result.halted)
        self.assertEqual(vm.reg_read(0), 255)
        self.assertEqual(vm.reg_read(1), 2)
        self.assertEqual(vm.reg_read(2), -16)

    def test_immediates_decimal_and_hex(self):
        source = (
            "MOVI r0, -0x10\n"
            "MOVI r1, 0xFF\n"
            "MOVI r2, +5\n"
            "MOVI r3, 0\n"
            "MOVI r4, 9223372036854775807\n"
            "MOVI r5, -9223372036854775808\n"
            "HALT\n"
        )
        self.assertEqual(
            disassemble(assemble(source)),
            "MOVI r0, -16\n"
            "MOVI r1, 255\n"
            "MOVI r2, 5\n"
            "MOVI r3, 0\n"
            "MOVI r4, 9223372036854775807\n"
            "MOVI r5, -9223372036854775808\n"
            "HALT",
        )

    def test_labels_forward_backward_and_case_sensitive(self):
        source = (
            "JMP END\n"
            "MOVI r0, 1\n"
            "END: HALT\n"
            "end: NOP\n"
        )
        program = assemble(source)
        vm = VM()
        vm.load(program)
        vm.run()
        # JMP END goes to the HALT (address 2), so MOVI r0, 1 never runs.
        self.assertEqual(vm.steps, 2)
        self.assertEqual(vm.reg_read(0), 0)

        source = (
            "JMP lower\n"
            "lower: MOVI r0, 5\n"
            "JMP finish\n"
            "UPPER: MOVI r0, 9\n"
            "finish: HALT\n"
        )
        vm = VM()
        vm.run(assemble(source))
        self.assertEqual(vm.reg_read(0), 5)

    def test_labels_on_own_line_and_multiple_per_line(self):
        source = (
            "first:\n"
            "second: third: MOVI r0, 7\n"
            "JMP second\n"
        )
        program = assemble(source)
        self.assertEqual(program.ops, ["MOVI", "JMP"])
        self.assertEqual(disassemble(program), "L0:\nMOVI r0, 7\nJMP L0")

    def test_label_only_end_is_legal(self):
        program = assemble("NOP\nend:\n")
        self.assertEqual(program.size, 1)
        self.assertEqual(disassemble(program), "NOP")

    def test_comments_everywhere(self):
        source = (
            ";; full line comment\n"
            "\n"
            "   # indented comment\n"
            "MOVI r0, 1 ; trailing\n"
            "loop: ADD r0, r0, r0 # trailing after label\n"
            "JMP loop\n"
        )
        program = assemble(source)
        self.assertEqual(program.ops, ["MOVI", "ADD", "JMP"])

    def test_program_properties_read_only(self):
        program = assemble("MOVI r0, 1\nHALT\n")
        self.assertEqual(program.size, 2)
        self.assertEqual(program.ops, ["MOVI", "HALT"])
        ops = program.ops
        ops.append("MUTATED")
        self.assertEqual(program.ops, ["MOVI", "HALT"])
        with self.assertRaises(AttributeError):
            program.size = 5  # type: ignore[misc]
        with self.assertRaises(AttributeError):
            program.ops = []  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Assembly errors (VASM101-105)
# ---------------------------------------------------------------------------


class AssemblerErrorTests(unittest.TestCase):
    def test_vasm101_syntax_errors(self):
        assemble_error(self, "VASM101", "1bad: NOP\n", 1, contains="label")
        assemble_error(self, "VASM101", "NOP\nNOP\n@@@\n", 3)
        assemble_error(self, "VASM101", "foo-bar: NOP\n", 1)
        assemble_error(self, "VASM101", ": NOP\n", 1)
        assemble_error(self, "VASM101", "MOVI,r0\n", 1)

    def test_vasm102_unknown_mnemonic(self):
        assemble_error(self, "VASM102", "NOP\n\nFROB\n", 3, contains="FROB")
        assemble_error(self, "VASM102", "spin r0, r1\n", 1, contains="spin")

    def test_vasm103_operand_count(self):
        assemble_error(self, "VASM103", "MOVI r0\n", 1)
        assemble_error(self, "VASM103", "ADD r0, r1\n", 1)
        assemble_error(self, "VASM103", "NOP r0\n", 1)
        assemble_error(self, "VASM103", "MOVI r0, 1, 2\n", 1)
        assemble_error(self, "VASM103", "MOVI r0,\n", 1)

    def test_vasm103_bad_registers(self):
        assemble_error(self, "VASM103", "MOVI rx, 1\n", 1, contains="register")
        assemble_error(self, "VASM103", "MOV r0, r-1\n", 1)
        assemble_error(self, "VASM103", "ADD r0, r1, rr\n", 1)
        assemble_error(self, "VASM103", "MOVI r70000, 1\n", 1)

    def test_vasm103_bad_immediates(self):
        assemble_error(self, "VASM103", "MOVI r0, 1x\n", 1)
        assemble_error(self, "VASM103", "MOVI r0, 0x\n", 1)
        assemble_error(self, "VASM103", "MOVI r0, 0b101\n", 1)
        assemble_error(self, "VASM103", "MOVI r0, 9223372036854775808\n", 1)
        assemble_error(self, "VASM103", "MOVI r0, -9223372036854775809\n", 1)
        # Boundaries are accepted.
        assemble("MOVI r0, 9223372036854775807\n")
        assemble("MOVI r0, -9223372036854775808\n")

    def test_vasm103_bad_vectors(self):
        assemble_error(self, "VASM103", "INT 256\n", 1, contains="vector")
        assemble_error(self, "VASM103", "INT -1\n", 1, contains="vector")
        assemble_error(self, "VASM103", "INT x\n", 1)
        self.assertEqual(assemble("INT 255\n").ops, ["INT"])

    def test_vasm103_memory_operand_forms(self):
        assemble_error(self, "VASM103", "LOAD r0, [rX]\n", 1, contains="memory")
        assemble_error(self, "VASM103", "LOAD r0, r1\n", 1)
        assemble_error(self, "VASM103", "STORE [r0, r1\n", 1)
        self.assertEqual(assemble("LOAD r0, [r1]\n").ops, ["LOAD"])
        self.assertEqual(assemble("STORE [r0], r1\n").ops, ["STORE"])

    def test_vasm103_jump_operand_must_be_label(self):
        assemble_error(self, "VASM103", "JMP 5\n", 1, contains="label")
        assemble_error(self, "VASM103", "CALL 0x10\n", 1)
        assemble_error(self, "VASM103", "CALL_LK 1x\n", 1, contains="symbol")

    def test_vasm104_undefined_label(self):
        err = assemble_error(self, "VASM104", "NOP\nJMP missing\nHALT\n", 2)
        self.assertIn("missing", err.message)
        assemble_error(self, "VASM104", "CALL nowhere\nHALT\n", 1)
        assemble_error(self, "VASM104", "JZ nope\n", 1)

    def test_vasm105_duplicate_label(self):
        err = assemble_error(
            self, "VASM105", "a: NOP\nNOP\na: HALT\n", 3, contains="a"
        )
        self.assertIn("line 1", err.message)

    def test_earliest_line_wins(self):
        # Undefined label on line 2 vs syntax error on line 4: line 2 wins.
        assemble_error(self, "VASM104", "NOP\nJMP nope\nNOP\n@@@\n", 2)
        # Syntax error on line 2 vs undefined label on line 4: line 2 wins.
        assemble_error(self, "VASM101", "NOP\n@@@\nNOP\nJMP nope\n", 2)

    def test_assembly_error_line_contract(self):
        err = expect_vas_error(
            self, "VASM102", lambda: assemble("\n\n; c\nBOGUS\n"), line=4
        )
        self.assertTrue(str(err).startswith("line 4: "))
        self.assertEqual(str(err), f"line 4: {err.message}")
        self.assertEqual(err.code, "VASM102")
        self.assertEqual(err.line, 4)

    def test_assemble_type_error(self):
        with self.assertRaises(TypeError):
            assemble(123)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Disassembler
# ---------------------------------------------------------------------------


class DisassemblerTests(unittest.TestCase):
    def assert_canonical_round_trip(self, source):
        program = assemble(source)
        canonical = disassemble(program)
        self.assertFalse(canonical.endswith("\n"))
        self.assertNotIn(";", canonical)
        self.assertNotIn("#", canonical)
        reprocessed = assemble(canonical)
        self.assertEqual(reprocessed.ops, program.ops)
        self.assertEqual(disassemble(reprocessed), canonical)
        return canonical

    def test_round_trip_computational_instructions(self):
        source = (
            "start: MOVI r0, 5\n"
            "MOV r1, r0\n"
            "ADD r2, r0, r1\n"
            "SUB r3, r2, r1\n"
            "MUL r4, r3, r2\n"
            "DIV r5, r4, r1\n"
            "MOD r6, r4, r3\n"
            "AND r7, r4, r2\n"
            "OR r8, r7, r1\n"
            "XOR r9, r8, r7\n"
            "NEG r10, r9\n"
            "NOT r11, r10\n"
            "CMP r10, r11\n"
            "JMP finish\n"
            "JZ finish\n"
            "JEQ finish\n"
            "JNZ finish\n"
            "JGT finish\n"
            "JLT finish\n"
            "NOP\n"
            "LOAD r12, [r0]\n"
            "STORE [r0], r12\n"
            "PUSH r12\n"
            "POP r13\n"
            "CALL finish\n"
            "RET\n"
            "finish: HALT\n"
        )
        canonical = self.assert_canonical_round_trip(source)
        self.assertIn("L0:", canonical)
        self.assertTrue(canonical.endswith("HALT"))

    def test_round_trip_system_instructions(self):
        source = (
            "SET_SP 65536\n"
            "GET_SP r0\n"
            "SET_PC 0\n"
            "GET_PC r1\n"
            "PRIV_ON\n"
            "PRIV_OFF\n"
            "CALL_LK kernel_main\n"
            "EI\n"
            "DI\n"
            "INT 3\n"
            "IRET\n"
            "HLT\n"
        )
        canonical = self.assert_canonical_round_trip(source)
        self.assertEqual(
            canonical,
            "SET_SP 65536\n"
            "GET_SP r0\n"
            "SET_PC 0\n"
            "GET_PC r1\n"
            "PRIV_ON\n"
            "PRIV_OFF\n"
            "CALL_LK kernel_main\n"
            "EI\n"
            "DI\n"
            "INT 3\n"
            "IRET\n"
            "HALT",
        )

    def test_synthetic_labels_ascending_target_order(self):
        source = (
            "JMP b\n"
            "NOP\n"
            "a: NOP\n"
            "b: NOP\n"
            "JMP a\n"
        )
        canonical = disassemble(assemble(source))
        self.assertEqual(
            canonical,
            "JMP L1\nNOP\nL0:\nNOP\nL1:\nNOP\nJMP L0",
        )
        self.assert_canonical_round_trip(source)

    def test_trailing_label_round_trip(self):
        source = "JMP end\nNOP\nend:\n"
        canonical = disassemble(assemble(source))
        self.assertEqual(canonical, "JMP L0\nNOP\nL0:")
        self.assert_canonical_round_trip(source)

    def test_hlt_normalised_and_comments_dropped(self):
        canonical = disassemble(assemble("hlt ; done\n"))
        self.assertEqual(canonical, "HALT")
        self.assertNotIn("HLT", canonical)

    def test_jeq_preserved(self):
        canonical = disassemble(assemble("JEQ target\ntarget: HALT\n"))
        self.assertEqual(canonical, "JEQ L0\nL0:\nHALT")

    def test_disassemble_rejects_non_program(self):
        with self.assertRaises(TypeError):
            disassemble(None)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            disassemble("HALT")  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Arithmetic, logic, memory and stack
# ---------------------------------------------------------------------------


class ArithmeticTests(unittest.TestCase):
    def run_program(self, source, **kwargs):
        vm = VM(**kwargs)
        result = vm.run(assemble(source))
        return vm, result

    def test_movi_mov_add_sub_mul(self):
        vm, result = self.run_program(
            "MOVI r0, 10\n"
            "MOVI r1, 3\n"
            "ADD r2, r0, r1\n"
            "SUB r3, r0, r1\n"
            "MUL r4, r2, r3\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 13)
        self.assertEqual(vm.reg_read(3), 7)
        self.assertEqual(vm.reg_read(4), 91)
        self.assertTrue(result.halted)
        self.assertEqual(result.pc, 6)
        self.assertEqual(result.steps, 6)
        self.assertTrue(result.privileged)
        self.assertFalse(result.interrupts_enabled)

    def test_64bit_wrapping(self):
        vm, _ = self.run_program(
            "MOVI r0, 9223372036854775807\n"
            "MOVI r1, 1\n"
            "ADD r2, r0, r1\n"
            "NEG r3, r2\n"
            "MOVI r4, 2\n"
            "MUL r5, r0, r4\n"
            "SUB r6, r2, r1\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), MIN_WORD)
        self.assertEqual(vm.reg_read(3), MIN_WORD)
        self.assertEqual(vm.reg_read(5), -2)
        self.assertEqual(vm.reg_read(6), MAX_WORD)

    def test_division_and_modulo_signs(self):
        vm, _ = self.run_program(
            "MOVI r0, -7\n"
            "MOVI r1, 2\n"
            "DIV r2, r0, r1\n"
            "MOD r3, r0, r1\n"
            "MOVI r4, 7\n"
            "MOVI r5, -2\n"
            "DIV r6, r4, r5\n"
            "MOD r7, r4, r5\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), -3)
        self.assertEqual(vm.reg_read(3), -1)
        self.assertEqual(vm.reg_read(6), -3)
        self.assertEqual(vm.reg_read(7), 1)

    def test_division_overflow_wraps(self):
        vm, _ = self.run_program(
            "MOVI r0, -9223372036854775808\n"
            "MOVI r1, -1\n"
            "DIV r2, r0, r1\n"
            "MOD r3, r0, r1\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), MIN_WORD)
        self.assertEqual(vm.reg_read(3), 0)

    def test_division_by_zero(self):
        expect_vas_error(
            self,
            "VASM202",
            lambda: execute("MOVI r0, 1\nMOVI r1, 0\nDIV r2, r0, r1\nHALT\n"),
            line=3,
            contains="division",
        )
        expect_vas_error(
            self,
            "VASM202",
            lambda: execute("MOVI r0, 1\nMOVI r1, 0\nMOD r2, r0, r1\nHALT\n"),
            line=3,
            contains="modulo",
        )
        # A leading comment shifts the reported line.
        expect_vas_error(
            self,
            "VASM202",
            lambda: execute("; header\nMOVI r0, 5\nMOVI r1, 0\nDIV r2, r0, r1\n"),
            line=4,
        )

    def test_bitwise_and_not(self):
        vm, _ = self.run_program(
            "MOVI r0, -1\n"
            "MOVI r1, 5\n"
            "AND r2, r0, r1\n"
            "MOVI r3, 8\n"
            "MOVI r4, 3\n"
            "OR r5, r3, r4\n"
            "MOVI r6, 12\n"
            "MOVI r7, 10\n"
            "XOR r8, r6, r7\n"
            "NOT r9, r1\n"
            "MOVI r10, 0\n"
            "NOT r11, r10\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 5)
        self.assertEqual(vm.reg_read(5), 11)
        self.assertEqual(vm.reg_read(8), 6)
        self.assertEqual(vm.reg_read(9), -6)
        self.assertEqual(vm.reg_read(11), -1)

    def test_counted_loop_with_forward_and_backward_labels(self):
        vm, result = self.run_program(
            "MOVI r0, 0\n"
            "MOVI r1, 5\n"
            "MOVI r2, 1\n"
            "MOVI r3, 0\n"
            "loop: ADD r0, r0, r1\n"
            "SUB r1, r1, r2\n"
            "CMP r1, r3\n"
            "JGT loop\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(0), 15)
        self.assertEqual(result.steps, 25)
        self.assertTrue(result.halted)


class BranchTests(unittest.TestCase):
    def run_program(self, source):
        vm = VM()
        result = vm.run(assemble(source))
        return vm, result

    def test_jlt_and_jgt(self):
        vm, _ = self.run_program(
            "MOVI r0, 3\n"
            "MOVI r1, 7\n"
            "CMP r0, r1\n"
            "JLT less\n"
            "MOVI r2, 0\n"
            "JMP end\n"
            "less: MOVI r2, 1\n"
            "end: HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 1)

        vm, _ = self.run_program(
            "MOVI r0, 7\n"
            "MOVI r1, 3\n"
            "CMP r0, r1\n"
            "JGT gt\n"
            "MOVI r2, 0\n"
            "JMP end\n"
            "gt: MOVI r2, 2\n"
            "end: HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 2)

    def test_jz_jeq_jnz(self):
        vm, result = self.run_program(
            "MOVI r0, 5\n"
            "MOVI r1, 5\n"
            "CMP r0, r1\n"
            "JZ eq\n"
            "MOVI r2, 0\n"
            "HALT\n"
            "eq: JEQ eq2\n"
            "MOVI r2, 1\n"
            "HALT\n"
            "eq2: MOVI r2, 2\n"
            "JNZ bad\n"
            "HALT\n"
            "bad: MOVI r2, 9\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 2)
        self.assertEqual(result.steps, 8)

        vm, _ = self.run_program(
            "MOVI r0, 1\n"
            "MOVI r1, 2\n"
            "CMP r0, r1\n"
            "JNZ taken\n"
            "MOVI r2, 0\n"
            "HALT\n"
            "taken: MOVI r2, 5\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 5)

    def test_get_pc_observes_next_instruction(self):
        vm, result = self.run_program(
            "NOP\n"
            "GET_PC r0\n"
            "MOVI r1, 0\n"
            "GET_PC r2\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(0), 2)
        self.assertEqual(vm.reg_read(2), 4)
        self.assertEqual(result.pc, 5)
        self.assertEqual(result.steps, 5)

    def test_jump_past_end(self):
        # Falling off the end reports VASM205 at the last executed instruction.
        expect_vas_error(
            self, "VASM205", lambda: execute("NOP\nNOP"), line=2, contains="outside"
        )
        # A trailing label is legal to assemble but jumping to it is past end.
        expect_vas_error(
            self,
            "VASM205",
            lambda: execute("JMP end\nend:\n"),
            line=1,
            contains="outside",
        )
        # Past-end via a jump is reported at the jump's line.
        expect_vas_error(
            self,
            "VASM205",
            lambda: execute("NOP\nJMP end\nend:\n"),
            line=2,
        )

    def test_set_pc_bounds_and_effect(self):
        expect_vas_error(
            self, "VASM205", lambda: execute("SET_PC 5\nHALT\n"), line=1
        )
        expect_vas_error(
            self, "VASM205", lambda: execute("SET_PC -1\nHALT\n"), line=1
        )
        vm = VM()
        result = vm.run(assemble("SET_PC 2\nNOP\nHALT\n"))
        self.assertTrue(result.halted)
        self.assertEqual(result.pc, 3)
        self.assertEqual(result.steps, 2)


class MemoryAndStackTests(unittest.TestCase):
    def run_program(self, source, **kwargs):
        vm = VM(**kwargs)
        result = vm.run(assemble(source))
        return vm, result

    def test_store_load_and_operand_order(self):
        vm, _ = self.run_program(
            "MOVI r0, 10\n"
            "MOVI r1, 42\n"
            "STORE [r0], r1\n"
            "LOAD r2, [r0]\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 42)
        self.assertEqual(vm.mem_read(10), 42)

        # Sources are read before the destination is written: STORE [r0], r0.
        vm, _ = self.run_program(
            "MOVI r0, 5\n"
            "STORE [r0], r0\n"
            "LOAD r1, [r0]\n"
            "HALT\n"
        )
        self.assertEqual(vm.mem_read(5), 5)
        self.assertEqual(vm.reg_read(1), 5)

        # LOAD r0, [r0] uses the old r0 as the address.
        vm, _ = self.run_program(
            "MOVI r0, 5\n"
            "MOVI r1, 7\n"
            "STORE [r0], r1\n"
            "LOAD r0, [r0]\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(0), 7)

    def test_memory_bounds(self):
        expect_vas_error(
            self,
            "VASM203",
            lambda: execute("MOVI r0, -1\nLOAD r1, [r0]\nHALT\n"),
            line=2,
            contains="read",
        )
        expect_vas_error(
            self,
            "VASM203",
            lambda: execute(
                "MOVI r0, 65536\nMOVI r1, 1\nSTORE [r0], r1\nHALT\n"
            ),
            line=3,
            contains="write",
        )
        vm, _ = self.run_program(
            "MOVI r0, 65535\n"
            "MOVI r1, 7\n"
            "STORE [r0], r1\n"
            "LOAD r2, [r0]\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(2), 7)
        self.assertEqual(vm.mem_read(65535), 7)

    def test_push_pop_and_sp(self):
        vm, result = self.run_program(
            "SET_SP 100\n"
            "MOVI r0, 7\n"
            "PUSH r0\n"
            "GET_SP r1\n"
            "POP r2\n"
            "GET_SP r3\n"
            "HALT\n"
        )
        self.assertEqual(vm.reg_read(1), 99)
        self.assertEqual(vm.reg_read(2), 7)
        self.assertEqual(vm.reg_read(3), 100)
        self.assertEqual(vm.mem_read(99), 7)
        self.assertEqual(vm.sp, 100)
        self.assertTrue(result.halted)

    def test_initial_sp_is_memory_size(self):
        vm, _ = self.run_program("GET_SP r0\nHALT\n")
        self.assertEqual(vm.reg_read(0), DEFAULT_MEMORY)
        vm, _ = self.run_program("GET_SP r0\nHALT\n", memory_size=512)
        self.assertEqual(vm.reg_read(0), 512)
        self.assertEqual(vm.sp, 512)

    def test_set_sp_bounds(self):
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute("SET_SP 65537\nHALT\n"),
            line=1,
            contains="stack pointer",
        )
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute("SET_SP -1\nHALT\n"),
            line=1,
            contains="stack pointer",
        )
        vm, _ = self.run_program("SET_SP 65536\nHALT\n")
        self.assertEqual(vm.sp, 65536)
        # Boundary with a small memory configuration.
        vm, _ = self.run_program(
            "SET_SP 512\nHALT\n", memory_size=512
        )
        self.assertEqual(vm.sp, 512)
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute("SET_SP 513\nHALT\n", memory_size=512),
            line=1,
        )

    def test_stack_overflow(self):
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute(
                "SET_SP 1\nPUSH r0\nPUSH r0\nHALT\n",
                memory_size=256,
                vector_table_base=0,
            ),
            line=3,
            contains="overflow",
        )
        # sp is left unchanged when the push faults.
        vm = VM(memory_size=256, vector_table_base=0)
        with self.assertRaises(VasError):
            vm.run(assemble("SET_SP 1\nPUSH r0\nPUSH r0\nHALT\n"))
        self.assertEqual(vm.sp, 0)

    def test_stack_underflow(self):
        expect_vas_error(
            self, "VASM201", lambda: execute("POP r0\nHALT\n"), line=1,
            contains="underflow",
        )
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute(
                "SET_SP 256\nPOP r0\nHALT\n",
                memory_size=256,
                vector_table_base=0,
            ),
            line=2,
            contains="underflow",
        )


class CallTests(unittest.TestCase):
    def test_call_ret(self):
        vm = VM()
        result = vm.run(
            assemble(
                "MOVI r0, 4\n"
                "CALL add5\n"
                "HALT\n"
                "add5: MOVI r1, 5\n"
                "ADD r0, r0, r1\n"
                "RET\n"
            )
        )
        self.assertEqual(vm.reg_read(0), 9)
        self.assertEqual(vm.reg_read(1), 5)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        self.assertEqual(result.steps, 6)
        self.assertTrue(result.halted)
        self.assertEqual(result.pc, 3)

    def test_nested_calls_restore_stack(self):
        vm = VM()
        result = vm.run(
            assemble(
                "CALL f1\n"
                "HALT\n"
                "f1: MOVI r0, 1\n"
                "CALL f2\n"
                "RET\n"
                "f2: MOVI r1, 2\n"
                "RET\n"
            )
        )
        self.assertEqual(vm.reg_read(0), 1)
        self.assertEqual(vm.reg_read(1), 2)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        # Return addresses remain in the popped stack slots.
        # CALL f2 is at index 3, so its pushed next pc is 4.
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 1)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 2), 4)
        self.assertEqual(result.steps, 7)
        self.assertEqual(result.pc, 2)

    def test_call_pushes_next_pc_and_sp_decrements(self):
        vm = VM()
        result = vm.run(
            assemble(
                "CALL probe\n"
                "HALT\n"
                "probe: GET_SP r0\n"
                "GET_PC r1\n"
                "RET\n"
            )
        )
        # Inside probe, sp = memory_size - 1 and the return address is 1.
        self.assertEqual(vm.reg_read(0), DEFAULT_MEMORY - 1)
        self.assertEqual(vm.reg_read(1), 4)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 1)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        self.assertTrue(result.halted)

    def test_call_stack_overflow(self):
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute(
                "SET_SP 0\nCALL f\nHALT\nf: RET\n",
                memory_size=256,
                vector_table_base=0,
            ),
            line=2,
            contains="overflow",
        )

    def test_ret_underflow(self):
        expect_vas_error(
            self, "VASM201", lambda: execute("RET\nHALT\n"), line=1,
            contains="underflow",
        )

    def test_ret_to_invalid_address(self):
        # A corrupted return address on the stack is rejected with VASM205.
        vm = VM()
        vm.load(assemble("RET\nHALT\n"))
        vm.set_sp(1)
        vm.mem_write(1, 99)
        expect_vas_error(self, "VASM205", lambda: vm.step(), line=1)


# ---------------------------------------------------------------------------
# Step limit and configuration
# ---------------------------------------------------------------------------


class StepLimitTests(unittest.TestCase):
    def test_step_limit_halts_infinite_loop(self):
        vm = VM(step_limit=10)
        program = assemble(
            "MOVI r0, 0\n"
            "loop: MOVI r1, 1\n"
            "ADD r0, r0, r1\n"
            "JMP loop\n"
        )
        expect_vas_error(self, "VASM204", lambda: vm.run(program), line=2,
                         contains="10")
        self.assertEqual(vm.steps, 10)
        self.assertEqual(vm.pc, 1)
        self.assertEqual(vm.reg_read(0), 3)
        self.assertFalse(vm.halted)

    def test_halt_counts_as_a_step(self):
        result = execute("HALT", step_limit=1)
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 1)
        self.assertEqual(result.pc, 1)

        result = execute("NOP\nHALT", step_limit=2)
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 2)

        expect_vas_error(
            self,
            "VASM204",
            lambda: execute("NOP\nHALT", step_limit=1),
            line=2,
            contains="1",
        )
        expect_vas_error(
            self,
            "VASM204",
            lambda: execute("HALT", step_limit=0),
            line=1,
        )

    def test_limit_fault_does_not_halt(self):
        vm = VM(step_limit=1)
        with self.assertRaises(VasError) as caught:
            vm.run(assemble("NOP\nHALT\n"))
        self.assertEqual(caught.exception.code, "VASM204")
        self.assertFalse(vm.halted)
        self.assertEqual(vm.steps, 1)
        self.assertEqual(vm.pc, 1)

    def test_step_by_step_limit(self):
        vm = VM(step_limit=2)
        vm.load(assemble("NOP\nNOP\nNOP\n"))
        self.assertFalse(vm.step().halted)
        self.assertEqual(vm.step().steps, 2)
        expect_vas_error(self, "VASM204", lambda: vm.step(), line=3)


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        vm = VM()
        self.assertEqual(vm.memory_size(), 65536)
        self.assertEqual(vm.register_count(), 16)
        self.assertEqual(vm.step_limit(), 1_000_000)
        self.assertEqual(len(vm.memory), 65536)
        self.assertEqual(len(vm.registers), 16)
        self.assertEqual(vm.sp, 65536)
        self.assertTrue(vm.is_privileged())
        self.assertFalse(vm.interrupts_enabled)
        self.assertFalse(vm.halted)
        self.assertEqual(vm.pc, 0)
        self.assertEqual(vm.steps, 0)

    def test_custom_configuration(self):
        vm = VM(memory_size=1024, register_count=8, step_limit=50)
        self.assertEqual(vm.memory_size(), 1024)
        self.assertEqual(vm.register_count(), 8)
        self.assertEqual(vm.step_limit(), 50)
        self.assertEqual(len(vm.memory), 1024)
        self.assertEqual(len(vm.registers), 8)
        self.assertEqual(vm.sp, 1024)

    def test_invalid_configuration_raises_value_error(self):
        bad = [
            {"memory_size": 256},
            {"memory_size": 511},
            {"memory_size": True},
            {"memory_size": "x"},
            {"vector_table_base": -1},
            {"vector_table_base": 0x100, "memory_size": 300},
            {"register_count": 0},
            {"register_count": -1},
            {"register_count": True},
            {"step_limit": -1},
            {"step_limit": 1.5},
            {"privilege_vector": 256},
            {"privilege_vector": -1},
            {"start_privileged": 1},
            {"interrupts_enabled": 0},
            {"symbols": [("f", lambda: 1)]},
            {"symbols": {"f": 5}},
            {"symbols": {5: lambda: 1}},
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    VM(**kwargs)

    def test_boundary_configurations_are_valid(self):
        VM(memory_size=512)  # default vector_table_base 0x100 -> 512 words
        VM(memory_size=256, vector_table_base=0)
        VM(register_count=1)
        VM(step_limit=0)
        VM(privilege_vector=0)
        VM(privilege_vector=255)

    def test_register_count_is_enforced_at_runtime(self):
        expect_vas_error(
            self, "VASM206", lambda: execute("MOVI r16, 1\nHALT\n"), line=1,
            contains="16",
        )
        expect_vas_error(
            self,
            "VASM206",
            lambda: execute("MOVI r0, 1\nADD r1, r0, r20\nHALT\n"),
            line=2,
        )
        vm = VM(register_count=20)
        result = vm.run(assemble("MOVI r19, 7\nHALT\n"))
        self.assertTrue(result.halted)
        self.assertEqual(vm.reg_read(19), 7)

    def test_memory_size_is_enforced_at_runtime(self):
        vm = VM(memory_size=512)
        vm.run(assemble("MOVI r0, 511\nMOVI r1, 3\nSTORE [r0], r1\nHALT\n"))
        self.assertEqual(vm.mem_read(511), 3)
        expect_vas_error(
            self,
            "VASM203",
            lambda: execute(
                "MOVI r0, 512\nMOVI r1, 1\nSTORE [r0], r1\nHALT\n",
                memory_size=512,
            ),
            line=3,
        )


# ---------------------------------------------------------------------------
# Privilege and traps
# ---------------------------------------------------------------------------


class PrivilegeTests(unittest.TestCase):
    def test_default_start_privileged(self):
        self.assertTrue(VM().is_privileged())
        self.assertTrue(VM().privileged)
        self.assertFalse(VM(start_privileged=False).is_privileged())
        result = execute("HALT\n")
        self.assertTrue(result.halted)
        self.assertTrue(result.privileged)
        # Unprivileged HALT faults (covered in PrivilegeTests).
        expect_vas_error(
            self,
            "VASM210",
            lambda: execute("HALT\n", start_privileged=False),
            line=1,
            contains="HALT",
        )

    def test_priv_off_then_priv_on_faults(self):
        vm = VM()
        vm.load(assemble("PRIV_OFF\nPRIV_ON\nHALT\n"))
        first = vm.step()
        self.assertFalse(first.halted)
        self.assertEqual(first.pc, 1)
        self.assertEqual(first.steps, 1)
        self.assertFalse(first.privileged)
        err = expect_vas_error(
            self,
            "VASM210",
            lambda: vm.step(),
            line=2,
            contains="PRIV_ON",
        )
        self.assertIn("requires privileged mode", err.message)
        self.assertTrue(str(err).startswith("line 2: "))
        self.assertEqual(err.code, "VASM210")
        # The faulting instruction was not executed and did not count.
        self.assertFalse(vm.privileged)
        self.assertFalse(vm.halted)
        self.assertEqual(vm.steps, 1)
        # PC stays on the faulting instruction.
        self.assertEqual(vm.pc, 1)

    def test_each_privileged_instruction_traps_without_handler(self):
        privileged_programs = [
            ("SET_SP 10", "SET_SP"),
            ("SET_PC 0", "SET_PC"),
            ("PRIV_ON", "PRIV_ON"),
            ("PRIV_OFF", "PRIV_OFF"),
            ("CALL_LK some_symbol", "CALL_LK"),
            ("IRET", "IRET"),
            ("EI", "EI"),
            ("DI", "DI"),
            ("HALT", "HALT"),
        ]
        for source, mnemonic in privileged_programs:
            with self.subTest(mnemonic=mnemonic):
                vm = VM(start_privileged=False)
                err = expect_vas_error(
                    self,
                    "VASM210",
                    lambda src=source, machine=vm: machine.run(assemble(src)),
                    line=1,
                    contains=mnemonic,
                )
                self.assertIn("requires privileged mode", err.message)
                self.assertFalse(vm.halted)
                self.assertEqual(vm.steps, 0)

    def test_int_allowed_unprivileged_and_frame_layout(self):
        vm = VM()
        vm.load(
            assemble(
                "PRIV_OFF\n"
                "INT 1\n"
                "HALT\n"
                "HALT\n"
            )
        )
        vm.set_interrupt_handler(1, 3)
        first = vm.step()  # PRIV_OFF
        self.assertFalse(first.privileged)
        self.assertEqual(first.steps, 1)

        second = vm.step()  # INT 1 while unprivileged is allowed
        self.assertFalse(second.halted)
        self.assertEqual(second.pc, 3)
        self.assertEqual(second.steps, 2)
        self.assertTrue(second.privileged)
        self.assertFalse(second.interrupts_enabled)
        self.assertEqual(vm.sp, DEFAULT_MEMORY - 2)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 2)  # return pc
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 2), 0)  # flags: prev priv 0, IF 0

        final = vm.step()  # handler HALT
        self.assertTrue(final.halted)
        self.assertEqual(final.pc, 4)
        self.assertEqual(final.steps, 3)

    def test_int_unregistered_vector(self):
        vm = VM()
        vm.load(assemble("INT 1\nHALT\n"))
        err = expect_vas_error(
            self, "VASM207", lambda: vm.run(), line=1, contains="unregistered"
        )
        self.assertIn("1", err.message)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)

    def test_privilege_trap_handler_and_iret_returns_past_fault(self):
        source = (
            "PRIV_OFF\n"         # 0 line 1
            "SET_SP 1234\n"      # 1 line 2  (privileged -> trap)
            "HALT\n"             # 2 line 3
            "GET_SP r1\n"        # 3 line 4  handler
            "MOVI r2, 1\n"       # 4 line 5
            "STORE [r1], r2\n"   # 5 line 6  set saved privileged flag
            "MOVI r7, 42\n"      # 6 line 7
            "IRET\n"             # 7 line 8
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(13, 3)

        first = vm.step()  # PRIV_OFF
        self.assertFalse(first.privileged)
        self.assertEqual(first.steps, 1)

        # Second step delivers the privilege trap instead of executing SET_SP.
        trap = vm.step()
        self.assertFalse(trap.halted)
        self.assertEqual(trap.pc, 3)
        self.assertEqual(trap.steps, 1)  # traps do not count as steps
        self.assertTrue(trap.privileged)
        self.assertFalse(trap.interrupts_enabled)
        self.assertEqual(vm.sp, DEFAULT_MEMORY - 2)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 2)  # return = next pc
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 2), 0)  # saved flags

        final = vm.resume()
        self.assertTrue(final.halted)
        self.assertEqual(final.pc, 3)
        self.assertEqual(final.steps, 7)  # PRIV_OFF + 5 handler ops + HALT
        self.assertTrue(final.privileged)
        self.assertFalse(final.interrupts_enabled)
        # IRET returned to pc 2 (past the faulting SET_SP), so sp was never 1234.
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        self.assertEqual(vm.reg_read(1), DEFAULT_MEMORY - 2)
        self.assertEqual(vm.reg_read(2), 1)
        self.assertEqual(vm.reg_read(7), 42)

    def test_custom_privilege_vector(self):
        # EI at line 1 faults (unprivileged); handler at address 3 HALTs.
        program = assemble("EI\nHALT\nNOP\nHALT\n")
        vm = VM(privilege_vector=7, start_privileged=False)
        vm.load(program)
        vm.set_interrupt_handler(7, 3)
        first = vm.step()
        self.assertFalse(first.halted)
        self.assertEqual(first.pc, 3)
        self.assertEqual(first.steps, 0)
        self.assertTrue(first.privileged)
        self.assertFalse(first.interrupts_enabled)
        self.assertEqual(vm.sp, DEFAULT_MEMORY - 2)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 1)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 2), 0)
        final = vm.step()
        self.assertTrue(final.halted)
        self.assertEqual(final.pc, 4)
        self.assertEqual(final.steps, 1)

        # With the default vector 13, a handler registered for vector 7 is not
        # consulted and the violation is fatal.
        vm = VM(start_privileged=False)
        vm.load(assemble("EI\nHALT\nNOP\nHALT\n"))
        vm.set_interrupt_handler(7, 3)
        expect_vas_error(self, "VASM210", lambda: vm.run(), line=1, contains="EI")

    def test_trap_handler_out_of_range(self):
        # Set vector 13 (0x10D = 269) to a bogus handler address via STORE.
        source = (
            "MOVI r0, 269\n"
            "MOVI r1, 99\n"
            "STORE [r0], r1\n"
            "PRIV_OFF\n"
            "PRIV_ON\n"
            "HALT\n"
        )
        expect_vas_error(
            self,
            "VASM205",
            lambda: execute(source),
            line=5,
            contains="handler address 99",
        )


# ---------------------------------------------------------------------------
# Interrupts
# ---------------------------------------------------------------------------


class InterruptTests(unittest.TestCase):
    def test_inject_not_delivered_while_if_disabled(self):
        vm = VM()
        vm.load(assemble("NOP\nNOP\nHALT\n"))
        vm.inject_interrupt(1)
        result = vm.run()
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 3)

    def test_ei_di_toggle_if(self):
        vm = VM()
        vm.load(assemble("EI\nDI\nHALT\n"))
        self.assertTrue(vm.step().interrupts_enabled)
        self.assertFalse(vm.step().interrupts_enabled)
        result = vm.step()
        self.assertTrue(result.halted)
        self.assertFalse(result.interrupts_enabled)

    def test_pending_interrupt_delivered_after_ei(self):
        source = (
            "EI\n"            # 0 line 1
            "NOP\n"           # 1 line 2
            "NOP\n"           # 2 line 3
            "HALT\n"          # 3 line 4
            "NOP\n"           # 4 line 5
            "MOVI r5, 9\n"    # 5 line 6  handler
            "IRET\n"          # 6 line 7
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(3, 5)
        vm.inject_interrupt(3)

        step1 = vm.step()  # EI; pending stays queued (IF was false at boundary)
        self.assertTrue(step1.interrupts_enabled)
        self.assertEqual(step1.pc, 1)
        self.assertEqual(step1.steps, 1)

        # Next boundary: pending interrupt is delivered instead of the NOP.
        step2 = vm.step()
        self.assertFalse(step2.halted)
        self.assertEqual(step2.pc, 5)
        self.assertEqual(step2.steps, 1)  # delivery does not count
        self.assertTrue(step2.privileged)
        self.assertFalse(step2.interrupts_enabled)
        self.assertEqual(vm.sp, DEFAULT_MEMORY - 2)
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 1), 1)  # return pc
        self.assertEqual(vm.mem_read(DEFAULT_MEMORY - 2), 3)  # flags: priv=1, IF=1

        final = vm.resume()
        self.assertTrue(final.halted)
        self.assertEqual(final.pc, 4)
        self.assertEqual(final.steps, 6)  # EI + handler(2) + NOP + NOP + HALT
        self.assertTrue(final.privileged)
        self.assertTrue(final.interrupts_enabled)
        self.assertEqual(vm.reg_read(5), 9)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)

    def test_pending_interrupt_delivered_in_resume(self):
        source = (
            "EI\n"
            "NOP\n"
            "HALT\n"
            "MOVI r5, 9\n"
            "IRET\n"
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(0, 3)
        vm.inject_interrupt(0)
        final = vm.run()
        self.assertTrue(final.halted)
        self.assertEqual(final.pc, 3)
        self.assertEqual(final.steps, 5)
        self.assertEqual(vm.reg_read(5), 9)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)

    def test_delivery_happens_before_the_instruction(self):
        source = (
            "EI\n"            # 0
            "MOVI r0, 1\n"    # 1
            "HALT\n"          # 2
            "MOVI r0, 9\n"    # 3 handler
            "IRET\n"          # 4
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(0, 3)
        vm.inject_interrupt(0)
        final = vm.run()
        self.assertTrue(final.halted)
        # Handler ran first (r0=9), then MOVI r0, 1 overwrote it.
        self.assertEqual(vm.reg_read(0), 1)
        self.assertEqual(final.steps, 5)

    def test_interrupt_queue_is_fifo(self):
        source = (
            "EI\n"           # 0
            "NOP\n"          # 1
            "NOP\n"          # 2
            "HALT\n"         # 3
            "MOVI r1, 1\n"   # 4 h1 (vector 1)
            "IRET\n"         # 5
            "MOV r2, r1\n"   # 6 h2 (vector 2)
            "IRET\n"         # 7
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(1, 4)
        vm.set_interrupt_handler(2, 6)
        vm.inject_interrupt(1)
        vm.inject_interrupt(2)
        final = vm.run()
        self.assertTrue(final.halted)
        self.assertEqual(vm.reg_read(1), 1)
        # FIFO: vector 1 ran first (r1=1), so vector 2 observed r2=1.
        self.assertEqual(vm.reg_read(2), 1)
        self.assertEqual(final.pc, 4)
        self.assertEqual(final.steps, 8)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)

    def test_inject_while_disabled_waits_for_ei(self):
        source = (
            "NOP\n"          # 0
            "EI\n"           # 1
            "NOP\n"          # 2
            "HALT\n"         # 3
            "MOVI r6, 1\n"   # 4 handler for vector 0
            "IRET\n"         # 5
        )
        vm = VM()
        vm.load(assemble(source))
        vm.set_interrupt_handler(0, 4)
        vm.inject_interrupt(0)
        first = vm.step()  # NOP
        self.assertEqual(first.steps, 1)
        self.assertEqual(first.pc, 1)
        second = vm.step()  # EI; still no delivery during EI itself
        self.assertEqual(second.pc, 2)
        self.assertEqual(second.steps, 2)
        self.assertTrue(second.interrupts_enabled)
        third = vm.step()  # delivery before NOP at pc 2
        self.assertEqual(third.pc, 4)
        self.assertEqual(third.steps, 2)
        final = vm.resume()
        self.assertTrue(final.halted)
        self.assertEqual(vm.reg_read(6), 1)
        self.assertEqual(final.pc, 4)
        self.assertEqual(final.steps, 6)

    def test_inject_validates_vector(self):
        vm = VM()
        expect_vas_error(
            self, "VASM207", lambda: vm.inject_interrupt(256), line=1,
            contains="256",
        )
        expect_vas_error(self, "VASM207", lambda: vm.inject_interrupt(-1), line=1)
        with self.assertRaises(ValueError):
            vm.inject_interrupt("x")  # type: ignore[arg-type]
        # After a program halts, API errors use the last executed line.
        vm.run(assemble("NOP\nHALT\n"))
        expect_vas_error(self, "VASM207", lambda: vm.inject_interrupt(300), line=2)

    def test_queue_capacity(self):
        vm = VM()
        for vector in range(256):
            vm.inject_interrupt(vector % 256)
        expect_vas_error(
            self, "VASM212", lambda: vm.inject_interrupt(0), line=1,
            contains="256",
        )

    def test_load_clears_pending_interrupts(self):
        vm = VM()
        vm.inject_interrupt(0)
        vm.load(assemble("EI\nNOP\nHALT\n"))
        # Vector 0 is unregistered; if the stale pending interrupt survived,
        # delivery would raise VASM207.
        result = vm.run()
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 3)

    def test_unregistered_vector_on_delivery(self):
        vm = VM()
        vm.load(assemble("EI\nNOP\nHALT\n"))
        vm.inject_interrupt(4)
        first = vm.step()  # EI executes; IF was false at the boundary
        self.assertEqual(first.pc, 1)
        self.assertTrue(first.interrupts_enabled)
        self.assertEqual(first.steps, 1)
        # Next boundary: vector 4 is unregistered -> VASM207 at the NOP's line.
        expect_vas_error(
            self, "VASM207", lambda: vm.step(), line=2, contains="unregistered"
        )

    def test_handler_written_by_assembly_store(self):
        source = (
            "MOVI r0, 258\n"   # 0  0x102 = vector 2
            "MOVI r1, 6\n"     # 1
            "STORE [r0], r1\n" # 2
            "EI\n"             # 3
            "NOP\n"            # 4
            "HALT\n"           # 5
            "MOVI r9, 7\n"     # 6 handler
            "IRET\n"           # 7
        )
        vm = VM()
        vm.load(assemble(source))
        vm.inject_interrupt(2)
        final = vm.run()
        self.assertTrue(final.halted)
        self.assertEqual(vm.reg_read(9), 7)
        self.assertEqual(final.pc, 6)
        self.assertEqual(final.steps, 8)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)

    def test_handler_out_of_range_raises_vasm205(self):
        source = (
            "MOVI r0, 257\n"   # 0x101 = vector 1
            "MOVI r1, 99\n"
            "STORE [r0], r1\n"
            "INT 1\n"          # line 4
            "HALT\n"
        )
        expect_vas_error(
            self, "VASM205", lambda: execute(source), line=4,
            contains="handler address 99",
        )

    def test_set_interrupt_handler_validation_and_memory(self):
        vm = VM()
        vm.load(assemble("NOP\nNOP\nHALT\n"))
        vm.set_interrupt_handler(5, 2)
        self.assertEqual(vm.mem_read(0x100 + 5), 2)
        vm.set_interrupt_handler(5, 0)  # unregister
        self.assertEqual(vm.mem_read(0x100 + 5), 0)

        expect_vas_error(
            self, "VASM207", lambda: vm.set_interrupt_handler(256, 0), line=1
        )
        expect_vas_error(
            self, "VASM207", lambda: vm.set_interrupt_handler(-1, 0), line=1
        )
        with self.assertRaises(ValueError):
            vm.set_interrupt_handler("x", 0)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            vm.set_interrupt_handler(0, "x")  # type: ignore[arg-type]

        # The handler address is only checked when entered: setting a bogus
        # address succeeds, and INT then raises VASM205 at the INT line.
        vm.load(assemble("INT 1\nHALT\n"))
        vm.set_interrupt_handler(1, 99)
        self.assertEqual(vm.mem_read(0x100 + 1), 99)
        expect_vas_error(
            self,
            "VASM205",
            lambda: vm.run(),
            line=1,
            contains="handler address 99",
        )

        # Setting a handler needs no program; the next load() clears memory.
        fresh = VM()
        fresh.set_interrupt_handler(1, 5)
        self.assertEqual(fresh.mem_read(0x100 + 1), 5)
        fresh.load(assemble("HALT\n"))
        self.assertEqual(fresh.mem_read(0x100 + 1), 0)


# ---------------------------------------------------------------------------
# CALL_LK and exported symbols
# ---------------------------------------------------------------------------


class CallLarkinTests(unittest.TestCase):
    def test_export_callback_int_goes_to_r0(self):
        calls = []
        vm = VM()
        vm.export("answer", lambda: (calls.append(1), 42)[1])
        result = vm.run(assemble("MOVI r0, 100\nCALL_LK answer\nHALT\n"))
        self.assertTrue(result.halted)
        self.assertEqual(vm.reg_read(0), 42)
        self.assertEqual(calls, [1])
        self.assertEqual(result.steps, 3)

    def test_non_int_results_are_ignored(self):
        vm = VM()
        vm.export("returns_none", lambda: None)
        vm.export("returns_str", lambda: "text")
        vm.export("returns_bool", lambda: True)
        vm.export("returns_float", lambda: 1.5)
        vm.export("returns_list", lambda: [1])
        program = assemble(
            "MOVI r0, 100\n"
            "CALL_LK returns_none\n"
            "CALL_LK returns_str\n"
            "CALL_LK returns_bool\n"
            "CALL_LK returns_float\n"
            "CALL_LK returns_list\n"
            "HALT\n"
        )
        vm.run(program)
        self.assertEqual(vm.reg_read(0), 100)

    def test_returned_int_is_wrapped_to_64_bits(self):
        vm = VM()
        vm.export("big", lambda: (1 << 63) + 5)
        vm.run(assemble("CALL_LK big\nHALT\n"))
        self.assertEqual(vm.reg_read(0), -(1 << 63) + 5)

    def test_symbols_constructor_argument(self):
        vm = VM(symbols={"five": lambda: 5})
        vm.run(assemble("CALL_LK five\nHALT\n"))
        self.assertEqual(vm.reg_read(0), 5)
        vm.export("five", lambda: 6)  # export overrides
        vm.run(assemble("CALL_LK five\nHALT\n"))
        self.assertEqual(vm.reg_read(0), 6)

    def test_export_validation(self):
        vm = VM()
        with self.assertRaises(ValueError):
            vm.export(5, lambda: 1)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            vm.export("f", 5)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            VM(symbols="nope")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            VM(symbols={5: lambda: 1})  # type: ignore[dict-item]
        # Any string (including the empty one, which assembly cannot name) is
        # an acceptable symbol key.
        vm.export("", lambda: 1)
        self.assertEqual(vm.call_larkin(""), 1)

    def test_missing_symbol(self):
        err = expect_vas_error(
            self,
            "VASM211",
            lambda: execute("NOP\nCALL_LK nobody\nHALT\n"),
            line=2,
            contains="unknown Larkin symbol",
        )
        self.assertIn("nobody", err.message)

    def test_callback_exception_becomes_vasm211(self):
        def boom():
            raise RuntimeError("exploded")

        vm = VM()
        vm.export("boom", boom)
        err = expect_vas_error(
            self,
            "VASM211",
            lambda: vm.run(assemble("NOP\nCALL_LK boom\nHALT\n")),
            line=2,
        )
        self.assertIn("boom", err.message)
        self.assertIn("exploded", err.message)
        self.assertIn("failed", err.message)
        self.assertIsInstance(err.__cause__, RuntimeError)
        self.assertTrue(str(err).startswith("line 2: "))

    def test_privilege_checked_before_lookup(self):
        expect_vas_error(
            self,
            "VASM210",
            lambda: execute("CALL_LK nobody\nHALT\n", start_privileged=False),
            line=1,
            contains="CALL_LK",
        )

    def test_call_larkin_direct_api(self):
        vm = VM()
        vm.export("seven", lambda: 7)
        vm.export("text", lambda: "hello")
        self.assertEqual(vm.call_larkin("seven"), 7)
        self.assertEqual(vm.call_larkin("text"), "hello")
        expect_vas_error(
            self, "VASM211", lambda: vm.call_larkin("missing"), line=1
        )
        with self.assertRaises(ValueError):
            vm.call_larkin(5)  # type: ignore[arg-type]

    def test_call_larkin_propagates_callback_exceptions(self):
        vm = VM()
        vm.export("bad", lambda: (_ for _ in ()).throw(ValueError("nope")))
        with self.assertRaises(ValueError):
            vm.call_larkin("bad")

    def test_call_larkin_error_line_after_halt(self):
        vm = VM()
        vm.run(assemble("NOP\nNOP\nHALT\n"))
        expect_vas_error(
            self, "VASM211", lambda: vm.call_larkin("missing"), line=3
        )

    def test_halt_via_active_vm_from_callback(self):
        seen = []
        vm = VM()

        def stopper():
            active = current_active()
            seen.append(active)
            active.halt()

        vm.export("stopper", stopper)
        result = vm.run(assemble("CALL_LK stopper\nMOVI r0, 99\nHALT\n"))
        self.assertEqual(seen, [vm])
        self.assertIsNone(current_active())
        self.assertTrue(result.halted)
        self.assertEqual(result.pc, 1)
        self.assertEqual(result.steps, 1)
        self.assertEqual(vm.reg_read(0), 0)

    def test_callback_can_use_api_on_active_vm(self):
        vm = VM(symbols={"writer": lambda: None})
        vm.export("writer", lambda: current_active().reg_write(3, 77))
        vm.run(assemble("CALL_LK writer\nHALT\n"))
        self.assertEqual(vm.reg_read(3), 77)

    def test_exported_symbols_survive_load(self):
        vm = VM()
        vm.export("f", lambda: 5)
        vm.load(assemble("HALT\n"))
        vm.run(assemble("CALL_LK f\nHALT\n"))
        self.assertEqual(vm.reg_read(0), 5)

    def test_step_activates_vm_for_callbacks(self):
        seen = []
        vm = VM()
        vm.export("probe", lambda: seen.append(current_active()))
        vm.load(assemble("CALL_LK probe\nHALT\n"))
        self.assertIsNone(current_active())
        vm.step()
        self.assertEqual(seen, [vm])
        self.assertIsNone(current_active())


# ---------------------------------------------------------------------------
# API primitives, state and lifecycle
# ---------------------------------------------------------------------------


class ApiPrimitiveTests(unittest.TestCase):
    def setUp(self):
        while current_active() is not None:
            pop_active()
        reset_thread_vm()

    def tearDown(self):
        while current_active() is not None:
            pop_active()
        reset_thread_vm()

    def test_load_resets_execution_state(self):
        vm = VM()
        vm.export("f", lambda: 5)
        vm.run(
            assemble(
                "MOVI r0, 5\n"
                "MOVI r1, 10\n"
                "STORE [r1], r0\n"
                "HALT\n"
            )
        )
        self.assertEqual(vm.reg_read(0), 5)
        self.assertEqual(vm.mem_read(10), 5)
        self.assertTrue(vm.halted)

        second = assemble("MOVI r1, 7\nHALT\n")
        vm.load(second)
        self.assertEqual(vm.pc, 0)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        self.assertFalse(vm.halted)
        self.assertEqual(vm.steps, 0)
        self.assertTrue(vm.privileged)
        self.assertFalse(vm.interrupts_enabled)
        self.assertEqual(vm.registers, [0] * 16)
        self.assertEqual(vm.memory[10], 0)
        self.assertEqual(vm.mem_read(10), 0)
        result = vm.run()
        self.assertTrue(result.halted)
        self.assertEqual(vm.reg_read(1), 7)
        # Symbols stay exported across load().
        vm.run(assemble("CALL_LK f\nHALT\n"))
        self.assertEqual(vm.reg_read(0), 5)

    def test_load_and_run_type_errors(self):
        vm = VM()
        with self.assertRaises(TypeError):
            vm.load("HALT")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            vm.run("HALT")  # type: ignore[arg-type]

    def test_step_resume_run_without_program(self):
        vm = VM()
        expect_vas_error(self, "VASM209", lambda: vm.step(), line=1)
        expect_vas_error(self, "VASM209", lambda: vm.resume(), line=1)
        expect_vas_error(self, "VASM209", lambda: vm.run(), line=1)
        expect_vas_error(self, "VASM209", lambda: vm.run(None), line=1)

    def test_step_one_instruction_and_halted_unchanged(self):
        vm = VM()
        vm.load(assemble("MOVI r0, 1\nHALT\n"))
        first = vm.step()
        self.assertFalse(first.halted)
        self.assertEqual(first.pc, 1)
        self.assertEqual(first.steps, 1)
        second = vm.step()
        self.assertTrue(second.halted)
        self.assertEqual(second.pc, 2)
        self.assertEqual(second.steps, 2)
        third = vm.step()
        self.assertEqual(third, second)
        # Halted VM returns the same result even once the step limit is reached.
        limited = VM(step_limit=2)
        limited.run(assemble("MOVI r0, 1\nHALT\n"))
        again = limited.step()
        self.assertTrue(again.halted)
        self.assertEqual(again.steps, 2)

    def test_run_without_argument_continues_halted_program(self):
        vm = VM()
        program = assemble("MOVI r0, 1\nHALT\n")
        first = vm.run(program)
        second = vm.run()
        self.assertEqual(first, second)
        self.assertEqual(vm.steps, 2)
        self.assertEqual(vm.reg_read(0), 1)

    def test_halt_api(self):
        vm = VM()
        vm.load(assemble("MOVI r0, 1\nHALT\n"))
        vm.halt()
        self.assertTrue(vm.halted)
        result = vm.step()
        self.assertTrue(result.halted)
        self.assertEqual(result.pc, 0)
        self.assertEqual(result.steps, 0)
        self.assertEqual(vm.reg_read(0), 0)

    def test_sp_primitives(self):
        vm = VM()
        self.assertEqual(vm.get_sp(), DEFAULT_MEMORY)
        vm.set_sp(100)
        self.assertEqual(vm.get_sp(), 100)
        vm.set_sp(DEFAULT_MEMORY)
        self.assertEqual(vm.sp, DEFAULT_MEMORY)
        expect_vas_error(
            self, "VASM201", lambda: vm.set_sp(DEFAULT_MEMORY + 1), line=1
        )
        expect_vas_error(self, "VASM201", lambda: vm.set_sp(-1), line=1)
        with self.assertRaises(ValueError):
            vm.set_sp("x")  # type: ignore[arg-type]

    def test_pc_primitives(self):
        vm = VM()
        self.assertEqual(vm.get_pc(), 0)
        expect_vas_error(self, "VASM209", lambda: vm.set_pc(0), line=1)
        vm.load(assemble("; comment\nNOP\nNOP\nHALT\n"))
        vm.set_pc(2)
        self.assertEqual(vm.get_pc(), 2)
        # pc now points at the HALT, which is on source line 4.
        expect_vas_error(self, "VASM205", lambda: vm.set_pc(4), line=4)
        expect_vas_error(self, "VASM205", lambda: vm.set_pc(-1), line=4)
        with self.assertRaises(ValueError):
            vm.set_pc(True)  # type: ignore[arg-type]

    def test_privileged_primitives(self):
        vm = VM()
        self.assertTrue(vm.is_privileged())
        vm.set_privileged(False)
        self.assertFalse(vm.is_privileged())
        self.assertFalse(vm.privileged)
        vm.set_privileged(True)
        self.assertTrue(vm.is_privileged())
        with self.assertRaises(ValueError):
            vm.set_privileged(1)  # type: ignore[arg-type]

    def test_memory_primitives(self):
        vm = VM()
        vm.mem_write(5, (1 << 63) + 5)
        self.assertEqual(vm.mem_read(5), -(1 << 63) + 5)
        vm.mem_write(5, -1)
        self.assertEqual(vm.mem_read(5), -1)
        expect_vas_error(self, "VASM203", lambda: vm.mem_read(-1), line=1)
        expect_vas_error(
            self, "VASM203", lambda: vm.mem_read(DEFAULT_MEMORY), line=1
        )
        expect_vas_error(
            self,
            "VASM203",
            lambda: vm.mem_write(DEFAULT_MEMORY, 1),
            line=1,
        )
        with self.assertRaises(ValueError):
            vm.mem_read("x")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            vm.mem_write(0, "x")  # type: ignore[arg-type]

    def test_register_primitives(self):
        vm = VM()
        vm.reg_write(0, -1)
        self.assertEqual(vm.reg_read(0), -1)
        vm.reg_write(0, (1 << 64) + 5)
        self.assertEqual(vm.reg_read(0), 5)
        vm.reg_write(15, 9)
        self.assertEqual(vm.reg_read(15), 9)
        expect_vas_error(self, "VASM206", lambda: vm.reg_read(16), line=1)
        expect_vas_error(self, "VASM206", lambda: vm.reg_read(-1), line=1)
        expect_vas_error(self, "VASM206", lambda: vm.reg_write(16, 1), line=1)
        with self.assertRaises(ValueError):
            vm.reg_read("x")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            vm.reg_write(0, "x")  # type: ignore[arg-type]

    def test_api_error_lines(self):
        vm = VM()
        vm.load(assemble("; comment line 1\nNOP\nHALT\n"))
        # Before stepping, the current instruction is the NOP on line 2.
        expect_vas_error(self, "VASM205", lambda: vm.set_pc(9), line=2)
        expect_vas_error(self, "VASM203", lambda: vm.mem_read(999999), line=2)
        expect_vas_error(self, "VASM206", lambda: vm.reg_read(99), line=2)
        expect_vas_error(self, "VASM201", lambda: vm.set_sp(999999), line=2)
        vm.run()
        # After HALT, the last executed instruction is the HALT on line 3.
        expect_vas_error(self, "VASM203", lambda: vm.mem_read(999999), line=3)
        expect_vas_error(self, "VASM206", lambda: vm.reg_read(99), line=3)
        expect_vas_error(self, "VASM201", lambda: vm.set_sp(999999), line=3)
        expect_vas_error(self, "VASM211", lambda: vm.call_larkin("nope"), line=3)
        expect_vas_error(self, "VASM207", lambda: vm.inject_interrupt(999), line=3)

    def test_execute_forwards_vm_kwargs(self):
        expect_vas_error(
            self,
            "VASM201",
            lambda: execute(
                "SET_SP 1\nPUSH r0\nPUSH r0\nHALT\n",
                memory_size=256,
                vector_table_base=0,
            ),
            line=3,
        )
        result = execute(
            "MOVI r0, 1\nHALT\n", register_count=4, step_limit=10
        )
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 2)

    def test_execute_symbols_kwarg(self):
        result = execute("CALL_LK f\nHALT\n", symbols={"f": lambda: 3})
        self.assertTrue(result.halted)
        self.assertEqual(result.steps, 2)


# ---------------------------------------------------------------------------
# Active-VM stack, thread VM and program registry
# ---------------------------------------------------------------------------


class SupportApiTests(unittest.TestCase):
    def setUp(self):
        while current_active() is not None:
            pop_active()
        reset_thread_vm()

    def tearDown(self):
        while current_active() is not None:
            pop_active()
        reset_thread_vm()

    def test_active_vm_stack(self):
        first = VM()
        second = VM()
        self.assertIsNone(current_active())
        push_active(first)
        self.assertIs(current_active(), first)
        push_active(second)
        self.assertIs(current_active(), second)
        self.assertIs(pop_active(), second)
        self.assertIs(current_active(), first)
        self.assertIs(pop_active(), first)
        self.assertIsNone(current_active())
        self.assertIsNone(pop_active())
        with self.assertRaises(TypeError):
            push_active("not a vm")  # type: ignore[arg-type]

    def test_activate_context_manager(self):
        first = VM()
        second = VM()
        with activate(first):
            self.assertIs(current_active(), first)
            with activate(second):
                self.assertIs(current_active(), second)
            self.assertIs(current_active(), first)
        self.assertIsNone(current_active())
        token = activate(first)
        with self.assertRaises(RuntimeError):
            with token:
                self.assertIs(current_active(), first)
                raise RuntimeError("boom")
        self.assertIsNone(current_active())

    def test_thread_vm_is_lazy_and_per_thread(self):
        self.assertIsNone(current_active())
        default = thread_vm()
        self.assertIsInstance(default, VM)
        self.assertIs(thread_vm(), default)
        self.assertEqual(default.memory_size(), 65536)
        self.assertEqual(default.register_count(), 16)

        box = {}

        def worker():
            box["vm"] = thread_vm()

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        self.assertIsInstance(box["vm"], VM)
        self.assertIsNot(box["vm"], default)

        reset_thread_vm()
        fresh = thread_vm()
        self.assertIsNot(fresh, default)

    def test_set_thread_vm(self):
        custom = VM(memory_size=512, register_count=4, step_limit=20)
        set_thread_vm(custom)
        self.assertIs(thread_vm(), custom)
        with self.assertRaises(TypeError):
            set_thread_vm("nope")  # type: ignore[arg-type]
        reset_thread_vm()
        self.assertIsNot(thread_vm(), custom)

    def test_program_handle_registry(self):
        first = assemble("HALT\n")
        second = assemble("NOP\nHALT\n")
        handle_a = register_program(first)
        handle_b = register_program(second)
        self.assertIsInstance(handle_a, int)
        self.assertGreater(handle_b, handle_a)
        self.assertIs(lookup_program(handle_a), first)
        self.assertIs(lookup_program(handle_b), second)
        with self.assertRaises(KeyError):
            lookup_program(10 ** 9)
        with self.assertRaises(TypeError):
            register_program("HALT")  # type: ignore[arg-type]

    def test_program_registry_is_thread_safe_for_unique_handles(self):
        program = assemble("HALT\n")
        handles = []
        lock = threading.Lock()

        def worker():
            local = [register_program(program) for _ in range(20)]
            with lock:
                handles.extend(local)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(handles), 80)
        self.assertEqual(len(set(handles)), 80)
        for handle in handles:
            self.assertIs(lookup_program(handle), program)


class ErrorTypeTests(unittest.TestCase):
    def test_vas_error_attributes_and_str(self):
        err = VasError("VASM101", "boom", 7)
        self.assertEqual(err.code, "VASM101")
        self.assertEqual(err.line, 7)
        self.assertEqual(err.message, "boom")
        self.assertEqual(str(err), "line 7: boom")
        self.assertTrue(str(err).startswith("line 7: "))
        with self.assertRaises(VasError) as caught:
            raise err
        self.assertIs(caught.exception, err)

    def test_step_result_fields(self):
        result = execute("MOVI r0, 1\nHALT\n")
        self.assertIsInstance(result, StepResult)
        self.assertEqual(
            (result.halted, result.pc, result.steps, result.privileged,
             result.interrupts_enabled),
            (True, 2, 2, True, False),
        )
        self.assertEqual(result, StepResult(True, 2, 2, True, False))


if __name__ == "__main__":
    unittest.main()

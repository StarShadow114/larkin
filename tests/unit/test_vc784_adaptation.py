"""Unit tests for the VC784 adaptation agreement (VC784-ADAPT-001 r1p0).

Static assertions for acceptance items A1–A8 plus the clause 1 interface
lock: the VAS-side documents, CI assets and the `vas::` public API must keep
the bridge contract stable.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class AdaptationStatementTests(unittest.TestCase):
    """A1, A4, A7."""

    def test_version_floor_in_every_statement(self) -> None:
        for path in (
            "libraries/VirtualASM/README.md",
            "VASM_SPEC.md",
            "docs/en/vas/adaptation.md",
            "docs/zh/vas/adaptation.md",
            "docs/en/version/v0.2.5.md",
            "docs/zh/version/v0.2.5.md",
            "README.md",
        ):
            with self.subTest(path=path):
                self.assertIn("vc784 >= 1.0.2", read(path), path)

    def test_attribution_and_independence(self) -> None:
        statement = read("libraries/VirtualASM/README.md")
        for token in ("vc784", "VirtualCPU-VC784", "StarShadow114",
                      "TRM", "APPENDIX_VAS.md", "VC784-ADAPT-001"):
            self.assertIn(token, statement)
        self.assertIn("VAS and VC784 interoperate", statement)
        self.assertIn("VAS 与 VC784 通过桥接层互操作", statement)
        self.assertIn("independent third-party package", statement)
        self.assertIn("does **not** declare a dependency on `vc784`", statement)

    def test_no_bare_adaptation_statement(self) -> None:
        # A bare "adapts VC784" without a floor is forbidden by clause 2.1.
        spec = read("VASM_SPEC.md")
        for match in re.finditer(r"adapts?\s+VC784", spec):
            tail = spec[match.end():match.end() + 40]
            self.assertIn(">= 1.0.2", tail + spec[max(0, match.start() - 40):match.start()])

    def test_no_reverse_dependency(self) -> None:
        self.assertEqual(read("libraries/VirtualASM/project.yml").count("vc784"), 0)

    def test_vas_101_published_with_the_floor(self) -> None:
        """The published refresh carries the statement; the floor does not drift."""
        self.assertIn('version: "1.0.1"', read("libraries/VirtualASM/project.yml"))
        readme = read("libraries/VirtualASM/README.md")
        self.assertIn("`vas` 1.0.0 and 1.0.1", readme)
        self.assertIn("larkin lmm add vas@1.0.1", readme)
        self.assertIn("`vas` 1.0.1 syncs the published package", readme)
        self.assertIn("larkin lmm add vas@1.0.1", read("README.md"))
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/version/v0.2.5.md")
            self.assertIn("10.3", text)
            self.assertIn("1.0.1", text)
        # Local pack/demo/test must follow the package source version.
        self.assertIn("vas-1.0.1.lm", read("demo/run.py"))
        self.assertIn('vas: \"1.0.1\"', read("demo/run.py"))
        test_source = read("tests/integration/test_v024_virtualasm.py")
        self.assertIn("vas-1.0.1.lm", test_source)
        self.assertNotIn("1.0.0", test_source)


class MappingSovereigntyTests(unittest.TestCase):
    """A2, A3, A4."""

    def test_spec_bridge_section(self) -> None:
        spec = read("VASM_SPEC.md")
        self.assertIn("## Bridge agreement with VC784 (与 VC784 的桥接约定)", spec)
        self.assertIn("VAS's single responsibility", spec)
        self.assertIn("makes `VC784-ADAPT-001` effective (clause 4.4)", spec)

    def test_appendix_is_the_only_mapping_source(self) -> None:
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/vas/adaptation.md")
            self.assertIn("APPENDIX_VAS.md", text)
            self.assertIn("single valid convention" if lang == "en" else "唯一有效约定", text)
            # No copied register/encoding/errata tables (principle 3, clause 3.1).
            for forbidden in ("ST_FAULT(6)", "| VAS state | VC784 state |",
                              "| 换算 | 函数 | 规则 |", "附录 A.8 (r1p2)"):
                self.assertNotIn(forbidden, text)

    def test_trm_and_appendix_links(self) -> None:
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/vas/adaptation.md")
            self.assertIn("vc784-1.0.2.lm", text)
            self.assertIn(".larkin-venv/packages/vc784/docs/TRM.md", text)
            self.assertIn("docs/APPENDIX_VAS.md", text)

    def test_bilingual_heading_symmetry(self) -> None:
        def levels(text: str) -> list[int]:
            return [len(line) - len(line.lstrip("#"))
                    for line in text.splitlines() if line.startswith("#")]
        self.assertEqual(levels(read("docs/en/vas/adaptation.md")),
                         levels(read("docs/zh/vas/adaptation.md")))


class RegistrationTableTests(unittest.TestCase):
    """A5, clause 4."""

    REGISTERED = ("VASM203", "VASM205", "VASM206", "VASM207",
                  "VASM209", "VASM210", "VASM211")

    def test_table_cited_not_copied(self) -> None:
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/vas/adaptation.md")
            self.assertIn("VC784-ADAPT-001", text)
            self.assertIn("TRM 6.3", text)
            for code in self.REGISTERED:
                self.assertIn(code, text)
            self.assertIn("VASM204", text)  # pending row mentioned, not asserted
        self.assertIn("VC784-ADAPT-001", read("docs/en/vas/errors.md"))
        self.assertIn("VC784-ADAPT-001", read("docs/zh/vas/errors.md"))

    def test_ci_asserts_registered_rows_only(self) -> None:
        script = read("ci/bridge-interop.py")
        for code in self.REGISTERED:
            self.assertIn(f'"{code}"', script)
        self.assertIn("Pending-confirmation rows", script)
        program = read("ci/bridge-interop.lk")
        for code in self.REGISTERED:
            self.assertIn(f"err={code}", program)


class CInteropTests(unittest.TestCase):
    """A6, clause 5."""

    def test_ci_task_exists(self) -> None:
        workflow = read(".github/workflows/ci.yml")
        self.assertIn("VC784 bridge interop (vc784 >= 1.0.2)", workflow)
        self.assertIn("python ci/bridge-interop.py", workflow)
        self.assertIn("ci/bridge-interop.py", read("ci/run-tests.sh"))

    def test_expectations_come_from_vc784(self) -> None:
        script = read("ci/bridge-interop.py")
        self.assertIn("APPENDIX_VAS.md", script)
        self.assertIn("§A.8", script)
        self.assertIn("VC784_FLOOR = \"1.0.2\"", script)
        self.assertIn("baseline assertion: X2=13 halted=true ticks=4", script)
        # No hard-coded expectation values: only the floor and registered rows.
        self.assertNotIn("X2=42", script)
        self.assertNotIn("word16=128", script)

    def test_failure_blocks_release(self) -> None:
        text = read("docs/en/vas/adaptation.md")
        self.assertIn("blocks the release", text)
        self.assertIn("relaxing the assertions is not an allowed fix", text)


class BreakingChangePolicyTests(unittest.TestCase):
    """A8, clause 7."""

    def test_release_policy_sections(self) -> None:
        spec = read("VASM_SPEC.md")
        self.assertIn("## Release and contribution policy: breaking changes", spec)
        self.assertIn("compatibility window", spec)
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/vas/adaptation.md")
            self.assertIn("## 7.", text)
            self.assertIn("A8", text)
        self.assertIn("A8", read("docs/en/vas/adaptation.md"))

    def test_acceptance_checklist(self) -> None:
        for lang in ("en", "zh"):
            text = read(f"docs/{lang}/vas/adaptation.md")
            for item in ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8"):
                self.assertIn(item, text)


class InterfaceLockTests(unittest.TestCase):
    """Clause 1: StepResult fields and primitive signatures stay stable."""

    FIELDS = ("halted", "pc", "steps", "privileged", "interrupts_enabled")
    PRIMITIVES = ("reg_read", "reg_write", "get_pc", "set_pc", "get_sp",
                  "set_sp", "is_privileged", "set_privileged", "step",
                  "mem_read", "set_interrupt_handler", "memory_size",
                  "exec", "run", "resume", "load")

    def test_step_result_fields(self) -> None:
        source = read("libraries/VirtualASM/src/mod.lk")
        block = source.split("export class StepResult", 1)[1].split("}", 1)[0]
        for field in self.FIELDS:
            self.assertIn(field, block)
        spec = read("VASM_SPEC.md")
        self.assertIn("StepResult { halted: Bool, pc: Int", spec)

    def test_primitive_signatures(self) -> None:
        source = read("libraries/VirtualASM/src/mod.lk")
        for name in self.PRIMITIVES:
            with self.subTest(name=name):
                self.assertRegex(source, rf"export fn {name}\(")
        self.assertIn("export fn runvasfile", source)
        self.assertIn("export class Program", source)


if __name__ == "__main__":
    unittest.main()

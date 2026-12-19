"""End-to-end test for the VC784 bridge interop check (VC784-ADAPT-001 §5).

Runs the same script as CI: installs the `vc784` 1.0.2 adaptation floor from
the lmm registry (which installs `vas` 1.0.0), executes the bridge program and
asserts the Appendix A.8 conformance baseline. Requires network access to the
lmm registry.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class VC784BridgeInteropTest(unittest.TestCase):
    def test_appendix_a8_baseline(self) -> None:
        result = subprocess.run(
            [sys.executable, str(ROOT / "ci" / "bridge-interop.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=600,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("A.8 baseline (vc784 1.0.2)", result.stdout)
        self.assertIn("baseline assertion: X2=13 halted=true ticks=4", result.stdout)
        self.assertIn("bridge interop passed (vc784 >= 1.0.2", result.stdout)
        self.assertIn("7 registered codes", result.stdout)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

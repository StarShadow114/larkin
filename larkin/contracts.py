"""Contract level shared by the compiler and the VM (0.2.5-PreRelease2).

C++26-style ``ignore`` / ``observe`` / ``enforce``: ``ignore`` emits no
assertion code, ``observe`` records violations without stopping execution and
``enforce`` raises ``R0018``.  The level comes from ``--contract-level`` (or
``LARKIN_CONTRACT_LEVEL``), defaulting to ``enforce``.
"""

from __future__ import annotations

import os

__all__ = ["LEVELS", "contract_level"]

LEVELS = frozenset({"ignore", "observe", "enforce"})


def contract_level() -> str:
    value = os.environ.get("LARKIN_CONTRACT_LEVEL", "enforce")
    return value if value in LEVELS else "enforce"

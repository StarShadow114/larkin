"""Larkin — a statically typed systems programming language and toolchain.

The compiler is implemented in Python 3 (standard library only) and targets a
self-hosted industrial bytecode virtual machine.  See ``README.md`` for the
route choice and ``docs/ARCHITECTURE.md`` for the internal contract.
"""

__version__ = "0.2.5-PreRelease2"

from .langdebug import LangDebug  # noqa: E402  (LangDebug marker)

__all__ = ["__version__", "LangDebug"]

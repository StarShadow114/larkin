"""LangDebug: hidden, always-available compiler/runtime diagnostics.

``LangDebug`` is a process-wide boolean marker.  It is normally ``False`` and
has no effect on behaviour or performance beyond a fast boolean test.  It can be
turned on in two ways:

* pass the hidden ``--langdebug`` flag to any :command:`larkin` subcommand,
  e.g. ``larkin build . --langdebug`` (deliberately absent from ``-h``);
* set ``LARKIN_LANGDEBUG=1`` in the environment.

When enabled, every subsystem emits timestamped ``[langdebug]`` lines to stderr
describing where it is and what it is doing; the CLI additionally arms a
fault-handler timer so a hung Python frame stacks are printed automatically.
This is diagnostic output only: normal stdout/stderr formats are unchanged.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Any

# LangDebug marker.  The CLI flips this before dispatching any subcommand; code
# in every subsystem may test ``langdebug.LangDebug`` or call ``is_enabled()``.
LangDebug: bool = False

_START = time.monotonic()


def set_langdebug(value: bool) -> None:
    """Set the process-wide LangDebug marker."""
    global LangDebug, _START
    LangDebug = bool(value)
    _START = time.monotonic()


def is_enabled() -> bool:
    """Return True when LangDebug diagnostic output is active."""
    return bool(LangDebug)


def _format(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value)
    if not text or any(ch.isspace() for ch in text):
        return repr(text)
    return text


def log(event: str, **fields: Any) -> None:
    """Emit one ``[langdebug]`` line to stderr when LangDebug is enabled."""
    if not LangDebug:
        return
    elapsed = (time.monotonic() - _START) * 1000.0
    parts = [f"[langdebug] +{elapsed:8.1f}ms {event}"]
    for key, value in fields.items():
        if value is not None:
            parts.append(f"{key}={_format(value)}")
    try:
        print(" ".join(parts), file=sys.stderr, flush=True)
    except Exception:  # pragma: no cover - diagnostics must never crash a build
        pass


def command_line(argv: list[str]) -> tuple[list[str], bool]:
    """Remove hidden ``--langdebug`` flags from ``argv``.

    Returns ``(cleaned_argv, enabled)``.  ``LARKIN_LANGDEBUG=1`` also enables
    the marker.  The flag is removed before argparse sees it, so it is accepted
    at any position for every subcommand and never appears in help output.
    """
    enabled = os.environ.get("LARKIN_LANGDEBUG") == "1"
    cleaned: list[str] = []
    for argument in argv:
        if argument == "--langdebug":
            enabled = True
            continue
        cleaned.append(argument)
    return cleaned, enabled

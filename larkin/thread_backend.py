"""Python thread backend for the v0.2.2 ``std::thread`` module.

Each spawned thread calls a Larkin function on the shared VM.  The VM keeps
execution state (call stacks/locals) per thread, while globals and lazy cells
are shared with locks.  Threads are daemon threads; users should call ``join``
to collect results and surface failures.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = ["ThreadBackend", "ThreadState"]


@dataclass
class ThreadState:
    number: int
    thread: threading.Thread
    error: BaseException | None = None
    finished: threading.Event = field(default_factory=threading.Event)


class ThreadBackend:
    def __init__(self) -> None:
        self._states: dict[int, ThreadState] = {}
        self._next = 1
        self._lock = threading.Lock()

    def spawn(self, target: Callable[[], Any]) -> int:
        with self._lock:
            number = self._next
            self._next += 1
        state = ThreadState(number, threading.Thread(target=lambda: None, daemon=True))

        def _wrap_target() -> None:
            try:
                target()
            except BaseException as error:  # noqa: BLE001 - carried to join()
                state.error = error
            finally:
                state.finished.set()

        state.thread = threading.Thread(target=_wrap_target, daemon=True)
        with self._lock:
            self._states[number] = state
        state.thread.start()
        return number

    def join(self, number: int) -> int:
        state = self._state(number)
        state.thread.join()
        if state.error is not None:
            raise state.error
        return number

    def is_alive(self, number: int) -> bool:
        return self._state(number).thread.is_alive()

    def count(self) -> int:
        with self._lock:
            return sum(1 for state in self._states.values() if state.thread.is_alive())

    def current_id(self) -> int:
        return threading.get_ident()

    def _state(self, number: int) -> ThreadState:
        with self._lock:
            state = self._states.get(number)
        if state is None:
            raise ValueError(f"invalid thread handle {number}")
        return state

"""Python thread backend for the ``std::thread`` module.

Each spawned thread calls a Larkin function on the shared VM.  The VM keeps
execution state (call stacks/locals) per thread, while globals and lazy cells
are shared with locks.  Threads are daemon threads; users should call ``join``
to collect results and surface failures.

0.2.5-Snapshot2 additions (all still standard-library only):

* thread **results** (``result(handle)``), ``join_timeout``, ``detach``,
  ``yield`` and ``sleep``;
* mutexes with blocking/try lock and RAII-friendly ``with`` support in
  ``std::thread``;
* bounded/unbounded channels for message passing (``send`` / ``recv`` /
  ``try_recv`` / ``close``);
* atomic integer counters (``load`` / ``store`` / ``add`` / ``compare``);
* thread-local storage (``tls_set`` / ``tls_get``).
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = ["ThreadBackend", "ThreadState", "Channel"]

_CHANNEL_CLOSED = object()


@dataclass
class ThreadState:
    number: int
    thread: threading.Thread
    error: BaseException | None = None
    result: Any = None
    finished: threading.Event = field(default_factory=threading.Event)
    detached: bool = False


class Channel:
    """A thread-safe FIFO channel (capacity 0 means unbounded)."""

    def __init__(self, capacity: int = 0) -> None:
        capacity = int(capacity)
        if capacity < 0:
            raise ValueError("channel capacity must be non-negative")
        self.capacity = capacity
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=capacity or 0)
        self._closed = threading.Event()

    def send(self, value: Any) -> None:
        if self._closed.is_set():
            raise ValueError("channel is closed")
        self._queue.put(value)

    def recv(self, timeout: float | None = None) -> Any:
        try:
            value = self._queue.get(timeout=timeout) if timeout is not None \
                else self._queue.get()
        except queue.Empty:
            return _CHANNEL_CLOSED
        return value

    def try_recv(self) -> Any:
        try:
            return self._queue.get_nowait()
        except queue.Empty:
            return _CHANNEL_CLOSED

    def close(self) -> None:
        self._closed.set()

    def is_closed(self) -> bool:
        return self._closed.is_set()

    def size(self) -> int:
        return self._queue.qsize()


class ThreadBackend:
    def __init__(self) -> None:
        self._states: dict[int, ThreadState] = {}
        self._next = 1
        self._lock = threading.Lock()
        self._mutexes: dict[int, threading.Lock] = {}
        self._channels: dict[int, Channel] = {}
        self._atomics: dict[int, int] = {}
        self._atomic_locks: dict[int, threading.Lock] = {}
        self._tls = threading.local()

    # -- threads --------------------------------------------------------
    def spawn(self, target: Callable[[], Any]) -> int:
        with self._lock:
            number = self._next
            self._next += 1
        state = ThreadState(number, threading.Thread(target=lambda: None, daemon=True))

        def _wrap_target() -> None:
            try:
                state.result = target()
            except BaseException as error:  # noqa: BLE001 - carried to join()
                state.error = error
            finally:
                state.finished.set()
                if state.detached:
                    with self._lock:
                        self._states.pop(number, None)

        state.thread = threading.Thread(target=_wrap_target, daemon=True)
        with self._lock:
            self._states[number] = state
        state.thread.start()
        return number

    def join(self, number: int, timeout_ms: int = -1) -> bool:
        state = self._state(number)
        if timeout_ms >= 0:
            state.thread.join(timeout_ms / 1000.0)
            if state.thread.is_alive():
                return False
        else:
            state.thread.join()
        if state.error is not None:
            raise state.error
        return True

    def result(self, number: int) -> Any:
        state = self._state(number)
        if not state.finished.is_set():
            raise ValueError(f"thread {number} has not finished")
        if state.error is not None:
            raise state.error
        return state.result

    def detach(self, number: int) -> None:
        state = self._state(number)
        with self._lock:
            state.detached = True
            if state.finished.is_set():
                self._states.pop(number, None)

    def is_alive(self, number: int) -> bool:
        return self._state(number).thread.is_alive()

    def count(self) -> int:
        with self._lock:
            return sum(1 for state in self._states.values() if state.thread.is_alive())

    def current_id(self) -> int:
        return threading.get_ident()

    @staticmethod
    def yield_() -> None:
        time.sleep(0)

    @staticmethod
    def sleep(milliseconds: int) -> None:
        milliseconds = int(milliseconds)
        if milliseconds < 0:
            raise ValueError("sleep duration must be non-negative")
        time.sleep(milliseconds / 1000.0)

    def _state(self, number: int) -> ThreadState:
        with self._lock:
            state = self._states.get(number)
        if state is None:
            raise ValueError(f"invalid thread handle {number}")
        return state

    # -- mutexes --------------------------------------------------------
    def mutex_new(self) -> int:
        with self._lock:
            handle = self._next_handle(self._mutexes)
            self._mutexes[handle] = threading.Lock()
        return handle

    def mutex_lock(self, handle: int) -> None:
        self._mutexes[handle].acquire()

    def mutex_try_lock(self, handle: int) -> bool:
        return self._mutexes[handle].acquire(blocking=False)

    def mutex_unlock(self, handle: int) -> None:
        self._mutexes[handle].release()

    def _next_handle(self, table: dict[int, Any]) -> int:
        handle = max(table.keys(), default=0) + 1
        return handle

    # -- channels -------------------------------------------------------
    def channel_new(self, capacity: int = 0) -> int:
        with self._lock:
            handle = self._next_handle(self._channels)
            self._channels[handle] = Channel(capacity)
        return handle

    def channel_send(self, handle: int, value: Any) -> None:
        self._channel(handle).send(value)

    def channel_recv(self, handle: int, timeout_ms: int = -1) -> Any:
        channel = self._channel(handle)
        value = channel.recv(None if timeout_ms < 0 else timeout_ms / 1000.0)
        return value

    def channel_try_recv(self, handle: int) -> Any:
        return self._channel(handle).try_recv()

    def channel_close(self, handle: int) -> None:
        self._channel(handle).close()

    def channel_size(self, handle: int) -> int:
        return self._channel(handle).size()

    def is_channel_sentinel(self, value: Any) -> bool:
        return value is _CHANNEL_CLOSED

    def _channel(self, handle: int) -> Channel:
        with self._lock:
            channel = self._channels.get(handle)
        if channel is None:
            raise ValueError(f"invalid channel handle {handle}")
        return channel

    # -- atomics --------------------------------------------------------
    def atomic_new(self, value: int) -> int:
        with self._lock:
            handle = self._next_handle(self._atomics)
            self._atomics[handle] = int(value)
            self._atomic_locks[handle] = threading.Lock()
        return handle

    def atomic_load(self, handle: int) -> int:
        self._atomic(handle)
        with self._atomic_locks[handle]:
            return self._atomics[handle]

    def atomic_store(self, handle: int, value: int) -> None:
        self._atomic(handle)
        with self._atomic_locks[handle]:
            self._atomics[handle] = int(value)

    def atomic_add(self, handle: int, delta: int) -> int:
        self._atomic(handle)
        with self._atomic_locks[handle]:
            self._atomics[handle] += int(delta)
            return self._atomics[handle]

    def _atomic(self, handle: int) -> None:
        with self._lock:
            exists = handle in self._atomics
        if not exists:
            raise ValueError(f"invalid atomic handle {handle}")

    # -- thread-local storage -------------------------------------------
    def tls_set(self, key: str, value: Any) -> None:
        store = getattr(self._tls, "values", None)
        if store is None:
            store = {}
            self._tls.values = store
        store[str(key)] = value

    def tls_get(self, key: str, default: Any = None) -> Any:
        store = getattr(self._tls, "values", None)
        if store is None:
            return default
        return store.get(str(key), default)

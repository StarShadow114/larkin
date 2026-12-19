"""Task-based asynchronous runtime for ``std::async`` (0.2.5-Snapshot2).

Larkin's VM is a synchronous recursive stack machine, so an ``await`` point
cannot suspend and later resume a bytecode frame.  Instead, ``async expr``
admits a **task**: the callable is lifted to a worker on the shared VM, and the
expression evaluates immediately to a task handle (an ``Int``).  ``await`` waits
for that task's future while continuing to pump the scheduler, so other ready
tasks make progress.  This is a composable task/future model, not stackful
coroutines; the distinction is documented explicitly.

Scheduling is delegated to :mod:`larkin.sched_backend`: each task is admitted
as a TCB with a priority and a time quantum, and the scheduler's ``grant``
event authorises the worker to start.  ``await``/``run`` tick the scheduler, so
the same deterministic policy drives Larkin tasks and a FakeOS ``CALL_LK``
kernel.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .sched_backend import SchedulerBackend

__all__ = ["Future", "AsyncRuntime", "ASYNC_PENDING", "ASYNC_DONE", "ASYNC_CANCELLED"]

ASYNC_PENDING = 0
ASYNC_DONE = 1
ASYNC_CANCELLED = 2


@dataclass
class Future:
    """One asynchronous task and its result cell."""

    tid: int
    name: str
    pid: int
    priority: int
    state: int = ASYNC_PENDING
    value: Any = None
    error: BaseException | None = None
    event: threading.Event = field(default_factory=threading.Event)
    cancel_requested: bool = False


class AsyncRuntime:
    """Registry of tasks; all ``std::async`` builtins go through here."""

    def __init__(self, schedulers: SchedulerBackend | None = None) -> None:
        self.schedulers = schedulers or SchedulerBackend()
        self._sid = self.schedulers.default()
        self._futures: dict[int, Future] = {}
        self._next_tid = 1
        self._lock = threading.Lock()

    # -- admission ------------------------------------------------------
    def spawn(self, name: str, target: Callable[[], Any],
              priority: int = 0, quantum: int = 0) -> int:
        pid = self.schedulers.spawn(self._sid, name, priority, quantum)
        with self._lock:
            tid = self._next_tid
            self._next_tid += 1
            future = Future(tid=tid, name=str(name), pid=pid, priority=int(priority))
            self._futures[tid] = future

        def _worker() -> None:
            # Authorised by the scheduler, never by raw thread start order.
            while not self.schedulers.state(self._sid, pid) == 1:  # RUNNING
                if future.cancel_requested:
                    self._finish(future, cancelled=True)
                    return
                granted = self.schedulers.grant(self._sid)
                if granted == pid:
                    break
                time.sleep(0.0005)
            if future.cancel_requested:
                self._finish(future, cancelled=True)
                return
            try:
                value = target()
            except BaseException as error:  # noqa: BLE001 - carried to await
                future.error = error
                value = None
            self._finish(future, value=value, error=future.error)

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        self.pump()
        return tid

    def _finish(self, future: Future, *, value: Any = None,
                error: BaseException | None = None, cancelled: bool = False) -> None:
        with self._lock:
            if future.state != ASYNC_PENDING:
                return
            future.value = value
            future.error = error
            future.state = ASYNC_CANCELLED if cancelled else ASYNC_DONE
            future.event.set()
        try:
            self.schedulers.finish(self._sid, future.pid)
        except ValueError:  # pragma: no cover - scheduler closed
            pass
        self.pump()

    def sleep(self, milliseconds: int) -> int:
        """Return a task that completes after ``milliseconds`` ms."""
        milliseconds = max(0, int(milliseconds))
        return self.spawn(
            "async::sleep",
            lambda: (time.sleep(milliseconds / 1000.0), milliseconds)[1],
            priority=-1,
        )

    # -- driving --------------------------------------------------------
    def pump(self) -> int:
        """Advance the scheduler one tick; return the granted PID (or -1)."""
        return self.schedulers.tick(self._sid)

    def run(self, limit: int = 100000) -> int:
        """Pump until every task is done (or ``limit`` ticks); returns ticks."""
        ticks = 0
        while ticks < limit:
            if not self.pending_count():
                break
            self.pump()
            ticks += 1
            if ticks % 64 == 0:
                time.sleep(0.0005)
        return ticks

    # -- awaiting -------------------------------------------------------
    def await_(self, tid: int, timeout_ms: int = -1) -> Any:
        future = self._future(tid)
        deadline = None if timeout_ms < 0 else time.monotonic() + timeout_ms / 1000.0
        while not future.event.is_set():
            self.pump()
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"task {tid} did not complete in {timeout_ms} ms")
            future.event.wait(0.001)
        if future.state == ASYNC_CANCELLED:
            raise ValueError(f"task {tid} was cancelled")
        if future.error is not None:
            raise future.error
        return future.value

    def poll(self, tid: int) -> bool:
        future = self._future(tid)
        self.pump()
        return future.event.is_set()

    def state(self, tid: int) -> int:
        return self._future(tid).state

    def all(self, tids: list[Any]) -> list[Any]:
        values: list[Any] = []
        for tid in tids:
            values.append(self.await_(int(tid)))
        return values

    def race(self, tids: list[Any]) -> int:
        if not tids:
            raise ValueError("race expects at least one task")
        while True:
            for tid in tids:
                if self._future(int(tid)).event.is_set():
                    return int(tid)
            self.pump()
            time.sleep(0.001)

    def cancel(self, tid: int) -> bool:
        future = self._future(tid)
        if future.state != ASYNC_PENDING:
            return False
        future.cancel_requested = True
        self._finish(future, cancelled=True)
        return True

    def count(self) -> int:
        with self._lock:
            return len(self._futures)

    def pending_count(self) -> int:
        with self._lock:
            return sum(1 for f in self._futures.values()
                       if f.state == ASYNC_PENDING)

    def stats(self) -> list[int]:
        with self._lock:
            pending = sum(1 for f in self._futures.values()
                          if f.state == ASYNC_PENDING)
            done = sum(1 for f in self._futures.values()
                       if f.state == ASYNC_DONE)
            cancelled = sum(1 for f in self._futures.values()
                            if f.state == ASYNC_CANCELLED)
        return [len(self._futures), pending, done, cancelled,
                self.schedulers.current(self._sid)]

    def _future(self, tid: int) -> Future:
        with self._lock:
            future = self._futures.get(tid)
        if future is None:
            raise ValueError(f"invalid async task handle {tid}")
        return future

"""Deterministic task scheduler backend for ``std::sched`` (0.2.5-Snapshot2).

The scheduler is deliberately **pure state**: no OS threads, no clocks and no
I/O.  A VirtualASM ``CALL_LK`` kernel (FakeOS) can therefore drive it one tick
at a time from an interrupt handler, and the exact same state machine is used
by ``std::async`` to admit and authorise asynchronous tasks.

Model
-----
* A scheduler owns tasks (TCBs) identified by small integer PIDs.
* Each task has a static priority (higher wins), a time quantum in ticks and a
  state: READY(0), RUNNING(1), BLOCKED(2), DONE(3).
* ``tick`` consumes one tick of the running task; on quantum expiry the task
  goes back to READY (round-robin within its priority) and the highest-priority
  READY task is selected.  A task that blocks or finishes yields immediately.
* ``grant`` marks the selected task RUNNING and returns its PID; the caller
  decides what "running" means (start a thread, resume a coroutine, or set a
  VirtualASM PC).  This keeps the scheduler independent of any execution model.

All operations are guarded by a re-entrant lock because FakeOS kernels and
Larkin worker threads may tick the same scheduler concurrently.
"""

from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field

__all__ = [
    "READY", "RUNNING", "BLOCKED", "DONE",
    "Task", "Scheduler", "SchedulerBackend",
    "STATE_NAMES",
]

READY = 0
RUNNING = 1
BLOCKED = 2
DONE = 3
STATE_NAMES = ("ready", "running", "blocked", "done")


@dataclass
class Task:
    """Task control block (TCB)."""

    pid: int
    name: str
    priority: int = 0
    quantum: int = 1
    remaining: int = 1
    state: int = READY
    ticks: int = 0
    switches: int = 0
    granted: threading.Event = field(default_factory=threading.Event)


@dataclass
class Scheduler:
    """One scheduler instance (a run queue plus its TCB table)."""

    sid: int
    quantum: int = 4
    tasks: dict[int, Task] = field(default_factory=dict)
    current: int | None = None
    ticks: int = 0
    switches: int = 0
    lock: threading.RLock = field(default_factory=threading.RLock)
    _next_pid: int = 1
    _rr_cursor: int = 0


class SchedulerBackend:
    """Registry of scheduler instances; all ``std::sched`` builtins go here."""

    def __init__(self) -> None:
        self._schedulers: dict[int, Scheduler] = {}
        self._next_sid = 1
        self._lock = threading.Lock()

    def create(self, quantum: int) -> int:
        quantum = int(quantum)
        if quantum <= 0:
            raise ValueError("quantum must be positive")
        with self._lock:
            sid = self._next_sid
            self._next_sid += 1
            self._schedulers[sid] = Scheduler(sid=sid, quantum=quantum)
        return sid

    #: Reserved handle for the process-wide ``std::async`` scheduler; explicit
    #: ``create()`` calls start at 1 so a FakeOS kernel can never collide.
    DEFAULT_SID = 0

    def default(self) -> int:
        """The process-wide default scheduler, created on first use."""
        with self._lock:
            if self.DEFAULT_SID not in self._schedulers:
                self._schedulers[self.DEFAULT_SID] = Scheduler(
                    sid=self.DEFAULT_SID, quantum=4
                )
            return self.DEFAULT_SID

    def _get(self, sid: int) -> Scheduler:
        with self._lock:
            scheduler = self._schedulers.get(sid)
        if scheduler is None:
            raise ValueError(f"invalid scheduler handle {sid}")
        return scheduler

    def _task(self, scheduler: Scheduler, pid: int) -> Task:
        task = scheduler.tasks.get(pid)
        if task is None:
            raise ValueError(f"invalid task pid {pid}")
        return task

    def spawn(self, sid: int, name: str, priority: int,
              quantum: int = 0) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            pid = scheduler._next_pid
            scheduler._next_pid += 1
            q = int(quantum) if quantum > 0 else scheduler.quantum
            scheduler.tasks[pid] = Task(
                pid=pid, name=str(name), priority=int(priority),
                quantum=q, remaining=q,
            )
        return pid

    def _pick(self, scheduler: Scheduler) -> int | None:
        ready = [t for t in scheduler.tasks.values() if t.state == READY]
        if not ready:
            return None
        best = max(t.priority for t in ready)
        group = sorted((t for t in ready if t.priority == best),
                       key=lambda t: t.pid)
        # Round-robin cursor within the priority group.
        cursor = scheduler._rr_cursor % len(group)
        scheduler._rr_cursor = cursor + 1
        return group[cursor].pid

    def _schedule(self, scheduler: Scheduler) -> int | None:
        """Choose and grant the next task; returns the running PID (or None)."""
        running = scheduler.tasks.get(scheduler.current or -1)
        if running is not None and running.state == RUNNING:
            return running.pid
        pid = self._pick(scheduler)
        if pid is None:
            scheduler.current = None
            return None
        task = scheduler.tasks[pid]
        task.state = RUNNING
        task.remaining = task.quantum
        task.switches += 1
        scheduler.switches += 1
        scheduler.current = pid
        task.granted.set()
        return pid

    def grant(self, sid: int) -> int:
        """Grant (or continue) the current task; -1 when the queue is idle."""
        scheduler = self._get(sid)
        with scheduler.lock:
            pid = self._schedule(scheduler)
            return pid if pid is not None else -1

    def tick(self, sid: int) -> int:
        """Consume one tick and return the PID running afterwards (-1 if idle)."""
        scheduler = self._get(sid)
        with scheduler.lock:
            scheduler.ticks += 1
            task = scheduler.tasks.get(scheduler.current or -1)
            if task is not None and task.state == RUNNING:
                task.ticks += 1
                task.remaining -= 1
                if task.remaining <= 0:
                    task.state = READY
                    task.remaining = task.quantum
                    scheduler.current = None
            pid = self._schedule(scheduler)
            return pid if pid is not None else -1

    def run(self, sid: int, limit: int) -> int:
        """Advance at most ``limit`` ticks; returns the number consumed."""
        scheduler = self._get(sid)
        for count in itertools.count():
            if count >= limit:
                return count
            with scheduler.lock:
                alive = any(t.state != DONE for t in scheduler.tasks.values())
            if not alive:
                return count
            self.tick(sid)
        return limit  # pragma: no cover - itertools.count never ends

    def yield_(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            task = self._task(scheduler, pid)
            if task.state == RUNNING:
                task.state = READY
                task.remaining = task.quantum
                if scheduler.current == pid:
                    scheduler.current = None
            return self._schedule(scheduler) or -1

    def block(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            task = self._task(scheduler, pid)
            if task.state != DONE:
                task.state = BLOCKED
                task.granted.clear()
            if scheduler.current == pid:
                scheduler.current = None
            return self._schedule(scheduler) or -1

    def wake(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            task = self._task(scheduler, pid)
            if task.state == BLOCKED:
                task.state = READY
            return self._schedule(scheduler) or -1

    def finish(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            task = self._task(scheduler, pid)
            task.state = DONE
            task.granted.set()
            if scheduler.current == pid:
                scheduler.current = None
            return self._schedule(scheduler) or -1

    def state(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            return self._task(scheduler, pid).state

    def priority(self, sid: int, pid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            return self._task(scheduler, pid).priority

    def set_priority(self, sid: int, pid: int, priority: int) -> None:
        scheduler = self._get(sid)
        with scheduler.lock:
            self._task(scheduler, pid).priority = int(priority)
            scheduler._rr_cursor = 0

    def current(self, sid: int) -> int:
        scheduler = self._get(sid)
        with scheduler.lock:
            return scheduler.current if scheduler.current is not None else -1

    def stats(self, sid: int) -> list[int]:
        """``[tasks, ready, running, blocked, done, ticks, switches]``."""
        scheduler = self._get(sid)
        with scheduler.lock:
            states = [t.state for t in scheduler.tasks.values()]
            return [
                len(states),
                states.count(READY), states.count(RUNNING),
                states.count(BLOCKED), states.count(DONE),
                scheduler.ticks, scheduler.switches,
            ]

    def task_stats(self, sid: int, pid: int) -> list[int]:
        scheduler = self._get(sid)
        with scheduler.lock:
            task = self._task(scheduler, pid)
            return [task.state, task.priority, task.quantum,
                    task.ticks, task.switches]

    def quantum(self, sid: int) -> int:
        return self._get(sid).quantum

    def close(self, sid: int) -> None:
        with self._lock:
            self._schedulers.pop(sid, None)

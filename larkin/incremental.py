"""Incremental compilation: cache keys, object cache, manifest and process lock.

Layout (also documented in ``docs/{en,zh}/incremental-build.md``)::

    .larkin-cache/
      manifest.json          unit -> {key, deps, interface_hash, source_hash}
      objects/<key>.json     serialised unit (bytecode + exported interface)
      deps/<key>.d           dependency record of the unit
      lock                   JSON {"pid": int, "time": ISO-8601}

Invalidation rules:

* source content change          -> that unit misses
* exported interface change     -> importers miss (their dep interface hash changes)
* internal implementation change -> importers still hit
* compiler version change        -> everything misses
* output-affecting config change -> everything misses
* corrupted cache object         -> deleted, W0611, recompiled

The specification's §8.1 mentions transitive *source* hashes in the cache key;
this implementation uses transitive *interface* hashes instead, which is what
makes §8.4 ("implementation-only changes do not invalidate dependents") hold.
The deliberate refinement is documented for users.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import platform
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .diag import DiagnosticBag
from .span import Span

__all__ = [
    "CACHE_FORMAT",
    "BuildCache",
    "ProjectLock",
    "LockTimeout",
    "cache_key",
    "target_triple",
]

#: Bump when the serialised unit layout changes.
CACHE_FORMAT = 1


class LockTimeout(Exception):
    """Raised when the project lock cannot be acquired within the timeout."""

    def __init__(self, owner_pid: int | None, timeout_ms: int) -> None:
        super().__init__(f"lock held by pid {owner_pid} for {timeout_ms} ms")
        self.owner_pid = owner_pid
        self.timeout_ms = timeout_ms


def target_triple() -> str:
    """A stable target identifier used in cache keys."""
    machine = platform.machine() or "unknown"
    return f"{sys.platform}-{machine}"


def cache_key(
    *,
    module: str,
    compiler_version: str,
    optimization: int,
    debug_info: bool,
    target: str,
    source_hash: str,
    dep_interfaces: dict[str, str],
) -> str:
    """Compute the SHA-256 cache key of one compilation unit.

    Args:
        compiler_version: ``larkin.__version__``.
        optimization: ``compiler.optimization`` (0-3).
        debug_info: ``compiler.debug_info``.
        target: ``compiler.target`` (``vm`` or ``native``).
        source_hash: SHA-256 of the unit's own source file.
        dep_interfaces: ``{module: interface_hash}`` for direct dependencies.
    """
    payload = [
        "larkin-cache-v2",
        module,
        compiler_version,
        int(optimization),
        bool(debug_info),
        target,
        target_triple(),
        source_hash,
        sorted(dep_interfaces.items()),
    ]
    blob = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".tmp{os.getpid()}")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


class ProjectLock:
    """Exclusive, crash-aware lock on ``<cache_dir>/lock``.

    The lock is a file created with ``O_CREAT | O_EXCL`` whose content is the
    holder's PID and a timestamp.  A lock whose PID is no longer alive is
    considered stale: it is removed, reported as ``W0610`` and acquisition is
    retried.  Timeout raises :class:`LockTimeout` (CLI reports ``E0610``).
    The lock is released by :meth:`release`, always called from ``finally`` /
    context-manager exit.
    """

    def __init__(
        self,
        cache_dir: Path,
        timeout_ms: int,
        bag: DiagnosticBag,
        config_path: Path | None = None,
    ) -> None:
        self.path = Path(cache_dir) / "lock"
        self.timeout_ms = max(1, int(timeout_ms))
        self.bag = bag
        self._span = Span(
            str(config_path or self.path), 1, 1, 1, 1, 0, 0
        )
        self._held = False
        self._pid = os.getpid()
        self._payload = ""

    # -- acquisition ---------------------------------------------------
    def acquire(self) -> "ProjectLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        from . import langdebug

        deadline = time.monotonic() + self.timeout_ms / 1000.0
        langdebug.log(
            "lock/attempt",
            path=str(self.path),
            pid=self._pid,
            timeout_ms=self.timeout_ms,
        )
        payload = json.dumps(
            {
                "pid": self._pid,
                "time": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            }
        )
        reported_busy = False
        while True:
            try:
                descriptor = os.open(
                    self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644
                )
            except FileExistsError:
                owner, raw = self._read_lock()
                if not reported_busy:
                    reported_busy = True
                    langdebug.log(
                        "lock/busy",
                        path=str(self.path),
                        owner=owner,
                        owner_alive=(
                            _pid_alive(owner) if owner is not None else None
                        ),
                        owner_is_larkin=(
                            _pid_looks_like_larkin(owner)
                            if owner is not None
                            else None
                        ),
                        wait_ms=self.timeout_ms,
                    )
                if owner is not None and not _pid_alive(owner):
                    langdebug.log(
                        "lock/stale-dead", owner=owner
                    )
                    self._remove_stale(owner, raw)
                    continue
                if (
                    owner is not None
                    and _pid_alive(owner)
                    and _pid_looks_like_larkin(owner) is False
                    and _lock_stealing_enabled()
                ):
                    # PID reuse: the lock owner is alive but is not a Larkin
                    # process.  Android/32-bit systems reuse PIDs aggressively,
                    # so waiting for the full timeout looks like a hang.
                    self._remove_stale(owner, raw)
                    continue
                if owner is None and self._lock_is_abandoned():
                    # Crashed between O_EXCL creation and writing the payload
                    # (or a truncated file): after a grace period it is stale.
                    self._remove_stale(None, raw)
                    continue
                if time.monotonic() >= deadline:
                    langdebug.log(
                        "lock/timeout", owner=owner, wait_ms=self.timeout_ms
                    )
                    raise LockTimeout(owner, self.timeout_ms) from None
                time.sleep(0.02)
                continue
            else:
                try:
                    os.write(descriptor, payload.encode("utf-8"))
                finally:
                    os.close(descriptor)
                self._payload = payload
                self._held = True
                langdebug.log(
                    "lock/acquired", path=str(self.path), pid=self._pid
                )
                return self

    def _lock_is_abandoned(self) -> bool:
        try:
            age = time.time() - self.path.stat().st_mtime
        except OSError:  # pragma: no cover - raced with release
            return False
        # Only needs to cover the O_EXCL-create -> write window (milliseconds),
        # and must stay below the acquisition timeout so that a crashed build
        # is recovered by the *next* build rather than wedging it.
        grace = min(1.0, max(0.2, self.timeout_ms / 4000.0))
        return age > grace

    def _remove_stale(self, owner: int | None, raw: str | None) -> None:
        # TOCTOU guard: only remove the exact lock file whose content we
        # inspected, so a waiter can never delete a freshly acquired lock.
        try:
            current = self.path.read_text(encoding="utf-8")
        except OSError:
            return
        if raw is not None and current != raw:
            return
        try:
            self.path.unlink()
        except FileNotFoundError:  # pragma: no cover - race
            return
        self.bag.add("W0610", self._span, pid=owner if owner is not None else 0)

    def _read_lock(self) -> tuple[int | None, str | None]:
        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError:
            return None, None
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return None, raw
        pid = data.get("pid") if isinstance(data, dict) else None
        return (int(pid) if isinstance(pid, int) else None), raw

    def _read_owner(self) -> int | None:
        return self._read_lock()[0]

    # -- release -------------------------------------------------------
    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        from . import langdebug

        try:
            current = self.path.read_text(encoding="utf-8")
        except OSError:
            return
        if current.strip() == self._payload.strip():
            try:
                self.path.unlink()
                langdebug.log("lock/released", path=str(self.path))
            except FileNotFoundError:  # pragma: no cover - race
                pass

    def __enter__(self) -> "ProjectLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()


def _lock_stealing_enabled() -> bool:
    # Deliberately opt-in: a live PID may be a legitimate long-running
    # compiler whose command line differs (wrappers, embedded hosts).
    return os.environ.get("LARKIN_LOCK_STEAL") == "1"


def _pid_looks_like_larkin(pid: int) -> bool | None:
    """Best-effort check of ``/proc/<pid>/cmdline``.

    Returns ``None`` when the command line cannot be inspected (conservative),
    ``True`` for Larkin/Python module processes, and ``False`` for a reused PID
    that clearly belongs to another program.
    """
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    if not raw:
        return None
    command = raw.replace(b"\x00", b" ").decode("utf-8", errors="replace")
    return "larkin" in command.lower()


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:  # pragma: no cover - platform specific
        return True
    return True


class BuildCache:
    """The on-disk incremental cache.

    Args:
        config: ``project.ProjectConfig``.
        bag: Diagnostic sink (cache warnings).
    """

    def __init__(self, config, bag: DiagnosticBag) -> None:
        from . import __version__
        from .contracts import contract_level

        self.config = config
        self.bag = bag
        # The manifest keeps the plain compiler version for compatibility;
        # the contract level is a separate field.  Both feed the cache key
        # (level changes emitted bytecode, so switching levels must rebuild).
        self.compiler_version = __version__
        self.contract_level = contract_level()
        self.version = f"{__version__}/contract:{self.contract_level}"
        base = Path(config.incremental.cache_dir)
        if not base.is_absolute():
            base = Path(config.root) / base
        self.dir = base
        self.manifest_path = self.dir / "manifest.json"
        self._manifest: dict[str, Any] = {
            "format": CACHE_FORMAT,
            "compiler": self.compiler_version,
            "contract_level": self.contract_level,
            "units": {},
        }
        self._dirty = False
        self.enabled = bool(config.incremental.enabled)

    # -- lock ----------------------------------------------------------
    def lock(self) -> ProjectLock:
        return ProjectLock(
            self.dir,
            self.config.incremental.lock_timeout_ms,
            self.bag,
            getattr(self.config, "config_path", None),
        )

    @contextmanager
    def locked(self) -> Iterator[None]:
        lock = self.lock()
        try:
            lock.acquire()
            yield
        finally:
            lock.release()

    # -- manifest ------------------------------------------------------
    def load_manifest(self) -> None:
        if not self.enabled or not self.manifest_path.exists():
            return
        try:
            raw = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            self.bag.add("W0611", self._span(), path=str(self.manifest_path), key="manifest.json")
            try:
                self.manifest_path.unlink()
            except OSError:  # pragma: no cover - defensive
                pass
            return
        if not isinstance(raw, dict) or raw.get("format") != CACHE_FORMAT:
            self.bag.add("W0612", self._span(), version=str(
                raw.get("format") if isinstance(raw, dict) else "unknown"
            ))
            return
        if raw.get("compiler") != self.compiler_version:
            # Compiler version change invalidates everything: keep the
            # manifest but clear unit records by ignoring them.
            self.bag.add("W0612", self._span(), version=str(raw.get("compiler")))
            return
        if raw.get("contract_level", "enforce") != self.contract_level:
            # A different contract level emits different bytecode.
            self.bag.add("W0612", self._span(), version=str(
                raw.get("contract_level", "enforce")
            ))
            return
        units = raw.get("units")
        if isinstance(units, dict):
            self._manifest["units"] = units

    def save_manifest(self) -> None:
        if not self.enabled or not self._dirty:
            return
        _atomic_write(
            self.manifest_path,
            json.dumps(self._manifest, indent=2, sort_keys=True),
        )
        self._dirty = False

    def record(self) -> dict[str, Any]:
        return self._manifest["units"]

    def unit_record(self, module: str) -> dict[str, Any] | None:
        value = self._manifest["units"].get(module)
        return value if isinstance(value, dict) else None

    def set_unit_record(
        self,
        module: str,
        *,
        key: str,
        deps: dict[str, str],
        interface_hash: str,
        source_hash: str,
    ) -> None:
        self._manifest["units"][module] = {
            "key": key,
            "deps": deps,
            "interface_hash": interface_hash,
            "source_hash": source_hash,
        }
        self._dirty = True

    # -- objects -------------------------------------------------------
    def _span(self) -> Span:
        path = getattr(self.config, "config_path", None) or (
            Path(self.config.root) / "project.yml"
        )
        return Span(str(path), 1, 1, 1, 1, 0, 0)

    def object_path(self, key: str) -> Path:
        return self.dir / "objects" / f"{key}.json"

    def load_object(self, key: str):
        """Load a serialised unit, returning ``None`` when absent/corrupt."""
        if not self.enabled:
            return None
        path = self.object_path(key)
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            self._drop_object(path, key)
            return None
        if not isinstance(raw, dict) or raw.get("format") != CACHE_FORMAT:
            self._drop_object(path, key)
            return None
        try:
            from .bytecode import UnitObject

            return UnitObject.from_json(raw["unit"])
        except (KeyError, TypeError, ValueError):
            self._drop_object(path, key)
            return None

    def _drop_object(self, path: Path, key: str) -> None:
        self.bag.add("W0611", self._span(), path=str(path), key=key)
        for target in (path, self.dir / "deps" / f"{key}.d"):
            try:
                target.unlink()
            except OSError:  # pragma: no cover - defensive
                pass

    def store_object(self, key: str, unit_obj, dep_record: dict[str, Any]) -> None:
        if not self.enabled:
            return
        payload = {
            "format": CACHE_FORMAT,
            "compiler": self.compiler_version,
            "contract_level": self.contract_level,
            "unit": unit_obj.to_json(),
        }
        _atomic_write(self.object_path(key), json.dumps(payload, sort_keys=True))
        _atomic_write(
            self.dir / "deps" / f"{key}.d",
            json.dumps(dep_record, indent=2, sort_keys=True),
        )

    def dep_path(self, key: str) -> Path:
        return self.dir / "deps" / f"{key}.d"

    def read_dep_record(self, key: str) -> dict[str, Any] | None:
        try:
            data = json.loads(self.dep_path(key).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def compute_key(
        self, module: str, source_hash: str, dep_interfaces: dict[str, str]
    ) -> str:
        return cache_key(
            module=module,
            compiler_version=self.version,
            optimization=self.config.compiler.optimization,
            debug_info=self.config.compiler.debug_info,
            target=self.config.compiler.target,
            source_hash=source_hash,
            dep_interfaces=dep_interfaces,
        )

    def clear(self) -> None:
        """Remove cached objects (used by tests and future ``--clean``)."""
        import shutil

        for sub in ("objects", "deps"):
            target = self.dir / sub
            if target.is_dir():
                shutil.rmtree(target)
        try:
            self.manifest_path.unlink()
        except OSError:
            pass

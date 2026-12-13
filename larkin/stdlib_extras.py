"""Python backends for the v0.2.2 time/random/path/hash standard modules."""

from __future__ import annotations

import datetime as _datetime
import hashlib
import os
import random as _random
import time as _time
import zlib
from typing import Any

__all__ = [
    "crc32",
    "format_time",
    "hash_md5",
    "hash_sha1",
    "hash_sha256",
    "iso8601",
    "path_abspath",
    "path_basename",
    "path_dirname",
    "path_exists",
    "path_extname",
    "path_join",
    "path_normpath",
    "random_choice",
    "random_float",
    "random_int",
    "random_seed",
    "random_shuffle",
    "sleep_ms",
    "time_now",
    "unix_ms",
]

_RANDOM = _random.Random()


def time_now() -> float:
    return _time.time()


def unix_ms() -> int:
    return int(_time.time() * 1000)


def sleep_ms(milliseconds: int) -> None:
    if milliseconds < 0:
        raise ValueError("sleep duration must be non-negative")
    _time.sleep(milliseconds / 1000)


def format_time(unix: float, fmt: str) -> str:
    return _datetime.datetime.fromtimestamp(unix).strftime(fmt)


def iso8601(unix: float) -> str:
    return _datetime.datetime.fromtimestamp(unix).isoformat(timespec="seconds")


def random_seed(seed: int) -> None:
    _RANDOM.seed(seed)


def random_int(low: int, high: int) -> int:
    if low > high:
        raise ValueError("random_int requires low <= high")
    return _RANDOM.randint(low, high)


def random_float() -> float:
    return _RANDOM.random()


def random_choice(values: list[Any]) -> Any:
    if not values:
        raise ValueError("random_choice requires a non-empty array")
    return _RANDOM.choice(values)


def random_shuffle(values: list[Any]) -> list[Any]:
    copy = list(values)
    _RANDOM.shuffle(copy)
    return copy


def path_join(left: str, right: str) -> str:
    return os.path.join(left, right)


def path_basename(path: str) -> str:
    return os.path.basename(path)


def path_dirname(path: str) -> str:
    return os.path.dirname(path)


def path_extname(path: str) -> str:
    return os.path.splitext(path)[1]


def path_abspath(path: str) -> str:
    return os.path.abspath(path)


def path_normpath(path: str) -> str:
    return os.path.normpath(path)


def path_exists(path: str) -> bool:
    return os.path.exists(path)


def hash_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_sha1(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def hash_md5(text: str) -> str:
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def crc32(text: str) -> int:
    return zlib.crc32(text.encode("utf-8")) & 0xFFFFFFFF

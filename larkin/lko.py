"""LKO bytecode containers: hexadecimal text, checksums and optional Nestle layers.

An ``.lko`` file is a UTF-8 text file::

    LKO1
    {"format":"lko","lko_version":1,...}
    <hex digits, wrapped every 64 characters>

The payload is a zlib-compressed JSON program bundle produced by
:func:`larkin.bytecode.program_bundle`.  The header records the compiler
version, the Zlib payload size, a SHA-256 checksum and the optional obfuscation
parameters.  Keeping the container textual makes bytecode inspectable with
ordinary tools (and directly consumable by ``larkin decompile``).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import zlib
from pathlib import Path
from typing import Any, Mapping

from .bytecode import BytecodeError, validate_bundle

__all__ = [
    "LKO_MAGIC",
    "LKO_VERSION",
    "LkoError",
    "decode_text",
    "encode_bundle",
    "is_lko_text",
    "load_lko",
    "parse_lko",
    "write_lko",
]

LKO_MAGIC = "LKO1"
LKO_VERSION = 1
_HEX_WIDTH = 64


class LkoError(ValueError):
    """Raised for malformed or corrupted ``.lko`` containers."""


def _canonical_bytes(bundle: Mapping[str, Any]) -> bytes:
    return json.dumps(bundle, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def _xor_bytes(payload: bytes, key: str) -> bytes:
    key_bytes = key.encode("utf-8")
    if not key_bytes:
        raise LkoError("empty obfuscation key")
    return bytes(
        byte ^ key_bytes[index % len(key_bytes)]
        for index, byte in enumerate(payload)
    )


def encode_bundle(
    bundle: Mapping[str, Any],
    *,
    nestle: bool = False,
    key: str | None = None,
    strip_debug: bool = False,
    mangle: bool = False,
    symbols: Mapping[str, str] | None = None,
    compiler: str = "",
) -> str:
    """Serialize ``bundle`` to the textual ``.lko`` format.

    Args:
        bundle: linked program bundle.
        nestle: obfuscate the payload with a repeating XOR key.  This is a
            deterrence layer, not cryptography: the key is recoverable from the
            header and FlowerLarkin can reverse it.
        key: Nestle key (a random key is generated when omitted).
        strip_debug: record in the header that debug metadata was removed.
        mangle: record that symbol names were mangled.
        symbols: original-name mapping stored in the header for FlowerLarkin's
            ``--restore-names`` mode.
        compiler: compiler version string for the header.
    """
    raw = _canonical_bytes(bundle)
    checksum = hashlib.sha256(raw).hexdigest()
    compressed = zlib.compress(raw, 9)
    cipher = "none"
    header_key = ""
    if nestle:
        header_key = key if key is not None else secrets.token_hex(16)
        compressed = _xor_bytes(compressed, header_key)
        cipher = "xor"
    header: dict[str, Any] = {
        "format": "lko",
        "lko_version": LKO_VERSION,
        "compiler": compiler,
        "encoding": "hex",
        "compression": "zlib",
        "cipher": cipher,
        "payload_bytes": len(compressed),
        "checksum": checksum,
        "nestle": bool(nestle),
        "strip_debug": bool(strip_debug),
        "mangle": bool(mangle),
    }
    if header_key:
        header["key"] = base64.b64encode(header_key.encode("utf-8")).decode("ascii")
    if symbols:
        header["symbols"] = dict(sorted(symbols.items()))
    payload = compressed.hex()
    lines = [LKO_MAGIC, json.dumps(header, sort_keys=True)]
    lines.extend(
        payload[index : index + _HEX_WIDTH]
        for index in range(0, len(payload), _HEX_WIDTH)
    )
    return "\n".join(lines) + "\n"


def is_lko_text(text: str) -> bool:
    """Return ``True`` when ``text`` starts with the LKO magic line."""
    first = text.lstrip("\ufeff").splitlines()[:1]
    return bool(first) and first[0].strip() == LKO_MAGIC


def decode_text(text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Decode an ``.lko`` text into ``(bundle, header)``."""
    if not is_lko_text(text):
        raise LkoError(f"not an LKO container: missing {LKO_MAGIC!r} header")
    lines = text.lstrip("\ufeff").splitlines()
    if len(lines) < 3:
        raise LkoError("truncated LKO container")
    try:
        header = json.loads(lines[1])
    except json.JSONDecodeError as error:
        raise LkoError(f"invalid LKO header JSON: {error}") from None
    if not isinstance(header, dict) or header.get("format") != "lko":
        raise LkoError("invalid LKO header: expected format=json 'lko'")
    if header.get("lko_version") != LKO_VERSION:
        raise LkoError(
            f"unsupported LKO version {header.get('lko_version')!r}; "
            f"this tool reads version {LKO_VERSION}"
        )
    payload_hex = "".join(line.strip() for line in lines[2:] if line.strip())
    try:
        payload = bytes.fromhex(payload_hex)
    except ValueError as error:
        raise LkoError(f"LKO payload is not valid hexadecimal: {error}") from None
    expected = header.get("payload_bytes")
    if isinstance(expected, int) and expected != len(payload):
        raise LkoError(
            f"LKO payload length mismatch: header says {expected}, got {len(payload)}"
        )
    cipher = header.get("cipher", "none")
    if cipher == "xor":
        key_b64 = header.get("key")
        if not isinstance(key_b64, str) or not key_b64:
            raise LkoError("Nestle LKO container is missing its key")
        try:
            key = base64.b64decode(key_b64).decode("utf-8")
        except Exception as error:  # noqa: BLE001
            raise LkoError(f"invalid Nestle key: {error}") from None
        payload = _xor_bytes(payload, key)
    elif cipher != "none":
        raise LkoError(f"unsupported LKO cipher {cipher!r}")
    try:
        raw = zlib.decompress(payload)
    except zlib.error as error:
        raise LkoError(f"cannot decompress LKO payload: {error}") from None
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != header.get("checksum"):
        raise LkoError("LKO checksum mismatch: the file is corrupted or modified")
    try:
        bundle = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise LkoError(f"invalid LKO bundle JSON: {error}") from None
    if not isinstance(bundle, dict):
        raise LkoError("LKO payload must contain a program bundle object")
    try:
        validate_bundle(bundle)
    except BytecodeError as error:
        raise LkoError(f"invalid LKO program bundle: {error}") from None
    return bundle, header


def parse_lko(path: str | Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read and decode an ``.lko`` file."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise LkoError(f"cannot read LKO file: {error}") from None
    return decode_text(text)


def load_lko(path: str | Path) -> dict[str, Any]:
    """Read an ``.lko`` file and return just its program bundle."""
    bundle, _header = parse_lko(path)
    return bundle


def write_lko(
    path: str | Path,
    bundle: Mapping[str, Any],
    **kwargs: Any,
) -> Path:
    """Encode ``bundle`` and write it to ``path``."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(encode_bundle(bundle, **kwargs), encoding="utf-8")
    return output

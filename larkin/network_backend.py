"""Python backend for the v0.2.2 ``std::network`` module.

The Larkin standard library is a thin wrapper over this module.  It provides
the existing HTTP/HTTPS client plus raw TCP servers/connections for custom
payloads.  Sockets are synchronous (the VM is single-threaded); a Larkin server
calls ``accept`` in a loop and handles each connection inline.
"""

from __future__ import annotations

import base64
import socket
import urllib.request
from typing import Any

__all__ = ["NetworkBackend"]


class NetworkBackend:
    def __init__(self) -> None:
        self._handles: dict[int, socket.socket] = {}
        self._next_handle = 1

    # -- handle helpers ------------------------------------------------
    def _store(self, sock: socket.socket) -> int:
        handle = self._next_handle
        self._next_handle += 1
        self._handles[handle] = sock
        return handle

    def _get(self, handle: int) -> socket.socket:
        sock = self._handles.get(handle)
        if sock is None:
            raise OSError(f"invalid network handle {handle}")
        return sock

    def close_all(self) -> None:
        for sock in self._handles.values():
            try:
                sock.close()
            except OSError:
                pass
        self._handles.clear()

    # -- servers -------------------------------------------------------
    def listen(self, host: str, port: int) -> int:
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        server.listen(16)
        return self._store(server)

    def port(self, handle: int) -> int:
        return int(self._get(handle).getsockname()[1])

    def accept(self, handle: int) -> int:
        connection, _address = self._get(handle).accept()
        return self._store(connection)

    # -- connections ---------------------------------------------------
    def connect(self, host: str, port: int) -> int:
        return self._store(socket.create_connection((host, port), timeout=20))

    def send(self, handle: int, text: str) -> None:
        self._get(handle).sendall(text.encode("utf-8"))

    def send_base64(self, handle: int, data: str) -> None:
        try:
            raw = base64.b64decode(data)
        except Exception as error:  # noqa: BLE001
            raise OSError(f"invalid Base64 payload: {error}") from None
        self._get(handle).sendall(raw)

    def recv(self, handle: int, limit: int) -> str:
        data = self._get(handle).recv(limit)
        return data.decode("utf-8", errors="replace")

    def recv_base64(self, handle: int, limit: int) -> str:
        data = self._get(handle).recv(limit)
        return base64.b64encode(data).decode("ascii")

    def close(self, handle: int) -> None:
        sock = self._handles.pop(handle, None)
        if sock is not None:
            sock.close()

    def settimeout(self, handle: int, milliseconds: int) -> None:
        if milliseconds < 0:
            raise OSError("timeout must be non-negative")
        self._get(handle).settimeout(None if milliseconds == 0 else milliseconds / 1000)

    # -- HTTP ----------------------------------------------------------
    def _http_headers(self, headers_text: str) -> dict[str, str]:
        headers: dict[str, str] = {}
        if isinstance(headers_text, str) and headers_text:
            for line in headers_text.splitlines():
                if ":" in line:
                    key, value = line.split(":", 1)
                    headers[key.strip()] = value.strip()
        return headers

    def http_request(
        self,
        method: str,
        url: str,
        headers_text: str,
        body: str | None,
        timeout: float = 20.0,
        *,
        binary: bool = False,
    ) -> str:
        data: bytes | None
        if body is None:
            data = None
        elif binary:
            try:
                data = base64.b64decode(body)
            except Exception as error:  # noqa: BLE001
                raise OSError(f"invalid Base64 payload: {error}") from None
        else:
            data = body.encode("utf-8") if body else None
        request = urllib.request.Request(
            url,
            data=data,
            headers=self._http_headers(headers_text),
            method=method.upper(),
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            header_text = "\n".join(
                f"{key}: {value}" for key, value in response.headers.items()
            )
            body_text = (
                base64.b64encode(raw).decode("ascii")
                if binary
                else raw.decode("utf-8", errors="replace")
            )
            return f"{response.status}\n{header_text}\n{body_text}"

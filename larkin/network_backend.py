"""Python backend for the ``std::network`` module.

The Larkin standard library is a thin wrapper over this module.  It provides
an HTTP/HTTPS client, raw TCP servers/connections for custom payloads, UDP
datagrams, DNS resolution, non-blocking polls and URL escaping (0.2.5).
Sockets are synchronous (the VM is single-threaded); a Larkin server calls
``accept`` in a loop and handles each connection inline.
"""

from __future__ import annotations

import base64
import select
import socket
import urllib.parse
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

    def peer(self, handle: int) -> str:
        host, port = self._get(handle).getpeername()[:2]
        return f"{host}:{port}"

    def local(self, handle: int) -> str:
        host, port = self._get(handle).getsockname()[:2]
        return f"{host}:{port}"

    def available(self, handle: int) -> int:
        readable, _, _ = select.select([self._get(handle)], [], [], 0)
        return 1 if readable else 0

    def try_accept(self, handle: int) -> int:
        """Non-blocking accept; returns -1 when no client is waiting."""
        server = self._get(handle)
        server.setblocking(False)
        try:
            connection, _address = server.accept()
        except (BlockingIOError, OSError):
            return -1
        finally:
            server.setblocking(True)
        connection.setblocking(True)
        return self._store(connection)

    @staticmethod
    def resolve(host: str) -> list[str]:
        seen: list[str] = []
        for info in socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP):
            address = str(info[4][0])
            if address not in seen:
                seen.append(address)
        return seen

    # -- UDP datagrams -------------------------------------------------
    def udp_listen(self, host: str, port: int) -> int:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        return self._store(sock)

    def _udp_payload(self, data: str, binary: bool) -> bytes:
        if binary:
            try:
                return base64.b64decode(data)
            except Exception as error:  # noqa: BLE001
                raise OSError(f"invalid Base64 payload: {error}") from None
        return data.encode("utf-8")

    def udp_send(self, handle: int, host: str, port: int,
                 data: str, binary: bool = False) -> None:
        self._get(handle).sendto(self._udp_payload(data, binary), (host, port))

    def udp_recv(self, handle: int, limit: int,
                 binary: bool = False) -> list[str]:
        data, address = self._get(handle).recvfrom(limit)
        source = f"{address[0]}:{address[1]}"
        payload = (
            base64.b64encode(data).decode("ascii")
            if binary
            else data.decode("utf-8", errors="replace")
        )
        return [source, payload]

    # -- URL helpers ---------------------------------------------------
    @staticmethod
    def url_encode(text: str) -> str:
        return urllib.parse.quote(text, safe="")

    @staticmethod
    def url_decode(text: str) -> str:
        return urllib.parse.unquote(text)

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
            return f"{response.status}\n{header_text}\n\n{body_text}"

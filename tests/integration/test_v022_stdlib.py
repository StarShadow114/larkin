"""Integration tests for v0.2.2 AST and standard-library extensions."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARKIN = REPO_ROOT / "bin" / "larkin"


def _run_source(source: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT)
    environment.setdefault("LARKIN_LANG", "en")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "main.lk"
        path.write_text(source, encoding="utf-8")
        return subprocess.run(
            [str(LARKIN), "run", str(path)],
            input=stdin,
            capture_output=True,
            text=True,
            cwd=str(REPO_ROOT),
            env=environment,
            timeout=120,
        )


class AstExtensionTests(unittest.TestCase):
    def test_tokens_validate_format_symbols(self) -> None:
        result = _run_source(
            "import std::ast\n"
            "fn main() -> Void {\n"
            '    let source = "fn hello() -> Void { println(\\"x\\") }"\n'
            "    println(str(ast::validate(source)))\n"
            "    println(ast::symbols(source))\n"
            '    println(str(len(ast::tokens("let x = 1;")) > 0))\n'
            '    println(str(len(ast::diagnostics("fn {")) > 0))\n' 
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("true", result.stdout)
        self.assertIn('"symbols"', result.stdout)
        self.assertIn('"hello"', result.stdout)

    def test_format_source(self) -> None:
        result = _run_source(
            "import std::ast\n"
            "fn main() -> Void {\n"
            '    println(ast::format("fn  main()->Void{println(\\"x\\")}"))\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('fn main() -> Void { println("x") }', result.stdout)


class MiscStdlibTests(unittest.TestCase):
    def test_time_random_path_hash(self) -> None:
        result = _run_source(
            "import std::time\n"
            "import std::random\n"
            "import std::path\n"
            "import std::hash\n"
            "fn main() -> Void {\n"
            "    random::seed(7)\n"
            "    println(str(random::int(1, 6) >= 1))\n"
            "    println(path::join(\"a\", \"b.txt\"))\n"
            "    println(path::basename(\"/tmp/x.lk\"))\n"
            "    println(path::extname(\"x.lk\"))\n"
            "    println(hash::sha256(\"abc\"))\n"
            "    println(str(hash::crc32(\"abc\")))\n"
            "    println(str(time::unix_ms() > 0))\n"
            "    time::sleep_ms(1)\n"
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.splitlines()
        self.assertEqual(lines[0], "true")
        self.assertEqual(lines[1], "a/b.txt")
        self.assertEqual(lines[2], "x.lk")
        self.assertEqual(lines[3], ".lk")
        self.assertEqual(
            lines[4],
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        )
        self.assertEqual(lines[5], "891568578")
        self.assertEqual(lines[6], "true")


class NetworkServerTests(unittest.TestCase):
    def test_tcp_server_accepts_custom_payload(self) -> None:
        source = (
            "import std::network\n"
            "fn main() -> Void {\n"
            '    let server = network::listen("127.0.0.1", 0)\n'
            "    println(str(server.port()))\n"
            "    let conn = server.accept()\n"
            "    let payload = conn.recv(4096)\n"
            '    conn.send("echo:" + payload)\n'
            "    conn.close()\n"
            "    server.close()\n"
            "}\n"
        )
        environment = dict(os.environ)
        environment["PYTHONPATH"] = str(REPO_ROOT)
        environment.setdefault("LARKIN_LANG", "en")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "server.lk"
            path.write_text(source, encoding="utf-8")
            process = subprocess.Popen(
                [str(LARKIN), "run", str(path)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(REPO_ROOT),
                env=environment,
            )
            try:
                port_line = process.stdout.readline().strip()
                port = int(port_line)
                import socket

                client = socket.create_connection(("127.0.0.1", port), timeout=5)
                client.sendall(b"custom-payload")
                reply = client.recv(4096)
                client.close()
                self.assertEqual(reply, b"echo:custom-payload")
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertEqual(stdout, "")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()

    def test_network_client_connect(self) -> None:
        import socket
        import threading

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        received: list[bytes] = []

        def serve() -> None:
            connection, _ = server.accept()
            received.append(connection.recv(1024))
            connection.sendall(b"server-reply")
            connection.close()
            server.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        result = _run_source(
            "import std::network\n"
            "fn main() -> Void {\n"
            f'    let conn = network::connect("127.0.0.1", {port})\n'
            '    conn.send("client-payload")\n'
            "    println(conn.recv(1024))\n"
            "    conn.close()\n"
            "}\n"
        )
        thread.join(timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(received, [b"client-payload"])
        self.assertEqual(result.stdout, "server-reply\n")


if __name__ == "__main__":
    unittest.main()

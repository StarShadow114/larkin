"""Integration tests for 0.2.5-PreRelease1: ``std::yml`` and network extensions.

Programs are compiled and run with the real CLI; networking tests only use the
loopback interface, so no external service is required.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LARKIN = REPO_ROOT / "bin" / "larkin"


def _run_source(source: str) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT)
    environment.setdefault("LARKIN_LANG", "en")
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "main.lk"
        path.write_text(source, encoding="utf-8")
        return subprocess.run(
            [str(LARKIN), "run", str(path)], capture_output=True, text=True,
            cwd=str(path.parent), env=environment, timeout=120,
        )


def _check_source(source: str) -> subprocess.CompletedProcess[str]:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(REPO_ROOT)
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "main.lk"
        path.write_text(source, encoding="utf-8")
        return subprocess.run(
            [str(LARKIN), "check", str(path)], capture_output=True, text=True,
            cwd=str(path.parent), env=environment, timeout=120,
        )


class YmlModuleTests(unittest.TestCase):
    def test_parse_query_and_stringify(self) -> None:
        result = _run_source(
            "import std::yml\n"
            "fn main() -> Void {\n"
            '    let doc = yml::parse("name: demo\\nports:\\n  - 80\\n'
            '  - 443\\nnested:\\n  ok: true\\n")\n'
            '    println(yml::kind_of(doc))\n'
            '    println(str(yml::get(doc, "name")))\n'
            '    println(str(yml::array_len(yml::get(doc, "ports"))))\n'
            '    println(str(yml::array_get(yml::get(doc, "ports"), 1)))\n'
            '    println(str(yml::get(yml::get(doc, "nested"), "ok")))\n'
            '    println(str(len(yml::keys(doc))))\n'
            '    println(yml::stringify(doc))\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "map\ndemo\n2\n443\ntrue\n3\n"
            "name: demo\nports:\n  - 80\n  - 443\nnested:\n  ok: true\n\n",
        )

    def test_parse_file_and_scalar_conversions(self) -> None:
        result = _run_source(
            "import std::yml\n"
            "import std::io\n"
            "fn main() -> Void {\n"
            '    io::write_file("data.yml", "count: 7\\nflag: false\\n")\n'
            '    let doc = yml::parse_file("data.yml")\n'
            '    println(str(yml::as_int(yml::get(doc, "count")) + 1))\n'
            '    println(yml::kind_of(yml::get(doc, "flag")))\n'
            '    println(yml::kind_of(yml::get(doc, "missing")))\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "8\nbool\nnull\n")

    def test_invalid_yaml_reports_r0014(self) -> None:
        result = _run_source(
            "import std::yml\n"
            "fn main() -> Void {\n"
            '    println(yml::kind_of(yml::parse("a: [1,\\n  2]")))\n'
            "}\n"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("R0014", result.stdout + result.stderr)


class NetworkExtensionTests(unittest.TestCase):
    def test_url_helpers_query_and_dns(self) -> None:
        result = _run_source(
            "import std::network\n"
            "fn main() -> Void {\n"
            '    println(network::url_encode("a b&c=中文"))\n'
            '    println(network::url_decode("a%20b%26c"))\n'
            '    println(network::query(["q=a b", "n=1"]))\n'
            '    println(str(len(network::resolve("localhost")) > 0))\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout,
            "a%20b%26c%3D%E4%B8%AD%E6%96%87\na b&c\nq%3Da%20b&n%3D1\ntrue\n",
        )

    def test_tcp_extensions_and_udp_loopback(self) -> None:
        result = _run_source(
            "import std::network\n"
            "fn main() -> Void {\n"
            '    let server = network::listen("127.0.0.1", 0)\n'
            '    let client = network::connect("127.0.0.1", server.port())\n'
            '    println(str(client.peer() == server.local()))\n'
            '    client.send("ping")\n'
            '    let conn = server.try_accept()\n'
            '    conn!.settimeout(1000)\n'
            '    println(str(conn!.available()))\n'
            '    println(conn!.recv(64))\n'
            '    conn!.close()\n'
            '    client.close()\n'
            '    server.close()\n'
            '    let udp = network::listen_udp("127.0.0.1", 0)\n'
            '    udp.send("127.0.0.1", udp.port(), "hello")\n'
            '    println(udp.recv(64)[1])\n'
            '    udp.send_base64("127.0.0.1", udp.port(), "aGk=")\n'
            '    println(udp.recv_base64(64)[1])\n'
            '    udp.close()\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "true\n1\nping\nhello\naGk=\n")

    def test_http_verbs_typecheck(self) -> None:
        result = _check_source(
            "import std::network\n"
            "fn main() -> Void {\n"
            '    let a = network::put("http://localhost/x", "1")\n'
            '    let b = network::patch("http://localhost/x", "2")\n'
            '    let c = network::delete("http://localhost/x")\n'
            '    let d = network::head("http://localhost/x")\n'
            '    let e = network::get_timeout("http://localhost/x", 100)\n'
            '    let f = network::post_timeout("http://localhost/x", "3", 100)\n'
            '    println(a.status + b.status + c.status + d.status + e.status + f.status)\n'
            "}\n"
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

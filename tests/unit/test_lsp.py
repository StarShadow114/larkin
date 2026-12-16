"""Unit tests for the Larkin language server (:mod:`larkin.lsp`).

Covers the JSON-RPC framing/encoding helpers, message dispatch (lifecycle,
errors, document sync) and the completion/hover/definition/document-symbol
features on tiny in-memory documents.  No subprocess or running server is
required.
"""

from __future__ import annotations

import io
import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from larkin.lsp import (
    JsonRpcError,
    Server,
    analyze_document,
    completion_items,
    folding_ranges,
    signature_help,
    definition_at,
    document_symbols,
    encode_message,
    hover_at,
    offset_to_position,
    position_to_offset,
    read_message,
    write_message,
)

SIMPLE = """fn helper(value: Int) -> Int {
    return value + 1
}

fn main() -> Void {
    let mut total: Int = 0
    total = helper(total)
    println(total)
}
"""

STRUCT = """struct Point {
    x: Int,
    y: Int,
}

fn main() -> Void {
}
"""

URI = "file:///tmp/larkin-lsp-test/main.lk"


def make_server() -> tuple[Server, list]:
    sent: list = []
    return Server(send=sent.append, stderr=io.StringIO()), sent


def published(sent: list) -> list:
    return [m for m in sent if m.get("method") == "textDocument/publishDiagnostics"]


class FramingTests(unittest.TestCase):
    def test_encode_message_has_byte_accurate_content_length(self) -> None:
        message = {"jsonrpc": "2.0", "id": 1, "result": "héllo 😀"}
        encoded = encode_message(message)
        header, _, body = encoded.partition(b"\r\n\r\n")
        declared = None
        for line in header.split(b"\r\n"):
            name, _, value = line.partition(b":")
            if name.strip().lower() == b"content-length":
                declared = int(value.strip())
        self.assertIsNotNone(declared)
        self.assertEqual(declared, len(body))
        self.assertEqual(json.loads(body.decode("utf-8")), message)

    def test_roundtrip(self) -> None:
        stream = io.BytesIO()
        message = {"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": {}}
        write_message(stream, message)
        stream.seek(0)
        self.assertEqual(read_message(stream), message)

    def test_multiple_messages_in_sequence(self) -> None:
        stream = io.BytesIO()
        write_message(stream, {"jsonrpc": "2.0", "id": 1, "result": 1})
        write_message(stream, {"jsonrpc": "2.0", "id": 2, "result": 2})
        stream.seek(0)
        self.assertEqual(read_message(stream)["result"], 1)
        self.assertEqual(read_message(stream)["result"], 2)

    def test_lowercase_headers_and_lf_terminator(self) -> None:
        stream = io.BytesIO(b"content-length: 2\n\n{}")
        self.assertEqual(read_message(stream), {})

    def test_eof_returns_none(self) -> None:
        self.assertIsNone(read_message(io.BytesIO(b"")))
        self.assertIsNone(read_message(io.BytesIO(b"Content-Length: 10\r\n\r\nabc")))

    def test_malformed_json_raises_parse_error(self) -> None:
        with self.assertRaises(JsonRpcError) as context:
            read_message(io.BytesIO(b"Content-Length: 3\r\n\r\n{b!"))
        self.assertEqual(context.exception.code, -32700)

    def test_missing_and_invalid_content_length(self) -> None:
        with self.assertRaises(JsonRpcError) as context:
            read_message(io.BytesIO(b"Content-Type: text/plain\r\n\r\n{}"))
        self.assertEqual(context.exception.code, -32700)
        with self.assertRaises(JsonRpcError):
            read_message(io.BytesIO(b"Content-Length: nope\r\n\r\n{}"))


class PositionTests(unittest.TestCase):
    def test_offsets_and_positions_roundtrip(self) -> None:
        text = "ab\ncd"
        self.assertEqual(offset_to_position(text, 0), {"line": 0, "character": 0})
        self.assertEqual(offset_to_position(text, 4), {"line": 1, "character": 1})
        self.assertEqual(position_to_offset(text, {"line": 1, "character": 1}), 4)
        self.assertEqual(position_to_offset(text, {"line": 0, "character": 2}), 2)

    def test_utf16_code_units(self) -> None:
        text = "a\U0001F600b"
        self.assertEqual(offset_to_position(text, 2), {"line": 0, "character": 3})
        self.assertEqual(position_to_offset(text, {"line": 0, "character": 3}), 2)

    def test_clamps_out_of_range_positions(self) -> None:
        text = "abc"
        self.assertEqual(position_to_offset(text, {"line": 99, "character": 99}), 3)
        self.assertEqual(position_to_offset(text, {"line": -1, "character": -5}), 0)
        self.assertEqual(offset_to_position(text, 999), {"line": 0, "character": 3})


class DispatchTests(unittest.TestCase):
    def test_initialize_capabilities(self) -> None:
        server, _sent = make_server()
        response = server.handle(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"rootUri": None}}
        )
        self.assertEqual(response["id"], 1)
        capabilities = response["result"]["capabilities"]
        self.assertEqual(capabilities["textDocumentSync"]["change"], 2)
        self.assertEqual(capabilities["completionProvider"]["triggerCharacters"], [".", ":"])
        self.assertTrue(capabilities["hoverProvider"])
        self.assertTrue(capabilities["definitionProvider"])
        self.assertTrue(capabilities["documentSymbolProvider"])
        self.assertTrue(capabilities["signatureHelpProvider"])
        self.assertTrue(capabilities["foldingRangeProvider"])

    def test_unknown_method_returns_method_not_found(self) -> None:
        server, _sent = make_server()
        response = server.handle({"jsonrpc": "2.0", "id": 3, "method": "textDocument/rename"})
        self.assertEqual(response["error"]["code"], -32601)

    def test_unknown_notification_is_ignored(self) -> None:
        server, _sent = make_server()
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "custom/whatever"}))
        self.assertIsNone(server.handle({"jsonrpc": "2.0", "method": "$/setTrace"}))

    def test_invalid_message_shape(self) -> None:
        server, _sent = make_server()
        self.assertEqual(server.handle(["nope"])["error"]["code"], -32600)
        self.assertIsNone(server.handle({"jsonrpc": "2.0"}))

    def test_missing_params_returns_invalid_params(self) -> None:
        server, _sent = make_server()
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "textDocument/completion",
                "params": {"textDocument": {"uri": URI}},
            }
        )
        self.assertEqual(response["error"]["code"], -32602)

    def test_shutdown_and_exit(self) -> None:
        server, _sent = make_server()
        server.handle({"jsonrpc": "2.0", "id": 1, "method": "shutdown"})
        self.assertTrue(server.shutdown_received)
        server.handle({"jsonrpc": "2.0", "method": "exit"})
        self.assertTrue(server.exit_requested)
        self.assertEqual(server.exit_code, 0)

    def test_exit_without_shutdown_exits_nonzero(self) -> None:
        server, _sent = make_server()
        server.handle({"jsonrpc": "2.0", "method": "exit"})
        self.assertEqual(server.exit_code, 1)


class DocumentSyncTests(unittest.TestCase):
    def _open(self, server: Server, text: str = SIMPLE) -> None:
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {
                    "textDocument": {
                        "uri": URI,
                        "languageId": "larkin",
                        "version": 1,
                        "text": text,
                    }
                },
            }
        )

    def test_did_open_publishes_diagnostics(self) -> None:
        server, sent = make_server()
        self._open(server, "fn main() -> Void {\n    let x = missing_name\n}\n")
        notifications = published(sent)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0]["params"]["uri"], URI)
        self.assertEqual(notifications[0]["params"]["version"], 1)
        diagnostics = notifications[0]["params"]["diagnostics"]
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["source"], "larkin")
        self.assertTrue(diagnostics[0]["code"].startswith(("E", "W")))
        self.assertIn(diagnostics[0]["severity"], (1, 2))

    def test_did_change_full_and_incremental(self) -> None:
        server, sent = make_server()
        self._open(server, "ab")
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": URI, "version": 2},
                    "contentChanges": [
                        {
                            "range": {
                                "start": {"line": 0, "character": 1},
                                "end": {"line": 0, "character": 1},
                            },
                            "text": "X",
                        }
                    ],
                },
            }
        )
        self.assertEqual(server.documents[URI].text, "aXb")
        self.assertEqual(server.documents[URI].version, 2)
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": URI, "version": 3},
                    "contentChanges": [{"text": "replacement"}],
                },
            }
        )
        self.assertEqual(server.documents[URI].text, "replacement")
        self.assertEqual(published(sent)[-1]["params"]["version"], 3)

    def test_did_save_updates_text(self) -> None:
        server, _sent = make_server()
        self._open(server)
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didSave",
                "params": {"textDocument": {"uri": URI}, "text": "fn main() -> Void {\n}\n"},
            }
        )
        self.assertIn("fn main", server.documents[URI].text)

    def test_did_close_clears_diagnostics(self) -> None:
        server, sent = make_server()
        self._open(server)
        server.handle(
            {"jsonrpc": "2.0", "method": "textDocument/didClose",
             "params": {"textDocument": {"uri": URI}}}
        )
        self.assertNotIn(URI, server.documents)
        self.assertEqual(published(sent)[-1]["params"]["diagnostics"], [])

    def test_configuration_change_sets_language(self) -> None:
        server, _sent = make_server()
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "workspace/didChangeConfiguration",
                "params": {"settings": {"larkin": {"lang": "zh", "diagnostics": False}}},
            }
        )
        self.assertEqual(server.overrides["lang"], "zh")
        self.assertFalse(server.overrides["diagnostics"])


class FeatureTests(unittest.TestCase):
    def test_completion_on_document(self) -> None:
        labels = {item["label"] for item in completion_items(SIMPLE, None, {"line": 6, "character": 8})}
        for expected in ("fn", "let", "Int", "println", "helper", "total", "std::io"):
            self.assertIn(expected, labels)

    def test_completion_on_empty_document_does_not_crash(self) -> None:
        labels = {item["label"] for item in completion_items("", None, {"line": 0, "character": 0})}
        self.assertIn("fn", labels)
        self.assertIn("println", labels)

    def test_member_completion_after_dot(self) -> None:
        source = "let p = Point { x: 1, y: 2 }\np."
        items = completion_items(source, None, {"line": 1, "character": 2})
        labels = {item["label"] for item in items}
        self.assertIn("read", labels)

    def test_std_module_completion(self) -> None:
        items = completion_items("std::", None, {"line": 0, "character": 5})
        labels = {item["label"] for item in items}
        self.assertIn("io", labels)

    def test_hover_keyword_type_and_declaration(self) -> None:
        keyword = hover_at(SIMPLE, None, {"line": 0, "character": 1})
        self.assertIn("keyword", keyword["contents"]["value"])
        type_hover = hover_at(SIMPLE, None, {"line": 0, "character": 18})
        self.assertIn("64-bit", type_hover["contents"]["value"])
        declaration = hover_at(SIMPLE, None, {"line": 0, "character": 4})
        self.assertIn("helper", declaration["contents"]["value"])
        self.assertIsNone(hover_at(SIMPLE, None, {"line": 6, "character": 30}))

    def test_definition_points_at_declaration(self) -> None:
        location = definition_at(SIMPLE, None, {"line": 6, "character": 13}, URI)
        self.assertIsNotNone(location)
        self.assertEqual(location["uri"], URI)
        self.assertEqual(location["range"]["start"]["line"], 0)

    def test_document_symbols(self) -> None:
        symbols = document_symbols(SIMPLE, None)
        self.assertEqual([symbol["name"] for symbol in symbols], ["helper", "main"])
        self.assertIn("fn helper", symbols[0]["detail"])

    def test_document_symbols_struct_members(self) -> None:
        symbols = document_symbols(STRUCT, None)
        self.assertEqual(symbols[0]["name"], "Point")
        children = symbols[0].get("children", [])
        self.assertEqual([child["name"] for child in children], ["x", "y"])

    def test_analyze_valid_document_has_no_diagnostics(self) -> None:
        self.assertEqual(analyze_document('fn main() -> Void {\n    println("hi")\n}\n', None), [])

    def test_analyze_invalid_document_reports_compiler_diagnostics(self) -> None:
        diagnostics = analyze_document("fn main() -> Void {\n    let x = missing_name\n}\n", None)
        self.assertTrue(diagnostics)
        self.assertTrue(all(item["source"] == "larkin" for item in diagnostics))
        errors = [item for item in diagnostics if item["severity"] == 1]
        self.assertTrue(errors)
        self.assertTrue(any(item["code"].startswith("E") for item in errors))

    def test_dispatch_completion_uses_open_document(self) -> None:
        server, _sent = make_server()
        server.handle(
            {
                "jsonrpc": "2.0",
                "method": "textDocument/didOpen",
                "params": {
                    "textDocument": {
                        "uri": URI, "languageId": "larkin", "version": 1, "text": SIMPLE,
                    }
                },
            }
        )
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 9,
                "method": "textDocument/completion",
                "params": {
                    "textDocument": {"uri": URI},
                    "position": {"line": 6, "character": 8},
                },
            }
        )
        self.assertEqual(response["id"], 9)
        labels = {item["label"] for item in response["result"]}
        self.assertIn("helper", labels)


class SignatureAndFoldingTests(unittest.TestCase):
    def test_signature_help_for_user_function(self) -> None:
        result = signature_help(SIMPLE, None, {"line": 6, "character": 22})
        self.assertIsNotNone(result)
        signature = result["signatures"][0]
        self.assertIn("fn helper", signature["label"])
        self.assertEqual(signature["parameters"][0]["label"], "value")

    def test_signature_help_for_builtin(self) -> None:
        source = 'fn main() -> Void { println(1) }\n'
        result = signature_help(source, None, {"line": 0, "character": 24})
        self.assertIsNotNone(result)
        self.assertIn("println", result["signatures"][0]["label"])

    def test_folding_ranges_include_functions(self) -> None:
        ranges = folding_ranges(SIMPLE, None)
        self.assertTrue(any(item["startLine"] == 0 and item["endLine"] >= 1 for item in ranges))

    def test_script_analysis_does_not_require_main(self) -> None:
        self.assertEqual(analyze_document("let x = 1\nprintln(str(x))\n", Path("script.lks")), [])


class LowMemoryTests(unittest.TestCase):
    def test_termux_default_is_save_only_with_project_analysis(self) -> None:
        with patch.dict(os.environ, {"TERMUX_VERSION": "0.118", "PREFIX": "/data/data/com.termux/files/usr"}):
            server, sent = make_server()
            server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
            self.assertFalse(server.overrides["diagnostics_on_change"])
            # v0.2.4-Snapshot1: directory scanning is lightweight and stays on
            # even in Termux light mode, so project/std imports resolve.
            self.assertTrue(server.overrides["project_analysis"])
            uri = "file:///tmp/termux.lk"
            server.handle({
                "jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {"uri": uri, "languageId": "larkin", "version": 1, "text": SIMPLE}},
            })
            opened = len(published(sent))
            server.handle({
                "jsonrpc": "2.0", "method": "textDocument/didChange",
                "params": {
                    "textDocument": {"uri": uri, "version": 2},
                    "contentChanges": [{"text": SIMPLE + "\n"}],
                },
            })
            self.assertEqual(len(published(sent)), opened)
            server.handle({
                "jsonrpc": "2.0", "method": "textDocument/didSave",
                "params": {"textDocument": {"uri": uri}, "text": SIMPLE + "\n"},
            })
            self.assertGreater(len(published(sent)), opened)

    def test_light_setting_keeps_project_analysis_enabled(self) -> None:
        server, _sent = make_server()
        server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"initializationOptions": {"larkin": {"light": True}}},
        })
        self.assertTrue(server.overrides["project_analysis"])
        self.assertFalse(server.overrides["diagnostics_on_change"])

    def test_explicit_project_analysis_false_is_respected(self) -> None:
        server, _sent = make_server()
        server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"initializationOptions": {"larkin": {"project_analysis": False}}},
        })
        self.assertFalse(server.overrides["project_analysis"])

    def test_light_mode_still_offers_completion(self) -> None:
        with patch.dict(os.environ, {"TERMUX_VERSION": "0.118", "PREFIX": "/data/data/com.termux/files/usr"}):
            server, _sent = make_server()
            server.handle({
                "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {},
            })
            uri = "file:///tmp/termux-complete/main.lk"
            server.handle({
                "jsonrpc": "2.0", "method": "textDocument/didOpen",
                "params": {"textDocument": {
                    "uri": uri, "languageId": "larkin", "version": 1, "text": SIMPLE,
                }},
            })
            response = server.handle({
                "jsonrpc": "2.0", "id": 2, "method": "textDocument/completion",
                "params": {
                    "textDocument": {"uri": uri},
                    "position": {"line": 6, "character": 12},
                },
            })
            labels = {item["label"] for item in response["result"]}
            self.assertIn("helper", labels)
            self.assertIn("println", labels)

    def test_completion_on_invalid_class_does_not_hang(self) -> None:
        source = (
            "class A { @attr fn f(self) -> Void { } }\n"
            "fn main() -> Void {\n    \n}\n"
        )
        server, _sent = make_server()
        uri = "file:///tmp/broken-class/main.lk"
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": uri, "languageId": "larkin", "version": 1, "text": source,
            }},
        })
        response = server.handle({
            "jsonrpc": "2.0", "id": 3, "method": "textDocument/completion",
            "params": {
                "textDocument": {"uri": uri},
                "position": {"line": 2, "character": 4},
            },
        })
        labels = {item["label"] for item in response["result"]}
        self.assertIn("fn", labels)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

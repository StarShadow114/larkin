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

from larkin import lsp_project
from larkin.lsp import (
    JsonRpcError,
    Server,
    analyze_document,
    analyze_vas_source,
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
    vas_completion_items,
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
VAS_URI = "file:///tmp/larkin-lsp-test/boot.vas"
VAS_PATH = Path("/tmp/larkin-lsp-test/boot.vas")

FULL_ENV = {"TERMUX_VERSION": "", "PREFIX": "/usr", "LARKIN_LSP_LIGHT": ""}

# A valid VirtualASM program: labels (one sharing a line with another label),
# registers, a CALL_LK export reference and comments.
VAS_VALID = """start:
    MOVI r0, 7
    MOVI r1, 3
    ADD r2, r0, r1
loop: JMP loop
    CALL_LK kernel_main
    HALT
"""

# Unknown mnemonic on line 3 (1-based) -> VASM102 at LSP line 2.
VAS_INVALID = """; a comment
SET_SP 65536
FROB r0, r1
HALT
"""

# All 39 VirtualASM mnemonics from VASM_SPEC.md.
VAS_MNEMONICS = (
    "MOVI", "MOV", "ADD", "SUB", "MUL", "DIV", "MOD", "AND", "OR", "XOR",
    "NEG", "NOT", "CMP", "JMP", "JZ", "JEQ", "JNZ", "JGT", "JLT", "LOAD",
    "STORE", "PUSH", "POP", "CALL", "RET", "SET_SP", "GET_SP", "SET_PC",
    "GET_PC", "PRIV_ON", "PRIV_OFF", "CALL_LK", "INT", "IRET", "EI", "DI",
    "HALT", "HLT", "NOP",
)


def vas_engine_available() -> bool:
    """True when the VirtualASM assembler (:mod:`larkin.vas`) can be used."""
    try:
        from larkin import vas
    except Exception:
        return False
    return callable(getattr(vas, "assemble", None))


VAS_ENGINE = vas_engine_available()
requires_vas = unittest.skipUnless(VAS_ENGINE, "larkin.vas assembler is not available")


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
        self.assertEqual(capabilities["completionProvider"]["triggerCharacters"], [".", ":", "<"])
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


# --------------------------------------------------------------------------
# VirtualASM (.vas) support (v0.2.4-PreRelease1)
# --------------------------------------------------------------------------


def make_vas_server() -> tuple[Server, list]:
    """A server with deterministic full-mode settings (publishes on change)."""
    sent: list = []
    with patch.dict(os.environ, FULL_ENV):
        server = Server(send=sent.append, stderr=io.StringIO())
    return server, sent


class VasCompletionTests(unittest.TestCase):
    def test_vas_completion_includes_mnemonics_registers_and_labels(self) -> None:
        items = completion_items(VAS_VALID, VAS_PATH, {"line": 3, "character": 6})
        labels = {item["label"] for item in items}
        for mnemonic in VAS_MNEMONICS:
            self.assertIn(mnemonic, labels)
        for register in ("r0", "r1", "r2", "r15"):
            self.assertIn(register, labels)
        self.assertIn("start", labels)
        self.assertIn("loop", labels)

    def test_vas_completion_items_have_valid_shape(self) -> None:
        items = vas_completion_items(VAS_VALID, VAS_PATH, {"line": 0, "character": 0})
        self.assertTrue(items)
        by_label = {item["label"]: item for item in items}
        for item in items:
            self.assertIsInstance(item.get("label"), str)
            self.assertTrue(item["label"])
            self.assertIsInstance(item.get("kind"), int)
            self.assertIsInstance(item.get("detail"), str)
            self.assertIsInstance(item.get("insertText"), str)
            documentation = item.get("documentation")
            self.assertIsInstance(documentation, dict)
            self.assertEqual(documentation.get("kind"), "markdown")
            self.assertTrue(documentation.get("value"))
            self.assertIn(item.get("insertTextFormat", 1), (1, 2))
        # Operand instructions become snippets; zero-operand ones stay plain.
        self.assertEqual(by_label["MOVI"]["insertTextFormat"], 2)
        self.assertIn("${1:rD}", by_label["MOVI"]["insertText"])
        self.assertIn("MOVI rD, imm", by_label["MOVI"]["detail"])
        self.assertEqual(by_label["HALT"]["insertText"], "HALT")
        self.assertNotIn("insertTextFormat", by_label["HALT"])
        self.assertEqual(by_label["r0"]["insertText"], "r0")
        self.assertEqual(by_label["start"]["insertText"], "start")

    def test_vas_completion_on_empty_document(self) -> None:
        items = completion_items("", VAS_PATH, {"line": 0, "character": 0})
        labels = {item["label"] for item in items}
        self.assertIn("MOVI", labels)
        self.assertIn("r0", labels)
        self.assertIn("HALT", labels)

    def test_vas_completion_labels_come_from_buffer(self) -> None:
        source = "; fake: not a label\n# other: nope\nreal:\n    HALT\n"
        labels = {
            item["label"]
            for item in completion_items(source, VAS_PATH, {"line": 3, "character": 4})
        }
        self.assertIn("real", labels)
        self.assertNotIn("fake", labels)
        self.assertNotIn("other", labels)

    def test_vas_completion_registers_include_higher_used_register(self) -> None:
        source = "MOVI r20, 1\n; r99 in a comment\nHALT\n"
        labels = {
            item["label"]
            for item in completion_items(source, VAS_PATH, {"line": 0, "character": 0})
        }
        self.assertIn("r20", labels)
        self.assertIn("r0", labels)
        self.assertIn("r15", labels)
        self.assertNotIn("r99", labels)

    def test_vas_labels_are_case_sensitive(self) -> None:
        source = "Loop:\nloop:\n    JMP Loop\n    HALT\n"
        labels = {
            item["label"]
            for item in completion_items(source, VAS_PATH, {"line": 0, "character": 0})
        }
        self.assertIn("Loop", labels)
        self.assertIn("loop", labels)

    def test_larkin_completion_is_unchanged(self) -> None:
        lk_path = Path("/tmp/larkin-lsp-test/main.lk")
        labels = {
            item["label"]
            for item in completion_items(SIMPLE, lk_path, {"line": 6, "character": 8})
        }
        self.assertIn("fn", labels)
        self.assertIn("helper", labels)
        self.assertNotIn("MOVI", labels)
        self.assertNotIn("HALT", labels)

    def test_vas_hover_instruction_register_and_label(self) -> None:
        instruction = hover_at(VAS_VALID, VAS_PATH, {"line": 1, "character": 5})
        self.assertIsNotNone(instruction)
        self.assertIn("instruction", instruction["contents"]["value"])
        self.assertIn("MOVI rD, imm", instruction["contents"]["value"])
        register = hover_at(VAS_VALID, VAS_PATH, {"line": 1, "character": 10})
        self.assertIsNotNone(register)
        self.assertIn("register", register["contents"]["value"])
        self.assertIn("r0", register["contents"]["value"])
        label = hover_at(VAS_VALID, VAS_PATH, {"line": 4, "character": 11})
        self.assertIsNotNone(label)
        self.assertIn("label", label["contents"]["value"])
        self.assertIn("loop", label["contents"]["value"])

    def test_vas_definition_jumps_to_label(self) -> None:
        source = "start:\n    JMP target\ntarget:\n    HALT\n"
        result = definition_at(source, VAS_PATH, {"line": 1, "character": 9})
        self.assertIsNotNone(result)
        self.assertEqual(result["uri"], VAS_PATH.resolve().as_uri())
        self.assertEqual(result["range"]["start"]["line"], 2)
        self.assertEqual(result["range"]["start"]["character"], 0)
        self.assertEqual(result["range"]["end"]["character"], 6)
        # Non-label words have no definition.
        self.assertIsNone(definition_at(source, VAS_PATH, {"line": 3, "character": 6}))

    def test_vas_document_symbols_are_labels(self) -> None:
        symbols = document_symbols(VAS_VALID, VAS_PATH)
        self.assertEqual([symbol["name"] for symbol in symbols], ["start", "loop"])
        for symbol in symbols:
            self.assertIn("range", symbol)
            self.assertIn("selectionRange", symbol)
            self.assertEqual(symbol["detail"], "label")

    def test_vas_folding_and_signature_help_are_empty(self) -> None:
        self.assertEqual(folding_ranges(VAS_VALID, VAS_PATH), [])
        self.assertIsNone(
            signature_help(VAS_VALID, VAS_PATH, {"line": 3, "character": 8})
        )


class VasDiagnosticsTests(unittest.TestCase):
    @requires_vas
    def test_valid_vas_has_no_diagnostics(self) -> None:
        self.assertEqual(
            analyze_document(VAS_VALID, VAS_PATH, project_analysis=False), []
        )

    @requires_vas
    def test_invalid_vas_reports_vasm102_on_error_line(self) -> None:
        diagnostics = analyze_document(VAS_INVALID, VAS_PATH, project_analysis=False)
        self.assertTrue(diagnostics)
        first = diagnostics[0]
        self.assertEqual(first["source"], "larkin-vas")
        self.assertEqual(first["severity"], 1)
        self.assertEqual(first["code"], "VASM102")
        self.assertTrue(first["message"].startswith("line 3: "), first["message"])
        self.assertEqual(first["range"]["start"]["line"], 2)
        self.assertEqual(first["range"]["end"]["line"], 2)
        self.assertEqual(first["range"]["start"]["character"], 0)
        self.assertGreaterEqual(first["range"]["end"]["character"], 4)

    @requires_vas
    def test_undefined_label_reports_vasm104(self) -> None:
        source = "JMP missing\nHALT\n"
        diagnostics = analyze_document(source, VAS_PATH, project_analysis=False)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["code"], "VASM104")
        self.assertTrue(diagnostics[0]["message"].startswith("line 1: "))
        self.assertEqual(diagnostics[0]["range"]["start"]["line"], 0)

    def test_missing_vas_engine_degrades_gracefully(self) -> None:
        # Simulate an installation without the VirtualASM engine: the server
        # must not crash and simply reports no `.vas` diagnostics.
        with patch.object(lsp_project, "_vas_module", return_value=None):
            self.assertEqual(analyze_vas_source("FROB\n"), [])
            self.assertEqual(
                analyze_document("FROB\n", VAS_PATH, project_analysis=False), []
            )


class VasServerTests(unittest.TestCase):
    def _open(self, server: Server, text: str, uri: str = VAS_URI,
              language_id: str | None = "vas", version: int = 1) -> None:
        text_document = {"uri": uri, "version": version, "text": text}
        if language_id is not None:
            text_document["languageId"] = language_id
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": text_document},
        })

    def _change(self, server: Server, text: str, uri: str = VAS_URI,
                version: int = 2) -> None:
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": uri, "version": version},
                "contentChanges": [{"text": text}],
            },
        })

    @staticmethod
    def _latest(sent: list, uri: str) -> list | None:
        matches = [m for m in published(sent) if m["params"]["uri"] == uri]
        return matches[-1]["params"]["diagnostics"] if matches else None

    @requires_vas
    def test_did_open_invalid_vas_publishes_diagnostics(self) -> None:
        server, sent = make_vas_server()
        self._open(server, VAS_INVALID)
        diagnostics = self._latest(sent, VAS_URI)
        self.assertIsNotNone(diagnostics)
        self.assertTrue(diagnostics)
        first = diagnostics[0]
        self.assertEqual(first["source"], "larkin-vas")
        self.assertEqual(first["severity"], 1)
        self.assertEqual(first["code"], "VASM102")
        self.assertTrue(first["message"].startswith("line 3: "))
        self.assertEqual(first["range"]["start"]["line"], 2)

    @requires_vas
    def test_did_open_valid_vas_publishes_empty_diagnostics(self) -> None:
        server, sent = make_vas_server()
        self._open(server, VAS_VALID)
        self.assertEqual(self._latest(sent, VAS_URI), [])

    @requires_vas
    def test_fixing_vas_clears_stale_diagnostics(self) -> None:
        server, sent = make_vas_server()
        self._open(server, VAS_INVALID)
        self.assertTrue(self._latest(sent, VAS_URI))
        self._change(server, VAS_VALID)
        latest = [m for m in published(sent) if m["params"]["uri"] == VAS_URI][-1]
        self.assertEqual(latest["params"]["diagnostics"], [])
        self.assertEqual(latest["params"]["version"], 2)

    @requires_vas
    def test_incremental_change_reassembles_vas(self) -> None:
        server, sent = make_vas_server()
        self._open(server, "SET_SP 65536\nHALT\n")
        self.assertEqual(self._latest(sent, VAS_URI), [])
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didChange",
            "params": {
                "textDocument": {"uri": VAS_URI, "version": 2},
                "contentChanges": [{
                    "range": {
                        "start": {"line": 1, "character": 0},
                        "end": {"line": 1, "character": 4},
                    },
                    "text": "FROB",
                }],
            },
        })
        diagnostics = self._latest(sent, VAS_URI)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["code"], "VASM102")
        self.assertEqual(diagnostics[0]["range"]["start"]["line"], 1)

    def test_vas_uri_publishes_notification_without_language_id(self) -> None:
        server, sent = make_vas_server()
        self._open(server, VAS_INVALID, language_id=None)
        diagnostics = self._latest(sent, VAS_URI)
        self.assertIsNotNone(diagnostics)
        for item in diagnostics:
            self.assertEqual(item["source"], "larkin-vas")

    @requires_vas
    def test_language_id_vas_on_untitled_document(self) -> None:
        server, sent = make_vas_server()
        uri = "untitled:Untitled-1"
        self._open(server, VAS_INVALID, uri=uri, language_id="vas")
        diagnostics = self._latest(sent, uri)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["source"], "larkin-vas")
        self.assertEqual(diagnostics[0]["code"], "VASM102")
        self.assertEqual(diagnostics[0]["range"]["start"]["line"], 2)
        # Fixing the untitled buffer clears the stale diagnostics.
        self._change(server, VAS_VALID, uri=uri)
        self.assertEqual(self._latest(sent, uri), [])

    @requires_vas
    def test_language_id_variants_are_recognized(self) -> None:
        for language_id in ("vasm", "virtualasm"):
            with self.subTest(language_id=language_id):
                server, sent = make_vas_server()
                uri = f"untitled:{language_id}"
                self._open(server, VAS_INVALID, uri=uri, language_id=language_id)
                diagnostics = self._latest(sent, uri)
                self.assertTrue(diagnostics)
                self.assertEqual(diagnostics[0]["source"], "larkin-vas")
                self.assertEqual(diagnostics[0]["code"], "VASM102")

    @requires_vas
    def test_vas_path_wins_over_other_language_id(self) -> None:
        # A `.vas` URI is VirtualASM even if the editor sent another languageId
        # (e.g. `plaintext` or `larkin`) for it.
        server, sent = make_vas_server()
        self._open(server, VAS_INVALID, language_id="plaintext")
        diagnostics = self._latest(sent, VAS_URI)
        self.assertTrue(diagnostics)
        self.assertEqual(diagnostics[0]["code"], "VASM102")
        self.assertEqual(diagnostics[0]["range"]["start"]["line"], 2)

    def test_vas_completion_via_dispatch(self) -> None:
        server, _sent = make_vas_server()
        source = "fresh:\n    MOVI r0, 1\n    JMP fresh\n    HALT\n"
        self._open(server, source)
        response = server.handle({
            "jsonrpc": "2.0", "id": 3, "method": "textDocument/completion",
            "params": {
                "textDocument": {"uri": VAS_URI},
                "position": {"line": 2, "character": 8},
            },
        })
        labels = {item["label"] for item in response["result"]}
        self.assertIn("MOVI", labels)
        self.assertIn("HALT", labels)
        self.assertIn("r0", labels)
        self.assertIn("fresh", labels)
        self.assertNotIn("fn", labels)

    def test_vas_completion_for_untitled_language_id_document(self) -> None:
        server, _sent = make_vas_server()
        uri = "untitled:asm.vas"
        self._open(server, "loop:\n    HALT\n", uri=uri, language_id="vas")
        response = server.handle({
            "jsonrpc": "2.0", "id": 4, "method": "textDocument/completion",
            "params": {
                "textDocument": {"uri": uri},
                "position": {"line": 0, "character": 5},
            },
        })
        labels = {item["label"] for item in response["result"]}
        self.assertIn("MOVI", labels)
        self.assertIn("r0", labels)
        self.assertIn("loop", labels)

    def test_larkin_completion_via_dispatch_unchanged(self) -> None:
        server, _sent = make_vas_server()
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didOpen",
            "params": {"textDocument": {
                "uri": URI, "languageId": "larkin", "version": 1, "text": SIMPLE,
            }},
        })
        response = server.handle({
            "jsonrpc": "2.0", "id": 5, "method": "textDocument/completion",
            "params": {
                "textDocument": {"uri": URI},
                "position": {"line": 6, "character": 8},
            },
        })
        labels = {item["label"] for item in response["result"]}
        self.assertIn("helper", labels)
        self.assertIn("fn", labels)
        self.assertNotIn("MOVI", labels)

    def test_vas_hover_definition_symbols_via_dispatch(self) -> None:
        server, _sent = make_vas_server()
        source = "start:\n    JMP target\ntarget:\n    MOVI r0, 1\n    HALT\n"
        self._open(server, source)
        hover = server.handle({
            "jsonrpc": "2.0", "id": 6, "method": "textDocument/hover",
            "params": {
                "textDocument": {"uri": VAS_URI},
                "position": {"line": 1, "character": 5},
            },
        })
        self.assertIn("JMP label", hover["result"]["contents"]["value"])
        definition = server.handle({
            "jsonrpc": "2.0", "id": 7, "method": "textDocument/definition",
            "params": {
                "textDocument": {"uri": VAS_URI},
                "position": {"line": 1, "character": 9},
            },
        })
        self.assertEqual(definition["result"]["uri"], VAS_URI)
        self.assertEqual(definition["result"]["range"]["start"]["line"], 2)
        symbols = server.handle({
            "jsonrpc": "2.0", "id": 8, "method": "textDocument/documentSymbol",
            "params": {"textDocument": {"uri": VAS_URI}},
        })
        self.assertEqual(
            [symbol["name"] for symbol in symbols["result"]],
            ["start", "target"],
        )
        folding = server.handle({
            "jsonrpc": "2.0", "id": 9, "method": "textDocument/foldingRange",
            "params": {"textDocument": {"uri": VAS_URI}},
        })
        self.assertEqual(folding["result"], [])

    def test_did_close_clears_vas_diagnostics(self) -> None:
        server, sent = make_vas_server()
        self._open(server, VAS_INVALID)
        server.handle({
            "jsonrpc": "2.0", "method": "textDocument/didClose",
            "params": {"textDocument": {"uri": VAS_URI}},
        })
        self.assertNotIn(VAS_URI, server.documents)
        self.assertEqual(self._latest(sent, VAS_URI), [])


if __name__ == "__main__":  # pragma: no cover
    unittest.main()

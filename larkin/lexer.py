"""The Larkin lexer (sections 3.1 – 3.8 of the specification).

Design notes
------------
* The lexer is a single pass over Unicode code points.  Every token carries a
  precise :class:`~larkin.span.Span`; lines and columns are 1-based.
* ``NEWLINE`` tokens are emitted for the parser's optional-semicolon rule, but
  are suppressed inside ``(`` and ``[`` so call arguments / array literals can
  span lines.  Newlines inside ``{`` are significant.
* Comments are skipped, except ``///`` documentation comments which are
  emitted as ``DOC_COMMENT`` tokens and attached to the next declaration.
* Lexical errors do not abort: the lexer reports them and keeps scanning so a
  single run can reveal several mistakes at once.
"""

from __future__ import annotations

import re
from typing import Any

from .diag import DiagnosticBag
from .span import Span
from .tokens import KEYWORDS, PUNCTUATION, TYPE_KEYWORDS, Token

__all__ = ["Lexer", "tokenize", "decode_escape"]

_MAX_INT = 2**63 - 1
_HEX_DIGITS = set("0123456789abcdefABCDEF")
_BIN_DIGITS = set("01")
_SIMPLE_ESCAPES = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "0": "\0",
    "\\": "\\",
    "'": "'",
    '"': '"',
}


class _Src:
    """Cursor over the source with line/column bookkeeping."""

    __slots__ = ("text", "file", "i", "line", "col")

    def __init__(self, text: str, file: str) -> None:
        self.text = text
        self.file = file
        self.i = 0
        self.line = 1
        self.col = 1

    def peek(self, ahead: int = 0) -> str:
        index = self.i + ahead
        return self.text[index] if 0 <= index < len(self.text) else ""

    def at_end(self) -> bool:
        return self.i >= len(self.text)

    def advance(self) -> str:
        ch = self.text[self.i]
        self.i += 1
        if ch == "\n":
            self.line += 1
            self.col = 1
        else:
            self.col += 1
        return ch

    def make_span(
        self,
        start_line: int,
        start_col: int,
        start_offset: int,
        end_line: int | None = None,
        end_col: int | None = None,
        end_offset: int | None = None,
    ) -> Span:
        return Span(
            self.file,
            start_line,
            start_col,
            end_line if end_line is not None else self.line,
            end_col if end_col is not None else self.col,
            start_offset,
            end_offset if end_offset is not None else self.i,
        )


def decode_escape(
    src: _Src, bag: DiagnosticBag, escape_span_start: tuple[int, int, int]
) -> str:
    """Decode one escape sequence after the backslash has been consumed."""
    line, col, offset = escape_span_start
    if src.at_end():
        bag.add("E0003", src.make_span(line, col, offset), escape="\\")
        return ""
    ch = src.advance()
    if ch in _SIMPLE_ESCAPES:
        return _SIMPLE_ESCAPES[ch]
    if ch == "u":
        if src.peek() != "{":
            bag.add("E0008", src.make_span(line, col, offset), escape="\\u")
            return ""
        src.advance()  # {
        digits: list[str] = []
        while not src.at_end() and src.peek() != "}":
            digits.append(src.advance())
        if src.at_end():
            bag.add("E0008", src.make_span(line, col, offset), escape="\\u{...}")
            return ""
        src.advance()  # }
        text = "".join(digits)
        if not text or len(text) > 6 or not re.fullmatch(r"[0-9a-fA-F]+", text):
            bag.add("E0008", src.make_span(line, col, offset), escape="\\u{" + text + "}")
            return ""
        codepoint = int(text, 16)
        if codepoint > 0x10FFFF or 0xD800 <= codepoint <= 0xDFFF:
            bag.add("E0008", src.make_span(line, col, offset), escape="\\u{" + text + "}")
            return "\uFFFD"
        return chr(codepoint)
    bag.add("E0003", src.make_span(line, col, offset), escape="\\" + ch)
    return ch


class Lexer:
    """Turn Larkin source text into a token list.

    Args:
        source: UTF-8 decoded source text.
        file: File name used in spans (displayed verbatim).
        bag: Destination for lexical diagnostics.
    """

    def __init__(self, source: str, file: str, bag: DiagnosticBag) -> None:
        # A shebang line is not part of the language; blank it out but keep
        # line/column offsets stable by replacing characters with spaces.
        if source.startswith("#!") and not source.startswith("#!["):
            end = source.find("\n")
            if end < 0:
                end = len(source)
            source = " " * end + source[end:]
        self.src = _Src(source, file)
        self.bag = bag
        self.tokens: list[Token] = []
        self._paren_depth = 0
        self._newlines_since_token = 0

    # -- helpers -------------------------------------------------------
    def _emit(
        self,
        kind: str,
        text: str,
        value: Any,
        start_line: int,
        start_col: int,
        start_offset: int,
    ) -> Token:
        token = Token(
            kind=kind,
            text=text,
            value=value,
            span=self.src.make_span(start_line, start_col, start_offset),
            leading_newlines=self._newlines_since_token,
        )
        self.tokens.append(token)
        self._newlines_since_token = 0
        return token

    def _emit_newline(self) -> None:
        src = self.src
        line, col, offset = src.line, src.col, src.i
        src.advance()
        if self._paren_depth > 0:
            self._newlines_since_token += 1
            return
        if self.tokens and self.tokens[-1].kind == "NEWLINE":
            # Collapse consecutive blank lines into one NEWLINE token.
            self._newlines_since_token += 1
            previous = self.tokens[-1]
            previous.span = src.make_span(
                previous.span.start_line,
                previous.span.start_col,
                previous.span.start_offset,
            )
            return
        token = Token(
            kind="NEWLINE",
            text="\n",
            value=None,
            span=src.make_span(line, col, offset),
            leading_newlines=self._newlines_since_token,
        )
        self.tokens.append(token)
        self._newlines_since_token = 0

    def _error(self, code: str, line: int, col: int, offset: int, **args: Any) -> None:
        self.bag.add(code, self.src.make_span(line, col, offset), **args)

    # -- main loop -----------------------------------------------------
    def tokenize(self) -> list[Token]:
        src = self.src
        while not src.at_end():
            ch = src.peek()
            line, col, offset = src.line, src.col, src.i

            if ch in " \t\f\v":
                src.advance()
                continue
            if ch == "\r":
                if src.peek(1) == "\n":
                    src.advance()
                    self._emit_newline()
                else:
                    src.advance()
                    self._newline_from_cr(line, col, offset)
                continue
            if ch == "\n":
                self._emit_newline()
                continue

            # Comments -------------------------------------------------
            if ch == "/" and src.peek(1) == "/":
                if src.peek(2) == "/":
                    self._doc_comment()
                else:
                    while not src.at_end() and src.peek() not in "\r\n":
                        src.advance()
                continue
            if ch == "/" and src.peek(1) == "*":
                self._block_comment()
                continue

            # Raw / normal strings ------------------------------------
            if ch == "r" and src.peek(1) == '"':
                src.advance()  # r
                self._string(start_line=line, start_col=col, start_offset=offset,
                             raw=True)
                continue
            if ch == '"':
                if src.peek(1) == '"' and src.peek(2) == '"':
                    self._multiline_string(line, col, offset)
                else:
                    self._string(start_line=line, start_col=col, start_offset=offset,
                                 raw=False)
                continue
            if ch == "'":
                self._char_literal(line, col, offset)
                continue

            # Numbers --------------------------------------------------
            if ch.isdigit():
                self._number(line, col, offset)
                continue

            # Identifiers / keywords ----------------------------------
            if ch == "_" or ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
                self._identifier(line, col, offset)
                continue
            if ch != "_" and not ch.isascii() and (ch.isalpha() or ch == "_"):
                self._unicode_identifier(line, col, offset)
                continue

            # Punctuation ---------------------------------------------
            matched = None
            for punct in PUNCTUATION:
                if src.text.startswith(punct, src.i):
                    matched = punct
                    break
            if matched is not None:
                for _ in matched:
                    src.advance()
                if matched in ("(", "["):
                    self._paren_depth += 1
                elif matched in (")", "]") and self._paren_depth > 0:
                    self._paren_depth -= 1
                self._emit(matched, matched, None, line, col, offset)
                continue

            # Unknown character ---------------------------------------
            src.advance()
            self._error("E0001", line, col, offset, ch=ch)

        eof_span = self.src.make_span(
            self.src.line, self.src.col, self.src.i
        )
        self.tokens.append(Token("EOF", "", None, eof_span,
                                 self._newlines_since_token))
        return self.tokens

    def _newline_from_cr(self, line: int, col: int, offset: int) -> None:
        # A lone carriage return acts as a line break.
        if self._paren_depth > 0:
            self._newlines_since_token += 1
            return
        self.tokens.append(
            Token("NEWLINE", "\r", None,
                  self.src.make_span(line, col, offset), self._newlines_since_token)
        )
        self._newlines_since_token = 0

    # -- comments ------------------------------------------------------
    def _doc_comment(self) -> None:
        src = self.src
        line, col, offset = src.line, src.col, src.i
        src.advance(); src.advance(); src.advance()  # ///
        content: list[str] = []
        while not src.at_end() and src.peek() not in "\r\n":
            content.append(src.advance())
        text = "".join(content)
        if text.startswith(" "):
            text = text[1:]
        self._emit("DOC_COMMENT", text, text, line, col, offset)

    def _block_comment(self) -> None:
        src = self.src
        start_line, start_col, start_offset = src.line, src.col, src.i
        src.advance(); src.advance()  # /*
        depth = 1
        while not src.at_end():
            if src.peek() == "/" and src.peek(1) == "*":
                src.advance(); src.advance()
                depth += 1
                continue
            if src.peek() == "*" and src.peek(1) == "/":
                src.advance(); src.advance()
                depth -= 1
                if depth == 0:
                    return
                continue
            src.advance()
        self._error("E0006", start_line, start_col, start_offset)

    # -- identifiers ---------------------------------------------------
    def _identifier(self, line: int, col: int, offset: int) -> None:
        src = self.src
        chars: list[str] = []
        while not src.at_end():
            ch = src.peek()
            if ch == "_" or ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ch.isdigit():
                chars.append(src.advance())
            else:
                break
        text = "".join(chars)
        if text in KEYWORDS or text in TYPE_KEYWORDS:
            self._emit(text, text, None, line, col, offset)
        else:
            self._emit("IDENT", text, text, line, col, offset)

    def _unicode_identifier(self, line: int, col: int, offset: int) -> None:
        src = self.src
        chars: list[str] = []
        while not src.at_end():
            ch = src.peek()
            if ch.isalnum() or ch == "_":
                chars.append(src.advance())
            else:
                break
        text = "".join(chars)
        self._error("E0009", line, col, offset, name=text)
        self._emit("IDENT", text, None, line, col, offset)

    # -- numbers -------------------------------------------------------
    def _number(self, line: int, col: int, offset: int) -> None:
        src = self.src
        start_i = src.i
        if src.peek() == "0" and src.peek(1) in ("x", "X"):
            src.advance(); src.advance()
            digits: list[str] = []
            while not src.at_end() and (src.peek() in _HEX_DIGITS or src.peek() == "_"):
                digits.append(src.advance())
            raw = "".join(digits)
            self._validate_digit_separators(raw, line, col, offset, "hexadecimal")
            clean = raw.replace("_", "")
            if not clean:
                self._error("E0005", line, col, offset, literal="0x" + raw)
                value: int | None = 0
            else:
                value = int(clean, 16)
                self._check_int_range(value, line, col, offset)
            self._emit_number("INT", start_i, value, line, col, offset)
            return
        if src.peek() == "0" and src.peek(1) in ("b", "B"):
            src.advance(); src.advance()
            digits = []
            while not src.at_end() and (src.peek() in _BIN_DIGITS or src.peek() == "_"):
                digits.append(src.advance())
            raw = "".join(digits)
            self._validate_digit_separators(raw, line, col, offset, "binary")
            clean = raw.replace("_", "")
            if not clean:
                self._error("E0005", line, col, offset, literal="0b" + raw)
                value = 0
            else:
                value = int(clean, 2)
                self._check_int_range(value, line, col, offset)
            self._emit_number("INT", start_i, value, line, col, offset)
            return

        digits = []
        while not src.at_end() and (src.peek().isdigit() or src.peek() == "_"):
            digits.append(src.advance())
        raw = "".join(digits)
        self._validate_digit_separators(raw, line, col, offset, "decimal")
        is_float = False
        # `pair.0.1` is two tuple-index accesses, not the float literal `0.1`
        # after the first dot.  A decimal point directly after a member-access
        # dot therefore starts the next tuple index rather than a fraction.
        after_member_dot = start_i > 0 and src.text[start_i - 1] == "."
        if (
            src.peek() == "."
            and src.peek(1).isdigit()
            and not after_member_dot
        ):
            is_float = True
            digits.append(src.advance())  # .
            frac: list[str] = []
            while not src.at_end() and (src.peek().isdigit() or src.peek() == "_"):
                frac.append(src.advance())
            self._validate_digit_separators("".join(frac), line, col, offset, "float")
            digits.extend(frac)
        if src.peek() in "eE":
            # Only a float when followed by digits or a signed digit run.
            ahead = 1
            if src.peek(ahead) in "+-":
                ahead += 1
            if src.peek(ahead).isdigit():
                is_float = True
                digits.append(src.advance())  # e
                if src.peek() in "+-":
                    digits.append(src.advance())
                exp = []
                while not src.at_end() and (src.peek().isdigit() or src.peek() == "_"):
                    exp.append(src.advance())
                self._validate_digit_separators("".join(exp), line, col, offset,
                                                "exponent")
                digits.extend(exp)
        text = src.text[start_i:src.i]
        clean = "".join(digits).replace("_", "")
        if is_float:
            try:
                value: Any = float(clean)
            except ValueError:  # pragma: no cover - defensive
                self._error("E0005", line, col, offset, literal=text)
                value = 0.0
            self._emit("FLOAT", text, value, line, col, offset)
        else:
            value = int(clean)
            if self._long_suffix_ahead():
                self._emit_number("LONG", start_i, value, line, col, offset)
            else:
                self._check_int_range(value, line, col, offset)
                self._emit("INT", text, value, line, col, offset)

    def _long_suffix_ahead(self) -> bool:
        src = self.src
        return src.peek() in ("L", "l") and not (
            src.peek(1).isalnum() or src.peek(1) == "_"
        )

    def _emit_number(
        self,
        kind: str,
        start_i: int,
        value: Any,
        line: int,
        col: int,
        offset: int,
    ) -> None:
        """Emit a numeric token, consuming an optional trailing ``L`` suffix.

        ``kind`` is ``INT``/``LONG``; ``LONG`` carries arbitrary precision and
        is never range-checked.  Hex/binary literals may end in ``L`` too.
        """
        src = self.src
        if self._long_suffix_ahead():
            src.advance()
            kind = "LONG"
        self._emit(kind, src.text[start_i:src.i], value, line, col, offset)

    def _validate_digit_separators(
        self, raw: str, line: int, col: int, offset: int, kind: str
    ) -> None:
        if not raw:
            return
        if raw.startswith("_") or raw.endswith("_") or "__" in raw:
            self._error("E0005", line, col, offset,
                        literal=f"{kind} digits with misplaced `_`")

    def _check_int_range(self, value: int, line: int, col: int, offset: int) -> None:
        if value > _MAX_INT:
            self._error("E0007", line, col, offset, value=value)

    # -- character literal --------------------------------------------
    def _char_literal(self, line: int, col: int, offset: int) -> None:
        src = self.src
        src.advance()  # '
        chars: list[str] = []
        if src.at_end() or src.peek() in "\r\n":
            self._error("E0004", line, col, offset, reason="unterminated")
            self._emit("CHAR", "", None, line, col, offset)
            return
        while not src.at_end() and src.peek() != "'":
            if src.peek() in "\r\n":
                self._error("E0004", line, col, offset, reason="unterminated")
                break
            if src.peek() == "\\":
                esc_line, esc_col, esc_offset = src.line, src.col, src.i
                src.advance()
                chars.append(decode_escape(src, self.bag, (esc_line, esc_col, esc_offset)))
                continue
            chars.append(src.advance())
        if src.peek() == "'":
            src.advance()
        value_text = "".join(chars)
        if len(value_text) != 1:
            self._error(
                "E0004", line, col, offset,
                reason="empty" if not value_text else "multiple_characters",
            )
        value = ord(value_text[0]) if len(value_text) >= 1 else None
        self._emit("CHAR", src.text[offset:src.i], value, line, col, offset)

    # -- strings -------------------------------------------------------
    def _string(self, start_line: int, start_col: int, start_offset: int, raw: bool) -> None:
        src = self.src
        if raw:
            self._raw_string(start_line, start_col, start_offset)
            return
        src.advance()  # opening quote
        chars: list[str] = []
        terminated = False
        while not src.at_end():
            ch = src.peek()
            if ch == '"':
                src.advance()
                terminated = True
                break
            if ch in "\r\n":
                break
            if ch == "\\":
                esc_line, esc_col, esc_offset = src.line, src.col, src.i
                src.advance()
                chars.append(decode_escape(src, self.bag, (esc_line, esc_col, esc_offset)))
                continue
            chars.append(src.advance())
        if not terminated:
            self._error("E0002", start_line, start_col, start_offset)
        self._emit("STR", src.text[start_offset:src.i], "".join(chars),
                   start_line, start_col, start_offset)

    def _raw_string(self, start_line: int, start_col: int, start_offset: int) -> None:
        src = self.src
        src.advance()  # opening quote
        if src.peek() == '"' and src.peek(1) == '"':
            # Raw multiline string: r"""..."""
            src.advance(); src.advance()
            chars: list[str] = []
            while not src.at_end():
                if src.peek() == '"' and src.peek(1) == '"' and src.peek(2) == '"':
                    src.advance(); src.advance(); src.advance()
                    self._emit("STR", src.text[start_offset:src.i], "".join(chars),
                               start_line, start_col, start_offset)
                    return
                chars.append(src.advance())
            self._error("E0002", start_line, start_col, start_offset)
            self._emit("STR", src.text[start_offset:src.i], "".join(chars),
                       start_line, start_col, start_offset)
            return
        chars = []
        terminated = False
        while not src.at_end():
            if src.peek() in "\r\n":
                break
            if src.peek() == '"':
                src.advance()
                terminated = True
                break
            chars.append(src.advance())
        if not terminated:
            self._error("E0002", start_line, start_col, start_offset)
        self._emit("STR", src.text[start_offset:src.i], "".join(chars),
                   start_line, start_col, start_offset)

    def _multiline_string(self, line: int, col: int, offset: int) -> None:
        src = self.src
        src.advance(); src.advance(); src.advance()  # """
        chars: list[str] = []
        while not src.at_end():
            if src.peek() == '"' and src.peek(1) == '"' and src.peek(2) == '"':
                src.advance(); src.advance(); src.advance()
                self._emit("STR", src.text[offset:src.i], "".join(chars),
                           line, col, offset)
                return
            if src.peek() == "\\":
                esc_line, esc_col, esc_offset = src.line, src.col, src.i
                src.advance()
                chars.append(decode_escape(src, self.bag, (esc_line, esc_col, esc_offset)))
                continue
            chars.append(src.advance())
        self._error("E0002", line, col, offset)
        self._emit("STR", src.text[offset:src.i], "".join(chars), line, col, offset)


def tokenize(source: str, file: str = "<source>", bag: DiagnosticBag | None = None) -> list[Token]:
    """Tokenize ``source``; lexical errors are appended to ``bag``."""
    bag = bag if bag is not None else DiagnosticBag()
    return Lexer(source, file, bag).tokenize()

"""Source locations shared by every stage of the Larkin compiler.

A :class:`Span` is a half-open range of Unicode code points in one source file.
Lines and columns are 1-based; ``end_col`` is exclusive (the column *after* the
last character of the range), which makes empty spans (``start == end``)
representable and lets the renderer underline ``[start_col, end_col)``.

Tabs are counted as a single code point here.  The diagnostic renderer expands
tabs to four spaces and adjusts the caret position accordingly, so columns in
messages and underlines always agree.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["Span", "merge_spans", "synthetic_span"]


@dataclass(frozen=True, slots=True)
class Span:
    """A half-open source range ``[start_offset, end_offset)`` in ``file``."""

    file: str
    start_line: int
    start_col: int
    end_line: int
    end_col: int
    start_offset: int
    end_offset: int

    def __str__(self) -> str:  # pragma: no cover - convenience only
        return f"{self.file}:{self.start_line}:{self.start_col}"

    @property
    def is_empty(self) -> bool:
        return self.start_offset == self.end_offset

    def slice_text(self, source: str) -> str:
        """Return the source text covered by this span."""
        return source[self.start_offset:self.end_offset]

    def with_file(self, file: str) -> "Span":
        return Span(
            file,
            self.start_line,
            self.start_col,
            self.end_line,
            self.end_col,
            self.start_offset,
            self.end_offset,
        )


def merge_spans(a: Span | None, b: Span | None) -> Span | None:
    """Smallest span covering both ``a`` and ``b`` (``None`` is identity)."""
    if a is None:
        return b
    if b is None:
        return a
    start = a if a.start_offset <= b.start_offset else b
    end = a if a.end_offset >= b.end_offset else b
    return Span(
        start.file,
        start.start_line,
        start.start_col,
        end.end_line,
        end.end_col,
        start.start_offset,
        end.end_offset,
    )


def synthetic_span(file: str = "<generated>") -> Span:
    """A zero-width span used for compiler-synthesised nodes."""
    return Span(file, 1, 1, 1, 1, 0, 0)

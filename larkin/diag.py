"""Colourful, source-annotated diagnostics for Larkin.

The renderer implements section 6 of the language specification:

* ``file:line:column`` header for every diagnostic
* error code (``E0142`` style)
* one-line summary, localised
* source excerpt with line numbers and a coloured caret range
* detailed explanation paragraph
* concrete fix suggestion
* jump hints to related locations ("defined here")
* 256/16-colour ANSI output with graceful downgrade (``NO_COLOR``, non-TTY)
* runtime errors with a full call stack
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from .i18n import I18n
from .span import Span

__all__ = [
    "Severity",
    "Label",
    "Note",
    "Diagnostic",
    "DiagnosticBag",
    "ColorMode",
    "Renderer",
    "severity_for",
    "RuntimeTraceFrame",
]

ERROR = "error"
WARNING = "warning"
NOTE = "note"


def severity_for(code: str) -> str:
    """Derive the severity from a diagnostic code prefix."""
    if code.startswith("W"):
        return WARNING
    return ERROR


@dataclass(slots=True)
class Label:
    """A secondary source annotation (e.g. "variable defined here")."""

    span: Span
    key: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Note:
    """A free-standing note or help line attached to a diagnostic."""

    key: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Diagnostic:
    """One compiler or runtime diagnostic."""

    code: str
    span: Span
    args: dict[str, Any] = field(default_factory=dict)
    labels: list[Label] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)
    severity: str | None = None
    help_override: str | None = None
    explain_override: str | None = None

    @property
    def effective_severity(self) -> str:
        return self.severity or severity_for(self.code)


class DiagnosticBag:
    """Accumulates diagnostics during a compiler phase."""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def add(
        self,
        code: str,
        span: Span,
        *,
        labels: Iterable[Label] | None = None,
        notes: Iterable[Note] | None = None,
        severity: str | None = None,
        **args: Any,
    ) -> Diagnostic:
        diag = Diagnostic(
            code=code,
            span=span,
            args=dict(args),
            labels=list(labels or []),
            notes=list(notes or []),
            severity=severity,
        )
        self.diagnostics.append(diag)
        return diag

    def extend(self, other: "DiagnosticBag") -> None:
        self.diagnostics.extend(other.diagnostics)

    def __len__(self) -> int:
        return len(self.diagnostics)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.effective_severity == ERROR]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.effective_severity == WARNING]

    @property
    def has_errors(self) -> bool:
        return any(d.effective_severity == ERROR for d in self.diagnostics)

    def sorted(self) -> list[Diagnostic]:
        """Diagnostics ordered by file, line, column for stable output."""
        return sorted(
            self.diagnostics,
            key=lambda d: (
                d.span.file,
                d.span.start_line,
                d.span.start_col,
                d.code,
            ),
        )


@dataclass(slots=True)
class RuntimeTraceFrame:
    """One frame of a runtime call stack."""

    function: str
    span: Span


class ColorMode:
    AUTO = "auto"
    ALWAYS = "always"
    NEVER = "never"
    CHOICES = (AUTO, ALWAYS, NEVER)


class _Palette:
    RESET = "\x1b[0m"
    ERROR = "\x1b[1;31m"
    WARNING = "\x1b[1;33m"
    NOTE = "\x1b[1;36m"
    LOCATION = "\x1b[1;34m"
    LINE_NO = "\x1b[90m"
    DIM = "\x1b[2m"
    BOLD = "\x1b[1m"
    ERROR_MARK_BG = "\x1b[1;97;41m"
    WARNING_MARK_BG = "\x1b[1;30;43m"
    NOTE_MARK_BG = "\x1b[1;30;46m"


def _color_enabled(mode: str, stream: Any) -> bool:
    if mode == ColorMode.ALWAYS:
        return True
    if mode == ColorMode.NEVER:
        return False
    if os.environ.get("NO_COLOR") is not None:
        return False
    if os.environ.get("TERM", "") == "dumb":
        return False
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


class Renderer:
    """Renders :class:`Diagnostic` objects to coloured, multi-line text.

    Args:
        i18n: Message tables for the selected language.
        color: ``auto`` (default), ``always`` or ``never``.
        stream: Stream used to decide whether colour is available.
        source_loader: Optional callable ``file -> source``.  Defaults to
            reading files from disk and caching the result.
    """

    def __init__(
        self,
        i18n: I18n,
        color: str = ColorMode.AUTO,
        stream: Any = None,
        source_loader: Callable[[str], str | None] | None = None,
    ) -> None:
        self.i18n = i18n
        self.color_mode = color
        self._stream = stream if stream is not None else sys.stdout
        self._color = _color_enabled(color, self._stream)
        self._source_loader = source_loader
        self._source_cache: dict[str, list[str] | None] = {}

    # -- colour helpers ------------------------------------------------
    def _p(self, text: str, *styles: str) -> str:
        if not self._color or not styles:
            return text
        return "".join(styles) + text + _Palette.RESET

    def _severity_color(self, severity: str) -> str:
        if severity == ERROR:
            return _Palette.ERROR
        if severity == WARNING:
            return _Palette.WARNING
        return _Palette.NOTE

    # -- source handling -----------------------------------------------
    def _lines(self, file: str) -> list[str] | None:
        if file in self._source_cache:
            return self._source_cache[file]
        source: str | None
        if self._source_loader is not None:
            try:
                source = self._source_loader(file)
            except (OSError, UnicodeError):
                source = None
        else:
            try:
                if file.startswith("<") and file.endswith(">"):
                    source = None
                else:
                    with open(file, "r", encoding="utf-8", errors="replace") as handle:
                        source = handle.read()
            except OSError:
                source = None
        lines = source.splitlines() if source is not None else None
        self._source_cache[file] = lines
        return lines

    @staticmethod
    def _expand_tab(line: str) -> str:
        return line.expandtabs(4)

    @staticmethod
    def _visual_col(line: str, col: int) -> int:
        """1-based column → 0-based visual column after tab expansion."""
        prefix = line[: max(0, col - 1)]
        return len(prefix.expandtabs(4))

    # -- public API ----------------------------------------------------
    def render(self, diag: Diagnostic) -> str:
        """Render one diagnostic (without a trailing newline)."""
        info = self.i18n.code_info(diag.code)
        title = info.get("title") or diag.code
        title = self.i18n.get(f"{diag.code}.title", diag.args) or title
        severity = diag.effective_severity
        sev_color = self._severity_color(severity)
        out: list[str] = []
        header = (
            self._p(severity, sev_color, _Palette.BOLD)
            + self._p(f"[{diag.code}]", sev_color)
            + ": "
            + title
        )
        out.append(header)

        primary_snippet = self._render_snippet(diag.span, None, diag, severity)
        if primary_snippet:
            out.extend(primary_snippet)

        # Secondary labels on other lines/files, each with its own excerpt.
        for label in diag.labels:
            if (
                label.span.file == diag.span.file
                and label.span.start_line == diag.span.start_line
            ):
                continue  # already shown inline with the primary excerpt
            text = self.i18n.label(label.key, label.args)
            snippet = self._render_snippet(label.span, text, diag, severity)
            if snippet:
                out.extend(snippet)

        explain = diag.explain_override or self.i18n.get(
            f"{diag.code}.explain", diag.args
        )
        if explain:
            out.append(self._p("  = ", _Palette.NOTE) + self._p("explanation:", _Palette.NOTE))
            for line in explain.rstrip("\n").splitlines():
                out.append("    " + line)
        help_text = diag.help_override or self.i18n.get(
            f"{diag.code}.help", diag.args
        )
        if help_text:
            out.append(self._p("  = ", _Palette.NOTE) + self._p("help:", _Palette.NOTE))
            for line in help_text.rstrip("\n").splitlines():
                out.append("    " + line)

        for note in diag.notes:
            text = self.i18n.label(note.key, note.args)
            out.append(self._p("  = note: ", _Palette.DIM) + text)

        # Jump hints for every secondary label (spec 6.1 item 7).
        for label in diag.labels:
            text = self.i18n.label(label.key, label.args)
            loc = f"{label.span.file}:{label.span.start_line}:{label.span.start_col}"
            out.append(
                self._p("  = note: ", _Palette.DIM)
                + f"{text} {self._p('(' + loc + ')', _Palette.DIM)}"
            )
        return "\n".join(out)

    def render_all(self, diagnostics: Sequence[Diagnostic]) -> str:
        """Render a batch of diagnostics separated by blank lines."""
        return "\n\n".join(self.render(d) for d in diagnostics)

    def render_runtime_error(
        self,
        code: str,
        span: Span | None,
        trace: Sequence[RuntimeTraceFrame],
        **args: Any,
    ) -> str:
        """Render a runtime panic with a full stack trace."""
        diag = Diagnostic(code=code, span=span or span_placeholder(), args=dict(args))
        text = self.render(diag)
        if trace:
            lines = [text, "", self._p("stack trace:", _Palette.BOLD)]
            for index, frame in enumerate(trace):
                location = (
                    f"{frame.span.file}:{frame.span.start_line}:{frame.span.start_col}"
                )
                lines.append(
                    f"  {self._p(str(index), _Palette.LINE_NO)}  "
                    f"{self._p(frame.function, _Palette.NOTE)} at {location}"
                )
            return "\n".join(lines)
        return text

    def footer(self, diagnostics: Sequence[Diagnostic]) -> str:
        """Render the trailing summary line ("aborting due to N errors")."""
        errors = sum(1 for d in diagnostics if d.effective_severity == ERROR)
        warnings = sum(1 for d in diagnostics if d.effective_severity == WARNING)
        parts: list[str] = []
        if errors:
            text = self.i18n.get("footer.errors", {"n": errors}) or (
                f"aborting due to {errors} error" + ("s" if errors != 1 else "")
            )
            self.i18n.get("footer.errors", {"n": errors})
            parts.append(self._p(text, _Palette.ERROR, _Palette.BOLD))
        if warnings:
            text = self.i18n.get("footer.warnings", {"n": warnings}) or (
                f"{warnings} warning" + ("s" if warnings != 1 else "")
            )
            parts.append(self._p(text, _Palette.WARNING))
        return "  ".join(parts)

    # -- snippet rendering ---------------------------------------------
    def _render_snippet(
        self,
        span: Span,
        label_text: str | None,
        diag: Diagnostic,
        severity: str,
    ) -> list[str]:
        lines = self._lines(span.file)
        if lines is None:
            return []
        start = max(1, span.start_line)
        end = max(start, span.end_line)
        end = min(end, len(lines)) if lines else end
        if start > len(lines):
            return []
        gutter = len(str(end))
        sev_color = self._severity_color(severity)
        out: list[str] = []
        out.append(
            "  " + self._p("--> ", _Palette.LOCATION)
            + f"{span.file}:{span.start_line}:{span.start_col}"
        )
        out.append(self._p(" " * (gutter + 1) + "|", _Palette.LINE_NO))
        for line_no in range(start, end + 1):
            source_line = lines[line_no - 1] if line_no - 1 < len(lines) else ""
            shown = self._expand_tab(source_line)
            highlighted = shown
            if line_no == start:
                begin = self._visual_col(source_line, span.start_col)
                if span.end_line == span.start_line:
                    finish = self._visual_col(source_line, span.end_col)
                else:
                    finish = len(shown)
            else:
                begin = 0
                if line_no == end and span.end_line == line_no:
                    finish = self._visual_col(source_line, span.end_col)
                else:
                    finish = len(shown)
            finish = max(finish, begin + 1)
            begin = min(begin, len(shown))
            finish = min(max(finish, begin + 1), max(len(shown), begin + 1))
            mark_bg = self._mark_bg(severity)
            prefix = shown[:begin]
            marked = shown[begin:finish]
            suffix = shown[finish:]
            line_text = (
                prefix
                + (self._p(marked, mark_bg) if marked else "")
                + suffix
            )
            out.append(
                self._p(f"{line_no:>{gutter}} ", _Palette.LINE_NO)
                + self._p("| ", _Palette.LINE_NO)
                + line_text
            )
            caret_pad = " " * (begin)
            width = max(1, finish - begin)
            caret = "^" + "~" * (width - 1)
            caret_line = (
                self._p(" " * (gutter + 1) + "|", _Palette.LINE_NO)
                + " "
                + caret_pad
                + self._p(caret, sev_color, _Palette.BOLD)
            )
            if line_no == start and label_text:
                caret_line += " " + self._p(label_text, sev_color)
            out.append(caret_line)
        out.append(self._p(" " * (gutter + 1) + "|", _Palette.LINE_NO))
        return out

    @staticmethod
    def _mark_bg(severity: str) -> str:
        if severity == ERROR:
            return _Palette.ERROR_MARK_BG
        if severity == WARNING:
            return _Palette.WARNING_MARK_BG
        return _Palette.NOTE_MARK_BG


def span_placeholder() -> Span:
    return Span("<runtime>", 1, 1, 1, 1, 0, 0)

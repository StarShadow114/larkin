"""A gdb-style source debugger for the Larkin bytecode VM.

The debugger stops at the entry point, displays the current source line for
every stop, and supports the gdb workflow: numbered breakpoints (line, file:line
or function), temporary breakpoints, enable/disable/delete, continue, source
level step/next, instruction level stepi/nexti, finish, locals/args/globals/
frame/stack inspection, print, set, list, disassemble and restart with ``run``.

Commands are line-oriented and work over stdin/stdout, so sessions can be
scripted::

    printf 'break 4\\ncontinue\\ninfo locals\\nstep\\nquit\\n' | larkin debug app.lk
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

from . import bytecode
from .diag import ColorMode, _Palette, _color_enabled
from .vm import format_value

__all__ = ["Breakpoint", "Debugger", "DebuggerQuit", "DebuggerRestart"]


class DebuggerQuit(Exception):
    """Raised when the user quits the debugger."""


class DebuggerRestart(Exception):
    """Raised by ``run`` to restart the inferior from the entry point."""


@dataclass
class Breakpoint:
    """One numbered breakpoint, mirroring gdb's breakpoint table."""

    number: int
    kind: str  # "line" or "function"
    file: str = ""
    line: int = 0
    function: str = ""
    enabled: bool = True
    temporary: bool = False
    hits: int = 0

    def describe(self) -> str:
        if self.kind == "function":
            return f"function {self.function}"
        location = f"{self.file}:{self.line}" if self.file else f"line {self.line}"
        return location


class Debugger:
    """Interactive bytecode VM debugger.

    Args:
        bundle: linked program bundle.
        argv: arguments passed to ``main(argv)``.
        stdin/stderr: streams used for commands and the debugger UI.
    """

    def __init__(
        self,
        bundle: dict[str, Any],
        argv: list[str] | None = None,
        *,
        stdin: Any = None,
        stderr: Any = None,
        color: str = ColorMode.AUTO,
    ) -> None:
        self.bundle = bundle
        self.argv = list(argv or [])
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stderr = stderr if stderr is not None else sys.stderr
        self.color_mode = color
        self._color = _color_enabled(color, self.stderr)
        entry = bundle.get("entry", "")
        entry_function = bundle.get("entry_function", "main")
        self.entry_name = f"{entry}::{entry_function}"
        self.breakpoints: list[Breakpoint] = []
        self.next_breakpoint = 1
        self.started = False
        self.mode = "continue"
        self.step_file = ""
        self.step_line = 0
        self.next_depth = 0
        self.next_file = ""
        self.next_line = 0
        self.finish_depth = 0
        self.last_command = ""
        self._source_cache: dict[str, list[str]] = {}
        self._breakpoint_skip: tuple[str, str, int] | None = None

    # -- VM hook -------------------------------------------------------
    def tick(self, vm: Any, call_stack: list[Any], frame: Any, ip: int) -> None:
        if frame.function.name != self.entry_name and not self.started:
            return  # skip module initializer frames
        span = frame.function.span_at(ip)
        file, line = span.file, span.start_line
        if not self.started:
            self.started = True
            self._pause(vm, call_stack, frame, ip, reason="entry")
            return
        if self.mode == "stepi":
            self.mode = "continue"
            self._pause(vm, call_stack, frame, ip, reason="stepi")
            return
        if self.mode == "step":
            if (file, line) != (self.step_file, self.step_line):
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="step")
            return
        if self.mode == "next":
            if len(call_stack) <= self.next_depth and (file, line) != (
                self.next_file,
                self.next_line,
            ):
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="next")
            return
        if self.mode == "nexti":
            if len(call_stack) <= self.next_depth:
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="nexti")
            return
        if self.mode == "finish":
            if len(call_stack) < self.finish_depth:
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="finish")
            return
        if self._breakpoint_skip is not None:
            if (frame.function.name, file, line) == self._breakpoint_skip:
                return
            self._breakpoint_skip = None
        bp = self._matching_breakpoint(frame, ip, file, line)
        if bp is not None:
            bp.hits += 1
            if bp.temporary:
                bp.enabled = False
            self._pause(
                vm, call_stack, frame, ip, reason=f"breakpoint {bp.number}", bp=bp
            )

    def _matching_breakpoint(
        self, frame: Any, ip: int, file: str, line: int
    ) -> Breakpoint | None:
        for bp in self.breakpoints:
            if not bp.enabled:
                continue
            if bp.kind == "function" and ip == 0 and (
                frame.function.name == bp.function
                or frame.function.name.endswith("::" + bp.function)
            ):
                return bp
            if (
                bp.kind == "line"
                and bp.line == line
                and self._file_matches(bp.file, file)
            ):
                return bp
        return None

    @staticmethod
    def _file_matches(breakpoint_file: str, span_file: str) -> bool:
        if not breakpoint_file:
            return True
        if breakpoint_file == span_file:
            return True
        return span_file.endswith("/" + breakpoint_file) or span_file.endswith(
            breakpoint_file
        )

    # -- source display ------------------------------------------------
    def _source_lines(self, file: str) -> list[str]:
        if file in self._source_cache:
            return self._source_cache[file]
        try:
            with open(file, "r", encoding="utf-8") as stream:
                lines = stream.readlines()
        except OSError:
            lines = []
        self._source_cache[file] = lines
        return lines

    def _source_line(self, file: str, line: int) -> str | None:
        lines = self._source_lines(file)
        if not file or line <= 0 or line > len(lines):
            return None
        return lines[line - 1].rstrip("\n")

    def _show_source_line(self, file: str, line: int) -> None:
        text = self._source_line(file, line)
        if text is None:
            self._write(self._style(f"{line:5d}\t[source unavailable: {file}]",
                                   _Palette.DIM))
            return
        self._write(self._style(f"{line:5d}", _Palette.LINE_NO)
                    + "\t" + self._style(text, _Palette.BOLD))

    def _location(self, frame: Any, ip: int) -> tuple[str, int, str]:
        span = frame.function.span_at(ip)
        return span.file, span.start_line, frame.function.name

    def _pause(
        self,
        vm: Any,
        call_stack: list[Any],
        frame: Any,
        ip: int,
        *,
        reason: str,
        bp: Breakpoint | None = None,
    ) -> None:
        file, line, function = self._location(frame, ip)
        if reason.startswith("breakpoint") and bp is not None:
            header = f"Breakpoint {bp.number}, {function} ({file}:{line})"
            self._breakpoint_skip = (function, file, line)
            head_style = (_Palette.ERROR, _Palette.BOLD)
        else:
            header = f"{function} ({file}:{line})"
            head_style = (_Palette.LOCATION, _Palette.BOLD)
        self._write(self._style(header, *head_style))
        self._show_source_line(file, line)
        while True:
            self._write(self._style("(larkin) ", _Palette.NOTE), end="")
            raw = self.stdin.readline()
            if raw == "":
                raise DebuggerQuit()
            command = raw.strip()
            if not command:
                command = self.last_command
            else:
                self.last_command = command
            if not command:
                continue
            if self._execute_command(
                command, vm, call_stack, frame, ip, file, line, function
            ):
                return

    # -- commands ------------------------------------------------------
    def _execute_command(
        self,
        command: str,
        vm: Any,
        call_stack: list[Any],
        frame: Any,
        ip: int,
        file: str,
        line: int,
        function: str,
    ) -> bool:
        name, _, argument = command.partition(" ")
        argument = argument.strip()
        name = name.lower()
        if name in ("c", "cont", "continue", "fc"):
            self.mode = "continue"
            self._write(self._style("Continuing.", _Palette.DIM))
            return True
        if name in ("r", "run"):
            raise DebuggerRestart()
        if name in ("s", "step"):
            self.mode = "step"
            self.step_file, self.step_line = file, line
            return True
        if name in ("si", "stepi", "step-instruction"):
            self.mode = "stepi"
            return True
        if name in ("n", "next"):
            self.mode = "next"
            self.next_depth = len(call_stack)
            self.next_file, self.next_line = file, line
            return True
        if name in ("ni", "nexti", "next-instruction"):
            self.mode = "nexti"
            self.next_depth = len(call_stack)
            return True
        if name in ("finish", "fin"):
            self.mode = "finish"
            self.finish_depth = len(call_stack)
            self._write(self._style("Run till exit from #0  " + function,
                                   _Palette.DIM))
            return True
        if name in ("b", "break", "tbreak"):
            new_bp = self._add_breakpoint(
                argument, file, line, temporary=name == "tbreak"
            )
            if (
                new_bp is not None
                and new_bp.kind == "line"
                and new_bp.line == line
                and self._file_matches(new_bp.file, file)
            ):
                self._breakpoint_skip = (function, file, line)
            return False
        if name in ("d", "delete"):
            self._delete_breakpoint(argument, file, line)
            return False
        if name in ("disable", "dis"):
            self._set_enabled(argument, False)
            return False
        if name in ("enable", "en"):
            self._set_enabled(argument, True)
            return False
        if name in ("clear",):
            self._delete_breakpoint(argument, file, line)
            return False
        if name in ("info", "i"):
            self._info(argument, vm, call_stack, frame, file, line, ip)
            return False
        if name in ("bt", "backtrace", "where"):
            self._backtrace(call_stack)
            return False
        if name in ("p", "print"):
            self._print_value(argument, vm, frame)
            return False
        if name in ("set",):
            self._set_value(argument, vm, frame)
            return False
        if name in ("l", "list"):
            self._list_source(argument, file, line)
            return False
        if name in ("disassemble", "disas"):
            self._disassemble(frame, ip)
            return False
        if name in ("h", "help", "?"):
            self._help()
            return False
        if name in ("q", "quit", "exit"):
            raise DebuggerQuit()
        self._write(self._style(f"Undefined command: \"{command}\".  Try \"help\".",
                                _Palette.WARNING))
        return False

    def _add_breakpoint(
        self, argument: str, file: str, line: int, *, temporary: bool = False
    ) -> Breakpoint | None:
        if not argument:
            self._write("usage: break <line> | break <file>:<line> | break <function>")
            return None
        if ":" in argument and not argument.endswith(":"):
            candidate_file, _, candidate_line = argument.rpartition(":")
            if candidate_line.isdigit():
                breakpoint = Breakpoint(
                    self.next_breakpoint,
                    "line",
                    candidate_file,
                    int(candidate_line),
                    temporary=temporary,
                )
            else:
                breakpoint = None
        elif argument.isdigit():
            breakpoint = Breakpoint(
                self.next_breakpoint, "line", file, int(argument), temporary=temporary
            )
        else:
            breakpoint = Breakpoint(
                self.next_breakpoint,
                "function",
                function=argument,
                temporary=temporary,
            )
        if breakpoint is None:
            self._write(f"invalid breakpoint: {argument}")
            return None
        self.next_breakpoint += 1
        self.breakpoints.append(breakpoint)
        if breakpoint.kind == "line":
            self._write(self._style(
                f"Breakpoint {breakpoint.number} at {breakpoint.file}:{breakpoint.line}",
                _Palette.ERROR))
            text = self._source_line(breakpoint.file, breakpoint.line)
            if text is not None:
                self._write(f"{breakpoint.line:5d}\t{text}")
        else:
            self._write(self._style(
                f"Breakpoint {breakpoint.number} at function {breakpoint.function}",
                _Palette.ERROR))
        return breakpoint

    def _delete_breakpoint(self, argument: str, file: str, line: int) -> None:
        if not argument:
            self.breakpoints.clear()
            self._write("Delete all breakpoints? (y or n) [assumed y]")
            self._write("All breakpoints deleted")
            return
        if argument.isdigit():
            number = int(argument)
            for index, bp in enumerate(self.breakpoints):
                if bp.number == number:
                    del self.breakpoints[index]
                    self._write(f"Deleted breakpoint {number}")
                    return
            self._write(f"No breakpoint number {number}.")
            return
        if ":" in argument:
            target_file, _, target_line = argument.rpartition(":")
            if target_line.isdigit():
                self.breakpoints = [
                    bp
                    for bp in self.breakpoints
                    if not (
                        bp.kind == "line"
                        and bp.line == int(target_line)
                        and self._file_matches(bp.file, target_file)
                    )
                ]
                self._write(f"Deleted breakpoints at {argument}")
                return
        self.breakpoints = [
            bp
            for bp in self.breakpoints
            if not (bp.kind == "function" and bp.function == argument)
        ]
        self._write(f"Deleted function breakpoint {argument}")

    def _set_enabled(self, argument: str, enabled: bool) -> None:
        if not argument:
            for bp in self.breakpoints:
                bp.enabled = enabled
            self._write("All breakpoints " + ("enabled" if enabled else "disabled"))
            return
        if not argument.isdigit():
            self._write("usage: enable|disable <breakpoint-number>")
            return
        number = int(argument)
        for bp in self.breakpoints:
            if bp.number == number:
                bp.enabled = enabled
                self._write(
                    f"Breakpoint {number} {'enabled' if enabled else 'disabled'}"
                )
                return
        self._write(f"No breakpoint number {number}.")

    def _info(
        self,
        argument: str,
        vm: Any,
        call_stack: list[Any],
        frame: Any,
        file: str,
        line: int,
        ip: int,
    ) -> None:
        what = argument.lower()
        if what in ("locals", "local", "l"):
            names = frame.function.local_names
            if not names:
                self._write("No local symbol information.")
                return
            for index, name in enumerate(names):
                if index < len(frame.locals):
                    self._write(f"{name} = {format_value(frame.locals[index])}")
            return
        if what in ("args", "arguments", "a"):
            names = frame.function.local_names
            if not names:
                self._write("No argument information.")
                return
            for index in range(min(frame.function.params, len(frame.locals))):
                name = names[index] if index < len(names) else f"arg{index}"
                self._write(f"{name} = {format_value(frame.locals[index])}")
            return
        if what in ("globals", "global", "g"):
            for name in sorted(vm.globals):
                self._write(f"{name} = {format_value(vm.globals[name])}")
            return
        if what in ("breakpoints", "break", "b"):
            self._breakpoint_table()
            return
        if what in ("stack", "s"):
            self._backtrace(call_stack)
            return
        if what in ("frame", "f"):
            self._write(f"Stack level 0, frame at {file}:{line}:")
            self._write(f" {frame.function.name}; saved pc = {ip}")
            return
        if what in ("line",):
            self._write(f"Line {line} of \"{file}\" starts at address ...")
            self._show_source_line(file, line)
            return
        if what in ("source",):
            self._write(f"Current source file is {file}")
            return
        self._write(
            "usage: info locals | args | globals | breakpoints | frame | "
            "line | source | stack"
        )

    def _breakpoint_table(self) -> None:
        if not self.breakpoints:
            self._write("No breakpoints or watchpoints.")
            return
        self._write("Num     Type           Disp Enb What")
        for bp in self.breakpoints:
            disposition = "del" if bp.temporary else "keep"
            enabled = "y" if bp.enabled else "n"
            self._write(
                f"{bp.number:<7} breakpoint     {disposition:<4} {enabled:<3} "
                f"{bp.describe()} (hits {bp.hits})"
            )

    def _backtrace(self, call_stack: list[Any]) -> None:
        for index, frame in enumerate(reversed(call_stack)):
            span = frame.function.span_at(frame.last_ip)
            marker = "*" if index == 0 else " "
            self._write(
                f"{marker}#{index}  {frame.function.name} () at "
                f"{span.file}:{span.start_line}"
            )

    def _print_value(self, argument: str, vm: Any, frame: Any) -> None:
        if not argument:
            self._write("usage: print <name|literal>")
            return
        value: Any
        try:
            if argument in ("true", "false"):
                value = argument == "true"
            elif argument == "nil":
                value = None
            elif argument.startswith('"') and argument.endswith('"'):
                value = argument[1:-1]
            elif argument.startswith("'") and argument.endswith("'"):
                value = argument[1:-1]
            else:
                value = int(argument, 0)
            self._write("$1 = " + format_value(value))
            return
        except ValueError:
            pass
        names = frame.function.local_names
        for index, name in enumerate(names):
            if name == argument and index < len(frame.locals):
                self._write(f"${index + 1} = {format_value(frame.locals[index])}")
                return
        for name in vm.globals:
            if name == argument or name.endswith("::" + argument):
                self._write(f"$1 = {format_value(vm.globals[name])}")
                return
        self._write(f"No symbol \"{argument}\" in current context.")

    def _set_value(self, argument: str, vm: Any, frame: Any) -> None:
        text = argument
        if text.startswith("var "):
            text = text[4:].strip()
        if "=" not in text:
            self._write("usage: set var <name> = <literal>")
            return
        name, _, literal = text.partition("=")
        name, literal = name.strip(), literal.strip()
        try:
            if literal in ("true", "false"):
                value: Any = literal == "true"
            elif literal == "nil":
                value = None
            elif literal.startswith('"') and literal.endswith('"'):
                value = literal[1:-1]
            elif literal.startswith("'") and literal.endswith("'"):
                value = literal[1:-1]
            else:
                value = float(literal) if "." in literal else int(literal, 0)
        except ValueError:
            self._write(f"Invalid literal: {literal}")
            return
        names = frame.function.local_names
        for index, local_name in enumerate(names):
            if local_name == name and index < len(frame.locals):
                frame.locals[index] = value
                self._write(f"{name} = {format_value(value)}")
                return
        for global_name in vm.globals:
            if global_name == name or global_name.endswith("::" + name):
                vm.globals[global_name] = value
                self._write(f"{global_name} = {format_value(value)}")
                return
        self._write(f"No symbol \"{name}\" in current context.")

    def _list_source(self, argument: str, file: str, line: int) -> None:
        if argument:
            try:
                line = int(argument)
            except ValueError:
                self._write("usage: list [line]")
                return
        lines = self._source_lines(file)
        if not lines:
            self._write(f"cannot read source file: {file}")
            return
        start = max(1, line - 4)
        end = min(len(lines), line + 5)
        for number in range(start, end + 1):
            marker = ">" if number == line else " "
            prefix = f"{marker} {number:5d}"
            body = lines[number - 1].rstrip()
            if marker == ">":
                self._write(self._style(prefix, _Palette.BOLD, _Palette.LOCATION)
                            + "\t" + self._style(body, _Palette.BOLD))
            else:
                self._write(self._style(prefix, _Palette.LINE_NO) + "\t" + body)
        if end < len(lines):
            self._write("(type `list <line>` to see more)")

    def _disassemble(self, frame: Any, ip: int) -> None:
        function = frame.function
        self._write(f"Dump of assembler code for function {function.name}:")
        for index, instruction in enumerate(function.code):
            op = instruction[0]
            name = bytecode.opcode_name(op)
            operands = " ".join(str(value) for value in instruction[1:])
            marker = "=>" if index == ip else "  "
            suffix = f"    # {operands}" if operands else ""
            line_text = f" {marker} {index:4d}: {name}{suffix}"
            self._write(self._style(line_text, _Palette.BOLD, _Palette.LOCATION)
                        if index == ip else line_text)
        self._write("End of assembler dump.")

    def _help(self) -> None:
        self._write(
            "Commands: run [r] (restart), continue [c], step [s] (source line), "
            "stepi [si] (instruction), next [n], nexti [ni], finish"
        )
        self._write(
            "  break [b] <line|file:line|function>, tbreak, enable/disable <n>, "
            "delete [n], clear"
        )
        self._write(
            "  info locals|args|globals|breakpoints|frame|line|source|stack, "
            "bt/where, print [p] <name>, set var <name> = <literal>"
        )
        self._write(
            "  list [l] [line], disassemble [disas], help, quit [q]. "
            "Stops print the current source line."
        )

    def _write(self, text: str, *, end: str = "\n") -> None:
        self.stderr.write(text + end)
        self.stderr.flush()

    def _style(self, text: str, *styles: str) -> str:
        """Wrap ``text`` in ANSI styles when colour is enabled for this UI."""
        if not self._color or not styles:
            return text
        return "".join(styles) + text + _Palette.RESET

    # -- public API ----------------------------------------------------
    def run(self) -> int:
        from .vm import VM

        self._write(self._style("Starting program (Larkin bytecode VM).",
                                _Palette.NOTE))
        while True:
            self.started = False
            self.mode = "continue"
            try:
                code = VM(self.bundle, argv=self.argv, debugger=self).run()
            except DebuggerRestart:
                self._write(self._style("Restarting program from the entry point.",
                                        _Palette.NOTE))
                continue
            except DebuggerQuit:
                return 0
            self._write(self._style("[Inferior 1 (process) exited normally]",
                                    _Palette.NOTE))
            return code

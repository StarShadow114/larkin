"""A small source-level debugger for the Larkin bytecode VM.

The debugger is modeled on gdb's basic workflow: it stops at the entry point,
lets the user set breakpoints, inspect locals/globals and the call stack, and
then step, step over, finish or continue.  It is deliberately dependency-free
and works over stdin/stdout, so it can be scripted:

    printf 'break 4\\ncontinue\\ninfo locals\\nquit\\n' | larkin debug app.lk
"""

from __future__ import annotations

import sys
from typing import Any

from .vm import format_value

__all__ = ["Debugger", "DebuggerQuit"]


class DebuggerQuit(Exception):
    """Raised when the user quits the debugger."""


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
    ) -> None:
        self.bundle = bundle
        self.argv = list(argv or [])
        self.stdin = stdin if stdin is not None else sys.stdin
        self.stderr = stderr if stderr is not None else sys.stderr
        entry = bundle.get("entry", "")
        entry_function = bundle.get("entry_function", "main")
        self.entry_name = f"{entry}::{entry_function}"
        self.breakpoints: list[tuple[str, int]] = []
        self.function_breakpoints: list[str] = []
        self.started = False
        self.mode = "continue"
        self.next_depth = 0
        self.next_line = 0
        self.finish_depth = 0
        self.last_command = ""

    # -- VM hook -------------------------------------------------------
    def tick(self, vm: Any, call_stack: list[Any], frame: Any, ip: int) -> None:
        if frame.function.name != self.entry_name and not self.started:
            return  # skip module initializer frames
        span = frame.function.span_at(ip)
        line = span.start_line
        if not self.started:
            self.started = True
            self._pause(vm, call_stack, frame, ip, reason="entry")
            return
        if self.mode == "step":
            self.mode = "continue"
            self._pause(vm, call_stack, frame, ip, reason="step")
            return
        if self.mode == "next":
            if len(call_stack) <= self.next_depth and line != self.next_line:
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="next")
            return
        if self.mode == "finish":
            if len(call_stack) < self.finish_depth:
                self.mode = "continue"
                self._pause(vm, call_stack, frame, ip, reason="finish")
            return
        if ip == 0 and any(
            frame.function.name == name
            or frame.function.name.endswith("::" + name)
            for name in self.function_breakpoints
        ):
            self._pause(vm, call_stack, frame, ip, reason="function breakpoint")
            return
        for breakpoint_file, breakpoint_line in self.breakpoints:
            if breakpoint_line == line and self._file_matches(
                breakpoint_file, span.file
            ):
                self._pause(vm, call_stack, frame, ip, reason="breakpoint")
                return

    @staticmethod
    def _file_matches(breakpoint_file: str, span_file: str) -> bool:
        if not breakpoint_file:
            return True
        if breakpoint_file == span_file:
            return True
        return span_file.endswith("/" + breakpoint_file) or span_file.endswith(
            breakpoint_file
        )

    # -- command loop --------------------------------------------------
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
    ) -> None:
        file, line, function = self._location(frame, ip)
        self._write(f"Paused ({reason}) at {function} ({file}:{line})")
        while True:
            self._write("(larkin) ", end="")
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
        if name in ("c", "cont", "continue", "r", "run"):
            self.mode = "continue"
            return True
        if name in ("s", "step", "si"):
            self.mode = "step"
            return True
        if name in ("n", "next", "ni"):
            self.mode = "next"
            self.next_depth = len(call_stack)
            self.next_line = line
            return True
        if name in ("finish", "fin"):
            self.mode = "finish"
            self.finish_depth = len(call_stack)
            return True
        if name in ("b", "break"):
            self._add_breakpoint(argument, file, line)
            return False
        if name in ("d", "delete"):
            self._delete_breakpoint(argument, file, line)
            return False
        if name in ("info", "i"):
            self._info(argument, vm, call_stack, frame)
            return False
        if name in ("bt", "backtrace", "where"):
            self._backtrace(call_stack)
            return False
        if name in ("p", "print", "inspect"):
            self._print_value(argument, vm, frame)
            return False
        if name in ("l", "list"):
            self._list_source(argument, file, line)
            return False
        if name in ("h", "help", "?"):
            self._help()
            return False
        if name in ("q", "quit", "exit"):
            raise DebuggerQuit()
        self._write(f"unknown command: {command} (try `help`)")
        return False

    def _add_breakpoint(self, argument: str, file: str, line: int) -> None:
        if not argument:
            self._write("usage: break <line> | break <file>:<line> | break <function>")
            return
        if ":" in argument and not argument.endswith(":"):
            candidate_file, _, candidate_line = argument.rpartition(":")
            if candidate_line.isdigit():
                self.breakpoints.append((candidate_file, int(candidate_line)))
                self._write(
                    f"Breakpoint at {candidate_file}:{candidate_line}"
                )
                return
        if argument.isdigit():
            self.breakpoints.append((file, int(argument)))
            self._write(f"Breakpoint at {file}:{argument}")
            return
        self.function_breakpoints.append(argument)
        self._write(f"Breakpoint at function {argument}")

    def _delete_breakpoint(self, argument: str, file: str, line: int) -> None:
        if not argument:
            self.breakpoints.clear()
            self.function_breakpoints.clear()
            self._write("All breakpoints deleted")
            return
        if argument.isdigit():
            number = int(argument)
            self.breakpoints = [
                (bp_file, bp_line)
                for bp_file, bp_line in self.breakpoints
                if not (bp_line == number and self._file_matches(bp_file, file))
            ]
            self._write(f"Deleted breakpoint at line {number}")
            return
        self.function_breakpoints = [
            name for name in self.function_breakpoints if name != argument
        ]
        self._write(f"Deleted function breakpoint {argument}")

    def _info(self, argument: str, vm: Any, call_stack: list[Any], frame: Any) -> None:
        what = argument.lower()
        if what in ("locals", "local", "l"):
            if frame.function.local_names:
                for index, name in enumerate(frame.function.local_names):
                    if index < len(frame.locals):
                        self._write(f"{name} = {format_value(frame.locals[index])}")
            else:
                self._write("no local debug names in this bundle")
            return
        if what in ("globals", "global", "g"):
            for name in sorted(vm.globals):
                self._write(f"{name} = {format_value(vm.globals[name])}")
            return
        if what in ("breakpoints", "break", "b"):
            if not self.breakpoints and not self.function_breakpoints:
                self._write("No breakpoints")
                return
            for index, (bp_file, bp_line) in enumerate(self.breakpoints, 1):
                self._write(f"{index}: {bp_file}:{bp_line}")
            for name in self.function_breakpoints:
                self._write(f"function: {name}")
            return
        if what in ("stack", "s"):
            self._backtrace(call_stack)
            return
        if what in ("frame", "f"):
            self._write(
                f"{frame.function.name} at local slot depth {len(frame.stack)}"
            )
            return
        self._write("usage: info locals | globals | breakpoints | stack")

    def _backtrace(self, call_stack: list[Any]) -> None:
        for index, frame in enumerate(reversed(call_stack)):
            span = frame.function.span_at(frame.last_ip)
            marker = "*" if index == 0 else " "
            self._write(
                f"{marker} #{index} {frame.function.name} at "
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
            self._write(format_value(value))
            return
        except ValueError:
            pass
        names = frame.function.local_names
        for index, name in enumerate(names):
            if name == argument and index < len(frame.locals):
                self._write(f"{name} = {format_value(frame.locals[index])}")
                return
        for name in vm.globals:
            if name == argument or name.endswith("::" + argument):
                self._write(f"{name} = {format_value(vm.globals[name])}")
                return
        self._write(f"no such variable or literal: {argument}")

    def _list_source(self, argument: str, file: str, line: int) -> None:
        if argument:
            try:
                line = int(argument)
            except ValueError:
                self._write("usage: list [line]")
                return
        try:
            with open(file, "r", encoding="utf-8") as stream:
                lines = stream.readlines()
        except OSError:
            self._write(f"cannot read source file: {file}")
            return
        start = max(1, line - 4)
        end = min(len(lines), line + 5)
        for number in range(start, end + 1):
            marker = ">" if number == line else " "
            self._write(f"{marker} {number:4d}  {lines[number - 1].rstrip()}")

    def _help(self) -> None:
        self._write(
            "commands: run/continue [c], step [s], next [n], finish, "
            "break [b] <line|file:line|function>, delete [d] [line], "
            "info locals|globals|breakpoints|stack, print [p] <name>, "
            "list [l] [line], bt, help, quit"
        )

    def _write(self, text: str, *, end: str = "\n") -> None:
        self.stderr.write(text + end)
        self.stderr.flush()

    # -- public API ----------------------------------------------------
    def run(self) -> int:
        from .vm import VM

        try:
            return VM(self.bundle, argv=self.argv, debugger=self).run()
        except DebuggerQuit:
            return 0

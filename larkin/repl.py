"""``larkin repl`` — the 0.2.5-PreRelease2 instant-programming environment.

The session keeps the accepted source lines and rebuilds a small ``.lks``
script on every submission, then executes only the freshly compiled
``__repl_N`` function on a fresh VM.  Replaying the accepted lines inside
that function is what makes bindings from earlier lines visible; because
nothing but ``__repl_N`` is called, earlier submissions are never re-executed
(so their ``print`` output does not repeat).  The compiler pipeline, checker
and diagnostics are exactly the same ones used by ``larkin run``.

A trailing expression is echoed with ``println(str(expr))``.  Expression
statements that are already calls to ``print``/``println``/``eprintln`` are
left alone so output is not duplicated.
"""

from __future__ import annotations

import io
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ast
from .diag import DiagnosticBag, Renderer
from .i18n import I18n
from .lexer import tokenize
from .parser import Parser

__all__ = ["ReplSession", "ReplResult", "run_repl"]

_PROMPT = "larkin> "
_CONT = "   ... "

_HELP = """Larkin REPL — 0.2.5-PreRelease2 instant programming
  :help              show this help
  :quit / :q         leave the REPL
  :reset             clear the session history
  :history           list accepted lines
  :load <file.lk>    append a source file to the session
  :contract <level>  ignore | observe | enforce (contract level)
  :dump              print the source used for the next submission

Type any Larkin expression or statement.  A trailing expression is echoed;
declarations (fn/let/const/...) stay visible for the rest of the session.
Incomplete input (unclosed braces/parens) continues on the next line.
"""

_DECL_STARTERS = frozenset(
    {"fn", "let", "mut", "const", "static", "struct", "enum", "trait",
     "impl", "class", "type", "newtype", "team", "import", "from"}
)

_ECHO_SKIP = frozenset({"println", "print", "eprintln", "panic", "_exit"})

#: Expression node kinds whose value is meaningful to echo in the REPL.
_ECHO_OK = (
    ast.IntLit, ast.LongLit, ast.FloatLit, ast.StrLit, ast.CharLit,
    ast.BoolLit, ast.NilLit, ast.Var, ast.Path, ast.ArrayLit,
    ast.TupleLit, ast.Binary, ast.Unary, ast.Call, ast.Index, ast.Slice,
    ast.FieldAccess, ast.Cast, ast.TypeTest, ast.Unwrap, ast.RangeExpr,
    ast.StructLit, ast.SuperExpr,
)


@dataclass
class ReplResult:
    """Outcome of one submission."""

    ok: bool
    output: str = ""
    error: str = ""
    #: Value echoed for a trailing expression, when applicable.
    echoed: bool = False


@dataclass
class ReplSession:
    """Stateful REPL session."""

    lang: str = "en"
    contract_level: str = "enforce"
    lines: list[str] = field(default_factory=list)
    counter: int = 0
    #: Pending (incomplete) input accumulated across prompts.
    pending: list[str] = field(default_factory=list)
    #: One VM kept for the whole session so mutable globals persist.
    vm: Any = field(default=None, repr=False)

    def _needs_more(self, text: str) -> bool:
        """True when ``text`` ends with unbalanced delimiters."""
        bag = DiagnosticBag()
        tokens = tokenize(text, "<repl>", bag)
        depth = {"{": 0, "(": 0, "[": 0}
        close = {"}": "{", ")": "(", "]": "["}
        for token in tokens:
            if token.kind in depth:
                depth[token.kind] += 1
            elif token.kind in close:
                depth[close[token.kind]] = max(0, depth[close[token.kind]] - 1)
        return any(depth.values()) or any(
            d.code in ("E0005", "E0006", "E0007") for d in bag.diagnostics
        )

    def _is_declaration(self, text: str) -> bool:
        bag = DiagnosticBag()
        tokens = tokenize(text, "<repl>", bag)
        for token in tokens:
            if token.kind in ("NEWLINE", "COMMENT", "DOC_COMMENT", "EOF"):
                continue
            return token.kind in _DECL_STARTERS or token.text in _DECL_STARTERS
        return False

    def _rewrite_echo(self, text: str) -> tuple[str, bool]:
        """Wrap a trailing expression in ``println(str(...))``."""
        bag = DiagnosticBag()
        tokens = tokenize(text, "<repl>", bag)
        if bag.has_errors:
            return text, False
        parser = Parser(tokens, "<repl>", "repl", DiagnosticBag())
        module = parser.parse_script()
        for decl in module.decls:
            if isinstance(decl, ast.FnDecl) and decl.name == "__script":
                items = decl.body.items
                if not items:
                    return text, False
                last = items[-1]
                if not isinstance(last, _ECHO_OK):
                    return text, False
                if isinstance(last, ast.Call) and isinstance(last.callee, ast.Var):
                    if last.callee.name in _ECHO_SKIP:
                        return text, False
                if last.span.is_empty:
                    return text, False
                expr = last.span.slice_text(text)
                start, end = last.span.start_offset, last.span.end_offset
                return text[:start] + f"println(str({expr}))" + text[end:], True
        return text, False

    def source_for(self, body: str, *, decl: str | None = None) -> str:
        """Full ``.lk`` source for the next submission.

        Accepted declarations are module-level (so they become VM globals and
        stay visible); only ``__repl_N`` is ever executed.
        """
        name = f"__repl_{self.counter}"
        parts = ["fn main() -> Void {}"]
        if self.lines:
            parts.append("\n".join(self.lines))
        if decl is not None:
            parts.append(decl)
        if decl is not None:
            parts.append(f"fn {name}() -> Void {{}}")
        else:
            parts.append(f"fn {name}() -> Void {{\n{body}\n}}")
        return "\n".join(parts) + "\n"

    def submit(self, text: str) -> ReplResult:
        """Compile and execute one submission."""
        from .build import _load_message_tables, render_custom_error
        from .bytecode import validate_bundle
        from .python_api import compile_bundle
        from .vm import LarkinRuntimeError, LarkinThrown, VM

        is_decl = self._is_declaration(text)
        body, echoed = (text, False) if is_decl else self._rewrite_echo(text)
        name = f"__repl_{self.counter}"
        source = self.source_for(body, decl=text if is_decl else None)
        try:
            bundle = compile_bundle(source, filename="repl.lk")
        except Exception as exc:  # noqa: BLE001 - compile diagnostics as text
            self.counter += 1
            return ReplResult(False, error=str(exc).rstrip(), echoed=echoed)

        out, err = io.StringIO(), io.StringIO()
        if self.vm is None:
            self.vm = VM(bundle, stdout=out, stderr=err,
                         contract_mode=self.contract_level)
        else:
            self.vm.functions.update(validate_bundle(bundle))
            self.vm.classes.update(bundle.get("classes") or {})
            for entry in bundle.get("globals") or []:
                gname, thunk = entry.get("name"), entry.get("thunk")
                if not isinstance(gname, str) or gname in self.vm.globals:
                    continue
                if gname not in [g.get("name") for g in self.vm._global_meta]:
                    self.vm._global_meta.append(dict(entry))
                if entry.get("lazy"):
                    continue
                init = self.vm.functions.get(thunk)
                if init is not None:
                    self.vm.globals[gname] = self.vm._execute(init, [])
        vm = self.vm
        vm._stdout, vm._stderr = out, err
        self.counter += 1
        try:
            vm.run_function(f"repl::{name}", [])
        except LarkinThrown as error:
            i18n = I18n.from_tables(self.lang, _load_message_tables())
            err.write(render_custom_error(error, i18n))
            err.write("\n")
            return ReplResult(False, output=out.getvalue(),
                             error=err.getvalue().rstrip(), echoed=echoed)
        except LarkinRuntimeError as error:
            i18n = I18n.from_tables(self.lang, _load_message_tables())
            err.write(error.render(Renderer(i18n)))
            err.write("\n")
            return ReplResult(False, output=out.getvalue(),
                             error=err.getvalue().rstrip(), echoed=echoed)
        except Exception as exc:  # noqa: BLE001 - keep the session alive
            return ReplResult(False, output=out.getvalue(),
                             error=f"internal error: {exc}", echoed=echoed)
        # Only persist declarations; they become module-level globals/functions
        # and are re-initialised (not re-executed) on the next submission.
        if self._is_declaration(text):
            self.lines.append(text.rstrip())
        return ReplResult(True, output=out.getvalue(), echoed=echoed)

    def accept_line(self, line: str) -> tuple[bool, ReplResult | None]:
        """Feed one prompt line; return ``(need_more, result)``."""
        self.pending.append(line)
        text = "\n".join(self.pending)
        if self._needs_more(text):
            return True, None
        self.pending = []
        if not text.strip():
            return False, ReplResult(True)
        return False, self.submit(text)


def run_repl(
    *,
    lang: str = "en",
    contract_level: str = "enforce",
    stdin: Any = None,
    stdout: Any = None,
    stderr: Any = None,
) -> int:
    """Drive an interactive REPL; return the process exit code."""
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    session = ReplSession(lang=lang, contract_level=contract_level)
    print("Larkin REPL 0.2.5-PreRelease2  —  :help for help, :quit to exit",
          file=out)
    while True:
        try:
            prompt = _CONT if session.pending else _PROMPT
            line = input(prompt) if inp is sys.stdin else inp.readline()
        except (EOFError, KeyboardInterrupt):
            print(file=out)
            return 0
        if inp is not sys.stdin and line == "":
            return 0
        stripped = line.strip()
        if not session.pending and stripped.startswith(":"):
            cmd, _, argument = stripped.partition(" ")
            argument = argument.strip()
            if cmd in (":quit", ":q", ":exit"):
                return 0
            if cmd == ":help":
                print(_HELP, file=out)
                continue
            if cmd == ":reset":
                session.lines.clear()
                session.pending.clear()
                print("session cleared", file=out)
                continue
            if cmd == ":history":
                for i, item in enumerate(session.lines, 1):
                    print(f"{i:3d}  {item}", file=out)
                continue
            if cmd == ":dump":
                print(session.source_for("<next input>"), file=out)
                continue
            if cmd == ":contract":
                if argument in ("ignore", "observe", "enforce"):
                    session.contract_level = argument
                    print(f"contract level: {argument}", file=out)
                else:
                    print("usage: :contract ignore|observe|enforce", file=err)
                continue
            if cmd == ":load":
                path = Path(argument).expanduser()
                if not path.is_file():
                    print(f"no such file: {path}", file=err)
                    continue
                text = path.read_text(encoding="utf-8")
                result = session.submit(text)
                if result.output:
                    print(result.output, end="", file=out)
                if result.error:
                    print(result.error, file=err)
                else:
                    print(f"loaded {path}", file=out)
                continue
            print(f"unknown command: {cmd}", file=err)
            continue
        need_more, result = session.accept_line(line.rstrip("\n"))
        if need_more:
            continue
        if result is None:
            continue
        if result.output:
            print(result.output, end="", file=out)
        if result.error:
            print(result.error, file=err)
    return 0

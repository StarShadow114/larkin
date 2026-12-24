"""Recursive-descent parser for the Larkin language.

The parser turns the token stream produced by :mod:`larkin.lexer` into the
concrete syntax tree declared in :mod:`larkin.ast`.

Design notes
------------
* Every ``parse_*`` method either returns a node or raises nothing: malformed
  input is reported through the shared :class:`~larkin.diag.DiagnosticBag` and
  the parser synchronises on ``NEWLINE`` / ``;`` / ``}`` / a top-level keyword.
  The caller always receives an :class:`~larkin.ast.Module`.
* Newlines are real tokens.  They terminate statements inside ``{ }`` blocks,
  while the lexer already removes them inside ``(`` and ``[``.  Continuation
  across a line break is allowed after a binary operator, a comma, a dot, an
  assignment operator, ``->`` and ``else``.
* Bracket disambiguation (ARCHITECTURE section 11.1) is implemented exactly as
  specified: after a primary expression that starts with an identifier or a
  path, the parser *speculatively* parses ``[ Type, ... ]``.  The expression is
  a generic application **iff** the matching ``]`` is followed by ``(``, ``{``
  or ``::``; otherwise the tokens are restored and the bracket is parsed as an
  index/slice.  In expression position a leading ``[`` starts an array literal;
  in type position ``[T]`` is an array type.
* Struct literals are not allowed in the "head" expression of ``if`` /
  ``while`` / ``for`` / ``match`` so that the following ``{`` is unambiguously
  the body.  This mirrors the usual Rust-style restriction; nested delimiters
  re-enable struct literals.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Callable

from . import ast
from .diag import DiagnosticBag
from .lexer import tokenize
from .span import Span, merge_spans, synthetic_span
from .tokens import KEYWORDS, TYPE_KEYWORDS, Token, describe_kind

__all__ = ["Parser", "parse_source", "parse_file"]

#: Tokens that introduce a top-level declaration (used for error recovery).
_DECL_STARTERS: frozenset[str] = frozenset(
    {"fn", "struct", "enum", "trait", "impl", "import", "export", "@", "#",
     "let", "mut", "lazy", "from", "team"}
)

#: Assignment operator spellings.
_ASSIGN_OPS: frozenset[str] = frozenset({"=", "+=", "-=", "*=", "/=", "%="})

#: Binary operators from lowest to highest precedence.
_BINARY_LEVELS: tuple[tuple[str, ...], ...] = (
    ("||", "or"),
    ("&&", "and"),
    ("|",),
    ("^",),
    ("&",),
    ("==", "!="),
    ("<", "<=", ">", ">="),
    ("__is__",),
    ("<<", ">>"),
    ("+", "-"),
    ("*", "/", "%"),
)

#: Sentinel level for ``is`` / ``is not`` / ``not is`` (binds tighter than
#: comparisons, looser than arithmetic/shifts/casts).
_IS_LEVEL: int = _BINARY_LEVELS.index(("__is__",))

_CLOSERS: frozenset[str] = frozenset({")", "]", "}"})
_CLOSER_TO_OPENER: dict[str, str] = {")": "(", "]": "[", "}": "{"}

#: Tokens that may begin an expression (used to decide whether ``return`` has a
#: value and whether an open range has an upper bound).
_EXPR_PREFIX_KINDS: frozenset[str] = frozenset(
    {
        "INT", "FLOAT", "STR", "CHAR", "IDENT",
        "true", "false", "nil",
        "if", "while", "for", "loop", "match", "return", "break", "continue",
        "try", "raise", "with", "super", "LONG", "class", "type", "newtype",
        "believe", "do", "not", "together", "share", "switch", "$", "const", "static",
        "(", "[", "{", "-", "!", "~", "&", "*", "**",
        # v0.2.5-PreRelease2: prefix inc/dec and assertion clauses.
        "++", "--", "contract_assert",
    }
)


class Parser:
    """A recursive-descent parser over a token list.

    Args:
        tokens: Token list produced by :func:`larkin.lexer.tokenize`.
        file: File name recorded in spans.
        module_path: Module path (``util::str``) stored on the module node.
        bag: Destination for syntax diagnostics.
    """

    def __init__(
        self,
        tokens: list[Token],
        file: str,
        module_path: str,
        bag: DiagnosticBag,
    ) -> None:
        self.tokens: list[Token] = list(tokens)
        self.file = file
        self.module_path = module_path
        self.bag = bag
        self.index = 0
        #: > 0 while parsing the head expression of a control-flow construct.
        self._no_struct_lit = 0
        self._no_as_cast = False
        if not self.tokens or self.tokens[-1].kind != "EOF":
            span = self.tokens[-1].span if self.tokens else synthetic_span(file)
            self.tokens.append(Token("EOF", "", None, span))

    # ------------------------------------------------------------------
    # Token helpers
    # ------------------------------------------------------------------
    @property
    def current(self) -> Token:
        return self.tokens[self.index]

    @property
    def kind(self) -> str:
        return self.tokens[self.index].kind

    def at(self, *kinds: str) -> bool:
        return self.tokens[self.index].kind in kinds

    def advance(self) -> Token:
        token = self.tokens[self.index]
        if self.index < len(self.tokens) - 1:
            self.index += 1
        return token

    def peek(self, offset: int = 1) -> Token:
        index = min(self.index + offset, len(self.tokens) - 1)
        return self.tokens[index]

    def peek_kind(self, offset: int = 1) -> str:
        return self.peek(offset).kind

    def _prev_span(self) -> Span:
        if self.index > 0:
            return self.tokens[self.index - 1].span
        return self.tokens[self.index].span

    def _peek_non_newline(self) -> Token:
        index = self.index
        while index < len(self.tokens) and self.tokens[index].kind == "NEWLINE":
            index += 1
        return self.tokens[min(index, len(self.tokens) - 1)]

    def _skip_newlines(self) -> None:
        while self.at("NEWLINE"):
            self.advance()

    def _skip_newline_before(self, *kinds: str) -> bool:
        """Skip newlines when the next significant token starts with ``kinds``."""
        if not self.at("NEWLINE"):
            return False
        if self._peek_non_newline().kind in kinds:
            self._skip_newlines()
            return True
        return False

    def _sync(self, stop: frozenset[str] | set[str] | tuple[str, ...]) -> None:
        while not self.at("EOF") and self.kind not in stop:
            self.advance()

    def _sync_decl(self) -> None:
        self._sync(frozenset(_DECL_STARTERS) | {"NEWLINE", ";", "}"})

    # ------------------------------------------------------------------
    # Diagnostics helpers
    # ------------------------------------------------------------------
    def _error(self, code: str, span: Span, **args: object) -> None:
        self.bag.add(code, span, **args)

    def _found(self, token: Token | None = None) -> str:
        token = token if token is not None else self.current
        kind = token.kind
        if kind == "EOF":
            return "end of file"
        if kind == "NEWLINE":
            return "end of line"
        if kind == "DOC_COMMENT":
            return "documentation comment"
        if kind == "IDENT":
            return f"identifier `{token.text}`"
        if kind in ("INT", "FLOAT", "STR", "CHAR"):
            return f"{describe_kind(kind)} `{token.text}`"
        if token.text:
            return f"`{token.text}`"
        return describe_kind(kind)

    def _expect(self, kind: str, expected: str | None = None) -> Token:
        token = self.current
        if token.kind == kind:
            return self.advance()
        expected_text = expected or describe_kind(kind)
        if kind in _CLOSERS:
            opener = _CLOSER_TO_OPENER[kind]
            if token.kind == "EOF":
                self._error("E1007", token.span, ch=opener)
                return token
            if token.kind in _CLOSERS:
                self._error(
                    "E1008", token.span, expected=kind, found=token.kind
                )
                return token
        self._error("E1001", token.span, expected=expected_text, found=self._found())
        return token

    def _expect_ident(self, what: str = "identifier") -> Token:
        del what  # kept for call-site readability
        token = self.current
        if token.kind == "IDENT":
            return self.advance()
        if token.kind in KEYWORDS or token.kind in TYPE_KEYWORDS:
            self._error("E1015", token.span, name=token.text)
            return self.advance()
        self._error("E1006", token.span, found=self._found())
        return Token("IDENT", "", None, token.span)

    @staticmethod
    def _ident_text(token: Token) -> str:
        return token.text if token.text else ""

    def _is_path_segment(self, token: Token) -> bool:
        """True when ``token`` may be a path segment after ``::``.

        Normally only identifiers qualify.  ``export`` is additionally accepted
        so ``vas::export(...)`` can call the VirtualASM export hook; this does
        not make ``export`` a general identifier (a plain ``export(...)`` call
        or ``let export = ...`` is still a keyword error).
        """
        return token.kind == "IDENT" or token.kind == "export"

    def _can_start_expr(self, kind: str) -> bool:
        return kind in _EXPR_PREFIX_KINDS

    # ------------------------------------------------------------------
    # Module
    # ------------------------------------------------------------------
    def parse_script(self) -> ast.Module:
        """Parse a ``.lks`` script: declarations plus top-level statements.

        Scripts execute top-down inside a synthetic ``__script`` function, so
        they do not need a ``fn main`` or a ``project.yml``.  Top-level
        ``fn``/``struct``/``enum``/``class``/``type``/``import`` declarations
        are lifted to module declarations; every other top-level statement is
        kept in source order.
        """
        decls: list[ast.Decl] = []
        items: list[ast.Node] = []
        module_doc: str | None = None
        declaration_starters = {
            "fn", "struct", "enum", "trait", "impl", "class", "type",
            "newtype", "import", "from", "export", "lazy", "@", "#", "team",
        }
        while not self.at("EOF"):
            if self.at("NEWLINE") or self.at(";"):
                self.advance()
                continue
            if self.at("COMMENT"):
                self.advance()
                continue
            if self.at("DOC_COMMENT"):
                # Documentation comments are only meaningful for declarations;
                # ignore them in the synthetic statement stream.
                self.advance()
                self._skip_newlines()
                continue
            before = self.index
            if self.current.kind in declaration_starters or self.current.text in (
                "@", "#",
            ):
                decl = self._parse_decl(None)
                if decl is not None:
                    decls.append(decl)
            else:
                item = self._parse_statement()
                items.append(item)
                if self.at(";"):
                    self.advance()
                self._skip_newlines()
            if self.index == before:
                self.advance()
        if items:
            first = getattr(items[0], "span", None)
            last = getattr(items[-1], "span", None)
            body_span = merge_spans(first, last) if first and last else synthetic_span(self.file)
            script = ast.FnDecl(
                "__script", [], [], None,
                ast.Block(items, body_span), [], None, False, body_span,
            )
            decls.append(script)
        else:
            empty = synthetic_span(self.file)
            decls.append(
                ast.FnDecl("__script", [], [], None, ast.Block([], empty),
                           [], None, False, empty)
            )
        if decls:
            span = merge_spans(decls[0].span, decls[-1].span) or synthetic_span(self.file)
        else:
            span = synthetic_span(self.file)
        return ast.Module(self.module_path, decls, module_doc, span)

    def parse_module(self) -> ast.Module:
        """Parse the whole token stream into an :class:`ast.Module`."""
        decls: list[ast.Decl] = []
        module_doc: str | None = None
        while not self.at("EOF"):
            if self.at("NEWLINE"):
                self.advance()
                continue
            if self.at("COMMENT"):
                self.advance()
                continue
            doc_lines: list[str] = []
            blank_after = False
            if self.at("DOC_COMMENT"):
                doc_lines, blank_after = self._collect_doc_comments()
            self._skip_newlines()
            if doc_lines and not decls and blank_after:
                module_doc = "\n".join(doc_lines)
                doc_lines = []
            if self.at("EOF"):
                if doc_lines and not decls:
                    module_doc = "\n".join(doc_lines)
                break
            doc = "\n".join(doc_lines) if doc_lines else None
            before = self.index
            decl = self._parse_decl(doc)
            if decl is not None:
                decls.append(decl)
            if self.index == before:
                # Guarantee progress even on a hopeless token.
                self.advance()
        first = self.tokens[0].span
        last = self.tokens[-1].span
        span = merge_spans(first, last) or synthetic_span(self.file)
        return ast.Module(self.module_path, decls, module_doc, span)

    def _collect_doc_comments(self) -> tuple[list[str], bool]:
        """Collect one contiguous ``///`` block.

        Returns the text lines and whether the block is followed by a blank
        line (which marks it as a module-level doc comment at the top of a
        file).  The lexer collapses consecutive newlines into a single
        ``NEWLINE`` token, so a blank line is detected through the
        ``leading_newlines`` count of the following token.
        """
        lines: list[str] = []
        blank_after = False
        while self.at("DOC_COMMENT"):
            token = self.advance()
            text = token.value if isinstance(token.value, str) else token.text
            lines.append(text.rstrip())
            if not self.at("NEWLINE"):
                break
            self.advance()
            if self.at("DOC_COMMENT"):
                if self.current.leading_newlines >= 1:
                    blank_after = True
                    break
                continue
            blank_after = self.current.leading_newlines >= 1
            break
        return lines, blank_after

    # ------------------------------------------------------------------
    # Declarations
    # ------------------------------------------------------------------
    def _parse_decl(self, doc: str | None) -> ast.Decl | None:
        start = self.current.span
        if self.at("ERROR"):
            self.advance()
            return None
        attrs, directives, exported = self._parse_prefixes()
        lazy = False
        if self.at("lazy"):
            lazy_token = self.advance()
            self._skip_newlines()
            if self.at("fn"):
                decl = self._parse_fn(
                    attrs, doc, exported, in_trait=False, start_span=start
                )
                decl.lazy = True
                if directives:
                    decl.directives = directives
                return decl
            if self.at("let") or self.at("mut"):
                decl = self._parse_global(
                    attrs, doc, exported, start, lazy=True
                )
                if directives:
                    decl.directives = directives
                return decl
            if self.at("import"):
                decl = self._parse_import(start)
                decl.lazy = True
                if directives:
                    decl.directives = directives
                return decl
            if self.at("from"):
                decl = self._parse_from_import(start)
                decl.lazy = True
                if directives:
                    decl.directives = directives
                return decl
            target = self.current.text or "declaration"
            self.bag.add("E0802", self.current.span, target=target)
            self._sync_decl()
            return None
        decl: ast.Decl | None
        if self.at("fn"):
            decl = self._parse_fn(
                attrs, doc, exported, in_trait=False, start_span=start
            )
        elif self.at("struct"):
            decl = self._parse_struct(attrs, doc, exported, start)
        elif self.at("enum"):
            decl = self._parse_enum(attrs, doc, exported, start)
        elif self.at("trait"):
            decl = self._parse_trait(attrs, doc, exported, start)
        elif self.at("impl"):
            decl = self._parse_impl(attrs, doc, start)
        elif self.at("class"):
            decl = self._parse_class(attrs, doc, exported, start)
        elif self.at("team"):
            decl = self._parse_team(attrs, doc, exported, start)
        elif self.at("type") or self.at("newtype"):
            decl = self._parse_type_alias(attrs, doc, exported, start)
        elif self.at("import"):
            decl = self._parse_import(start)
        elif self.at("from"):
            decl = self._parse_from_import(start)
        elif self.at("let") or self.at("mut"):
            decl = self._parse_global(attrs, doc, exported, start, lazy=False)
        elif self.at("const") or self.at("static"):
            decl = self._parse_storage_decl(attrs, doc, exported, start)
        else:
            if not self.at("EOF"):
                self._error("E1002", self.current.span, found=self._found())
                self._sync_decl()
            return None
        if decl is not None and directives:
            # The AST has no dedicated directive field; keep them as a dynamic
            # attribute so later phases (E6 checking / cfg filtering) can use
            # them.  They are also emitted by `larkin dump-ast`.
            decl.directives = directives
        return decl

    def _parse_prefixes(
        self,
    ) -> tuple[list[ast.Attr], list[ast.Directive], bool]:
        attrs: list[ast.Attr] = []
        directives: list[ast.Directive] = []
        exported = False
        while True:
            if self.at("@"):
                attrs.append(self._parse_attr())
            elif self.at("#"):
                directives.append(self._parse_directive())
            elif self.at("export"):
                token = self.advance()
                if exported:
                    self._error("E1002", token.span, found="`export`")
                exported = True
            else:
                break
            # Attributes, directives and `export` may sit on their own line.
            self._skip_newlines()
        return attrs, directives, exported

    def _parse_attr(self) -> ast.Attr:
        at_token = self.advance()
        if not self.at("IDENT"):
            name = "@" + ("" if self.at("EOF") else self.current.text)
            self._error("E1013", self.current.span, name=name)
            return ast.Attr(
                "", [], {}, merge_spans(at_token.span, self.current.span) or at_token.span
            )
        name_token = self.advance()
        args: list[ast.Expr] = []
        named: dict[str, ast.Expr] = {}
        end_span = name_token.span
        if self.at("("):
            self.advance()
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                if self.at("IDENT") and self.peek_kind(1) == ":":
                    key = self.current.text
                    self.advance()
                    self.advance()
                    self._skip_newlines()
                    named[key] = self._parse_expr()
                else:
                    args.append(self._parse_expr())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
            close = self._expect(")", expected="`)`")
            end_span = close.span
        return ast.Attr(
            name_token.text,
            args,
            named,
            merge_spans(at_token.span, end_span) or at_token.span,
        )

    def _parse_directive(self) -> ast.Directive:
        hash_token = self.advance()
        if not self.at("IDENT"):
            self._error("E1014", self.current.span, name=self._found())
            return ast.Directive(
                "",
                {},
                merge_spans(hash_token.span, self.current.span) or hash_token.span,
            )
        name_token = self.advance()
        args: dict[str, ast.Expr] = {}
        end_span = name_token.span
        if self.at("("):
            self.advance()
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                if self.at("IDENT") and self.peek_kind(1) == ":":
                    key = self.current.text
                    self.advance()
                    self.advance()
                    self._skip_newlines()
                    args[key] = self._parse_expr()
                else:
                    self._error("E1014", self.current.span, name=name_token.text)
                    self._parse_expr()
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
            close = self._expect(")", expected="`)`")
            end_span = close.span
        return ast.Directive(
            name_token.text,
            args,
            merge_spans(hash_token.span, end_span) or hash_token.span,
        )

    # -- fn ------------------------------------------------------------
    def _parse_fn(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        *,
        in_trait: bool,
        start_span: Span,
    ) -> ast.FnDecl:
        if self.at("fn"):
            self.advance()
        else:
            self._error("E1001", self.current.span, expected="`fn`", found=self._found())
        # `export` is normally a reserved keyword, but it is accepted as a
        # function name so the standard library can declare
        # `export fn export(...)` (VirtualASM mirrors it as `vas::export`).
        # It remains a keyword everywhere else (variables, parameters, plain
        # calls, other declarations).
        if self.at("export"):
            name_token = self.advance()
        else:
            name_token = self._expect_ident("function name")
        type_params, bounds = self._parse_type_params_with_bounds()
        params = self._parse_params()
        # Allow a line break before `->` or the body.
        self._skip_newline_before("->", "{")
        ret: ast.TypeExpr | None = None
        if self.at("->"):
            self.advance()
            self._skip_newlines()
            ret = self._parse_type()
            self._skip_newline_before("{")
        if self.at("where"):
            bounds.extend(self._parse_where_clause())
        pre, post = self._parse_contract_clauses()
        body: ast.Block | None = None
        if self.at("{"):
            body = self._parse_block()
        elif not in_trait:
            self._error("E1011", self.current.span)
            self._sync(
                frozenset(
                    {"NEWLINE", ";", "}", "fn", "struct", "enum", "trait", "impl"}
                )
            )
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.FnDecl(
            self._ident_text(name_token),
            type_params,
            params,
            ret,
            body,
            attrs,
            doc,
            exported,
            span,
            bounds,
            pre,
            post,
        )

    def _parse_contract_clauses(self) -> tuple[list[ast.Expr], list[ast.Expr]]:
        """``pre { conds }`` / ``post { conds }`` before the function body."""
        pre: list[ast.Expr] = []
        post: list[ast.Expr] = []
        while self.current.kind == "IDENT" and self.current.text in ("pre", "post"):
            saved = self.index
            kind_token = self.advance()
            self._skip_newlines()
            if not self.at("{"):
                # Not a contract clause; let the caller report the body error.
                self.index = saved
                break
            clause = self._parse_block()
            target = pre if kind_token.text == "pre" else post
            for item in clause.items:
                if isinstance(item, ast.Expr):
                    target.append(item)
                else:
                    self._error("E3034", item.span)
            self._skip_newline_before("pre", "post", "{")
        return pre, post

    def _parse_type_params(self) -> list[str]:
        names, bounds = self._parse_type_params_with_bounds()
        # Trait bounds are function-only in 0.2.5-PreRelease1.
        for bound in bounds:
            self._error("E1012", bound.span)
        return names

    def _parse_type_params_with_bounds(
        self,
    ) -> tuple[list[str], list[ast.TypeBound]]:
        """``[T: Show + Eq, U]``; also used by structs/enums/impls (bounds
        are only meaningful on function declarations)."""
        if not self.at("["):
            return [], []
        open_token = self.advance()
        names: list[str] = []
        bounds: list[ast.TypeBound] = []
        seen: set[str] = set()
        bad = False
        while not self.at("]") and not self.at("EOF"):
            if self.at("IDENT"):
                token = self.advance()
                if token.text in seen:
                    self._error("E1012", token.span)
                    bad = True
                else:
                    seen.add(token.text)
                    names.append(token.text)
                if self.at(":"):
                    self.advance()
                    self._skip_newlines()
                    traits = [self._parse_type()]
                    while self.at("+"):
                        self.advance()
                        self._skip_newlines()
                        traits.append(self._parse_type())
                    bounds.append(
                        ast.TypeBound(
                            token.text,
                            traits,
                            merge_spans(token.span, traits[-1].span) or token.span,
                        )
                    )
            else:
                self._error("E1012", self.current.span)
                bad = True
                self._sync({",", "]"})
                if self.at(","):
                    self.advance()
                    continue
                break
            if self.at(","):
                self.advance()
                continue
            if self.at("]"):
                break
            self._error("E1012", self.current.span)
            bad = True
            self._sync({",", "]"})
            if self.at(","):
                self.advance()
                continue
            break
        close = self.current
        if self.at("]"):
            self.advance()
        else:
            self._error(
                "E1001", self.current.span, expected="`]`", found=self._found()
            )
        if not names and not bad:
            self._error(
                "E1012", merge_spans(open_token.span, close.span) or open_token.span
            )
        return names, bounds

    def _parse_where_clause(self) -> list[ast.TypeBound]:
        """``where T: Show + Eq, U::Output: Debug`` before the body."""
        self.advance()  # where
        self._skip_newlines()
        bounds: list[ast.TypeBound] = []
        while not self.at("{") and not self.at("EOF"):
            start = self.current.span
            name_token = self._expect_ident("bounds parameter")
            parts = [self._ident_text(name_token)]
            while self.at("::"):
                self.advance()
                parts.append(self._ident_text(self._expect_ident("bounds parameter")))
            if not self.at(":"):
                self._error("E1001", self.current.span, expected="`:`", found=self._found())
                break
            self.advance()
            self._skip_newlines()
            traits = [self._parse_type()]
            while self.at("+"):
                self.advance()
                self._skip_newlines()
                traits.append(self._parse_type())
            bounds.append(
                ast.TypeBound("::".join(parts), traits,
                              merge_spans(start, traits[-1].span) or start)
            )
            if self.at(","):
                self.advance()
                self._skip_newlines()
                continue
            break
        self._skip_newline_before("{")
        return bounds

    def _parse_params(self) -> list[ast.Param]:
        if not self.at("("):
            self._error("E1001", self.current.span, expected="`(`", found=self._found())
            return []
        self.advance()
        params: list[ast.Param] = []
        while not self.at(")") and not self.at("EOF"):
            start = self.current.span
            before = self.index
            name_token = self._expect_ident("parameter name")
            param_type: ast.TypeExpr | None = None
            if self.at(":"):
                self.advance()
                self._skip_newlines()
                param_type = self._parse_type()
            default: ast.Expr | None = None
            if self.at("="):
                self.advance()
                self._skip_newlines()
                default = self._parse_expr()
            span = merge_spans(start, self._prev_span()) or start
            params.append(
                ast.Param(self._ident_text(name_token), param_type, span, default)
            )
            if self.index == before:
                break
            if self.at(","):
                self.advance()
                continue
            break
        self._expect(")", expected="`)`")
        return params

    # -- struct / enum / trait / impl ---------------------------------
    def _parse_struct(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.StructDecl:
        self.advance()  # struct
        name_token = self._expect_ident("struct name")
        type_params = self._parse_type_params()
        fields = self._parse_decl_body(self._parse_field_decl)
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.StructDecl(
            self._ident_text(name_token), type_params, fields, attrs, doc, exported, span
        )

    def _parse_field_decl(self) -> ast.FieldDecl | None:
        start = self.current.span
        if not self.at("IDENT"):
            self._error("E1006", self.current.span, found=self._found())
            return None
        name_token = self.advance()
        self._expect(":", expected="`:`")
        field_type = self._parse_type()
        span = merge_spans(start, self._prev_span()) or start
        return ast.FieldDecl(name_token.text, field_type, span)

    def _parse_enum(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.EnumDecl:
        self.advance()  # enum
        name_token = self._expect_ident("enum name")
        type_params = self._parse_type_params()
        variants = self._parse_decl_body(self._parse_variant_decl)
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.EnumDecl(
            self._ident_text(name_token), type_params, variants, attrs, doc, exported, span
        )

    def _parse_variant_decl(self) -> ast.VariantDecl | None:
        start = self.current.span
        if not self.at("IDENT"):
            self._error("E1006", self.current.span, found=self._found())
            return None
        name_token = self.advance()
        payload: list[ast.TypeExpr] = []
        if self.at("("):
            self.advance()
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                payload.append(self._parse_type())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
            self._expect(")", expected="`)`")
        span = merge_spans(start, self._prev_span()) or start
        return ast.VariantDecl(name_token.text, payload, span)

    def _parse_trait(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.TraitDecl:
        self.advance()  # trait
        name_token = self._expect_ident("trait name")
        type_params = self._parse_type_params()
        methods = self._parse_decl_body(lambda: self._parse_method_item(in_trait=True))
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.TraitDecl(
            self._ident_text(name_token), type_params, methods, attrs, doc, exported, span
        )

    def _parse_impl(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        start_span: Span,
    ) -> ast.ImplDecl:
        self.advance()  # impl
        first_type = self._parse_type()
        trait: ast.TypeExpr | None = None
        impl_type = first_type
        if self.at("for"):
            self.advance()
            self._skip_newlines()
            trait = first_type
            impl_type = self._parse_type()
        methods = self._parse_decl_body(lambda: self._parse_method_item(in_trait=False))
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.ImplDecl(trait, impl_type, methods, attrs, doc, span)

    def _parse_method_item(self, *, in_trait: bool) -> ast.FnDecl | None:
        start = self.current.span
        attrs: list[ast.Attr] = []
        directives: list[ast.Directive] = []
        while self.at("@") or self.at("#"):
            if self.at("@"):
                attrs.append(self._parse_attr())
            else:
                directives.append(self._parse_directive())
            self._skip_newlines()
        if not self.at("fn"):
            self._error("E1002", self.current.span, found=self._found())
            return None
        method = self._parse_fn(
            attrs, None, False, in_trait=in_trait, start_span=start
        )
        if directives:
            method.directives = directives
        return method

    # -- module-level let / mut ---------------------------------------
    def _parse_global(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start: Span,
        *,
        lazy: bool,
    ) -> ast.GlobalDecl:
        keyword = self.advance()  # let / mut
        mutable = keyword.kind == "mut"
        self._skip_newlines()
        name_token = self._expect_ident("global name")
        type_expr: ast.TypeExpr | None = None
        if self.at(":"):
            self.advance()
            self._skip_newlines()
            type_expr = self._parse_type()
        if not self.at("="):
            self._error("E1001", self.current.span, expected="`=`", found=self._found())
            init: ast.Expr | None = None
        else:
            self.advance()
            self._skip_newlines()
            init = self._parse_expr()
        span = merge_spans(start, self._prev_span()) or start
        return ast.GlobalDecl(
            self._ident_text(name_token),
            mutable,
            type_expr,
            init,
            attrs,
            doc,
            exported,
            lazy,
            span,
        )

    # -- import --------------------------------------------------------
    def _parse_import(self, start_span: Span) -> ast.ImportDecl:
        self.advance()  # import
        if self.at("*"):
            self.advance()
            self._skip_newlines()
            self._expect("from", expected="`from`")
            self._skip_newlines()
            path = self._parse_path_segments()
            span = merge_spans(start_span, self._prev_span()) or start_span
            return ast.ImportDecl("all", path, None, None, span)
        if self.at("{"):
            names: list[ast.ImportName] = []
            self.advance()
            self._skip_newlines()
            while not self.at("}") and not self.at("EOF"):
                before = self.index
                name_token = self._expect_ident("imported name")
                alias: str | None = None
                if self.at("as"):
                    self.advance()
                    alias_token = self._expect_ident("import alias")
                    alias = self._ident_text(alias_token)
                names.append(
                    ast.ImportName(
                        self._ident_text(name_token),
                        alias,
                        merge_spans(start_span, self._prev_span()) or start_span,
                    )
                )
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    self._skip_newlines()
                    continue
                break
            self._expect("}", expected="`}`")
            self._skip_newlines()
            self._expect("from", expected="`from`")
            self._skip_newlines()
            path = self._parse_path_segments()
            span = merge_spans(start_span, self._prev_span()) or start_span
            return ast.ImportDecl("names", path, names, None, span)
        path = self._parse_path_segments()
        alias = None
        if self.at("as"):
            self.advance()
            alias_token = self._expect_ident("import alias")
            alias = self._ident_text(alias_token)
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.ImportDecl("path", path, None, alias, span)

    def _parse_from_import(self, start_span: Span) -> ast.ImportDecl:
        self.advance()  # from
        self._skip_newlines()
        path = self._parse_path_segments()
        self._skip_newlines()
        self._expect("import", expected="`import`")
        self._skip_newlines()
        names: list[ast.ImportName] = []
        while not self.at("EOF") and not self.at("NEWLINE"):
            before = self.index
            name_token = self._expect_ident("imported name")
            alias: str | None = None
            if self.at("as"):
                self.advance()
                alias_token = self._expect_ident("import alias")
                alias = self._ident_text(alias_token)
            names.append(
                ast.ImportName(
                    self._ident_text(name_token),
                    alias,
                    merge_spans(name_token.span, self._prev_span()) or name_token.span,
                )
            )
            if self.index == before:
                break
            if self.at(","):
                self.advance()
                self._skip_newlines()
                continue
            break
        if not names:
            self._error("E1006", self.current.span, found=self._found())
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.ImportDecl("from", path, names, None, span)

    def _parse_path_segments(self) -> list[str]:
        segments: list[str] = []
        token = self.current
        if token.kind == "IDENT":
            self.advance()
            segments.append(token.text)
        else:
            self._error("E1006", token.span, found=self._found())
            if token.kind not in ("EOF", "NEWLINE", ";"):
                self.advance()
            return segments
        while self.at("::") or self.at("."):
            self.advance()
            next_token = self.current
            if next_token.kind == "IDENT":
                self.advance()
                segments.append(next_token.text)
            else:
                self._error("E1006", next_token.span, found=self._found())
                break
        return segments

    # -- shared braced body -------------------------------------------
    def _parse_decl_body(
        self, item_parser: Callable[[], ast.Node | None]
    ) -> list[ast.Node]:
        open_token = self.current
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return []
        self.advance()
        items, _close = self._parse_braced_list(item_parser, open_token)
        return items

    def _parse_braced_list(
        self,
        item_parser: Callable[[], ast.Node | None],
        open_token: Token,
    ) -> tuple[list[ast.Node], Token | None]:
        items: list[ast.Node] = []
        while True:
            self._skip_newlines()
            if self.at("DOC_COMMENT") or self.at("COMMENT"):
                self.advance()
                continue
            if self.at("}"):
                close = self.advance()
                return items, close
            if self.at("EOF"):
                self._error("E1007", open_token.span, ch="{")
                return items, None
            before = self.index
            item = item_parser()
            if item is not None:
                items.append(item)
            if self.index == before:
                # The item parser could not make progress; force one token.
                self.advance()
                continue
            if self.at(","):
                self.advance()
                continue
            if self.at("}"):
                continue
            if self.at("NEWLINE"):
                continue
            if self.at("EOF"):
                self._error("E1007", open_token.span, ch="{")
                return items, None
            self._error(
                "E1001",
                self.current.span,
                expected="`,` or `}`",
                found=self._found(),
            )
            self._sync({"NEWLINE", ",", "}"})
            if self.at(","):
                self.advance()

    # ------------------------------------------------------------------
    # Statements and blocks
    # ------------------------------------------------------------------
    def _parse_block(self) -> ast.Block:
        open_token = self.current
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return ast.Block([], self.current.span)
        self.advance()
        start_span = open_token.span
        items: list[ast.Node] = []
        self._skip_newlines()
        while True:
            if self.at("}"):
                close = self.advance()
                return ast.Block(
                    items, merge_spans(start_span, close.span) or start_span
                )
            if self.at("EOF"):
                self._error("E1007", start_span, ch="{")
                return ast.Block(items, start_span)
            if self.at("NEWLINE") or self.at(";"):
                self.advance()
                self._skip_newlines()
                continue
            if self.at("DOC_COMMENT") or self.at("COMMENT"):
                self.advance()
                continue
            before = self.index
            item = self._parse_statement()
            items.append(item)
            if self.index == before:
                self._error("E1002", self.current.span, found=self._found())
                self._sync({"NEWLINE", ";", "}", "let", "mut"})
                continue
            if self.at(";"):
                self.advance()
                self._skip_newlines()
                continue
            if self.at("NEWLINE"):
                self._skip_newlines()
                continue
            if self.at("}") or self.at("EOF"):
                continue
            self._error("E1009", self.current.span)
            self._sync({"NEWLINE", ";", "}", "let", "mut"})

    def _parse_statement(self) -> ast.Node:
        if self.at("["):
            expanded = self._try_parse_conditional_expansion()
            if expanded is not None:
                return expanded
        if self.at("contract_assert"):
            return self._parse_contract_assert()
        if self.at("guard"):
            return self._parse_guard()
        if self.at("defer"):
            return self._parse_defer()
        if self.at("let"):
            return self._parse_let(leading_mut=False)
        if self.at("mut"):
            return self._parse_let(leading_mut=True)
        if self.at("else"):
            token = self.advance()
            self._error("E1016", token.span)
            if self.at("{"):
                return self._parse_block()
            return ast.NilLit(token.span)
        saved = self._no_struct_lit
        self._no_struct_lit = 0
        try:
            return self._parse_expr()
        finally:
            self._no_struct_lit = saved

    # -- v0.2.5-PreRelease2: conditional expansion / contract assertions --
    def _try_parse_conditional_expansion(self) -> ast.IfExpr | None:
        """``[condition] statement`` -> ``if condition { statement }``.

        ``condition`` uses the exact same grammar as an ``if`` condition.
        Speculative: on any ambiguity with the existing ``[ ]`` meanings
        (indexing, slicing, literals, generic arguments, typed empty arrays)
        the parser rewinds and the ordinary expression parser takes over.
        """
        saved = self.index
        saved_diags = len(self.bag.diagnostics)
        start = self.current

        def rewind() -> None:
            self.index = saved
            del self.bag.diagnostics[saved_diags:]

        try:
            self.advance()  # '['
            self._skip_newlines()
            cond = self._parse_condition()
            if not self.at("]"):
                rewind()
                return None
            self.advance()  # ']'
            self._skip_newlines()
            nxt = self.current
            if not (
                self._can_start_expr(nxt.kind)
                or nxt.kind in ("let", "mut", "guard", "defer", "switch", "{")
            ) or nxt.kind in ("(", "[", "+", "-", "*", "/", "=", "==", "!=",
                              "<", ">", "<=", ">=", ".", "::", "?", ":", ",",
                              "and", "or", "not", "is", "as", "in", "else"):
                rewind()
                return None
            if self.at("{"):
                body = self._parse_block()
            else:
                stmt = self._parse_statement()
                body = ast.Block([stmt], merge_spans(nxt.span, stmt.span) or nxt.span)
            span = merge_spans(start.span, body.span) or start.span
            return ast.IfExpr(cond, body, None, span)
        except Exception:  # pragma: no cover - speculative parse safety net
            rewind()
            return None

    def _parse_contract_assert(self) -> ast.ContractAssert:
        start = self.advance()  # contract_assert
        self._skip_newlines()
        cond = self._parse_expr()
        span = merge_spans(start.span, cond.span) or start.span
        return ast.ContractAssert(cond, "contract_assert", span)

    def _parse_let(self, *, leading_mut: bool) -> ast.Node:
        start_token = self.current
        mutable = False
        if leading_mut:
            self.advance()
            mutable = True
        else:
            self.advance()  # let
            if self.at("mut"):
                self.advance()
                mutable = True
        self._skip_newlines()
        pattern = self._parse_binding_target()
        declared_type: ast.TypeExpr | None = None
        if self.at(":"):
            self.advance()
            self._skip_newlines()
            declared_type = self._parse_type()
        init: ast.Expr | None = None
        if self.at("="):
            self.advance()
            self._skip_newlines()
            init = self._parse_expr()
        else:
            self._error(
                "E1001", self.current.span, expected="`=`", found=self._found()
            )
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        if isinstance(pattern, ast.BindingPat):
            return ast.LetStmt(
                pattern.name, declared_type, init, mutable, span
            )
        return ast.DestructureStmt(pattern, declared_type, init, mutable, span)

    # -- destructuring patterns (v0.2.3) --------------------------------
    def _looks_like_struct_pattern(self) -> bool:
        """True when the upcoming tokens are ``Name {`` or ``a::Name {``."""
        index = self.index
        tokens = self.tokens
        if index >= len(tokens) or tokens[index].kind != "IDENT":
            return False
        index += 1
        while (
            index + 1 < len(tokens)
            and tokens[index].kind == "::"
            and tokens[index + 1].kind == "IDENT"
        ):
            index += 2
        return index < len(tokens) and tokens[index].kind == "{"

    def _parse_binding_target(self) -> ast.Pattern:
        """Parse one binding target: name, ``_``, tuple or struct pattern."""
        token = self.current
        if token.kind == "(":
            return self._parse_tuple_destructure()
        if self._looks_like_struct_pattern():
            return self._parse_struct_destructure()
        if token.kind == "IDENT":
            self.advance()
            return ast.BindingPat(self._ident_text(token), token.span)
        self._error(
            "E1001",
            token.span,
            expected="variable name or destructuring pattern",
            found=self._found(),
        )
        if token.kind not in ("EOF", "NEWLINE", ";", "}", ")", "]", ","):
            self.advance()
        return ast.BindingPat("", token.span)

    def _parse_tuple_destructure(self) -> ast.TuplePat:
        open_token = self.advance()  # (
        items: list[ast.Pattern] = []
        self._skip_newlines()
        while not self.at(")") and not self.at("EOF"):
            items.append(self._parse_binding_target())
            self._skip_newlines()
            if self.at(","):
                self.advance()
                self._skip_newlines()
                continue
            break
        close = self._expect(")", expected="`)`")
        span = merge_spans(open_token.span, close.span) or open_token.span
        if not items:
            self._error("E1003", span, found="`)`")
        return ast.TuplePat(items, span)

    def _parse_struct_destructure(self) -> ast.StructPat:
        start = self.current.span
        parts: list[str] = []
        first = self._expect_ident("type name")
        parts.append(self._ident_text(first))
        while self.at("::"):
            self.advance()
            nxt = self._expect_ident("type name")
            parts.append(self._ident_text(nxt))
        type_name = "::".join(parts)
        open_token = self._expect("{", expected="`{`")
        fields: list[ast.StructPatField] = []
        while True:
            self._skip_newlines()
            if self.at("}"):
                close = self.advance()
                break
            if self.at("EOF"):
                self._error("E1007", open_token.span, ch="{")
                close = open_token
                break
            if self.at(",") or self.at(";"):
                self.advance()
                continue
            before = self.index
            field_token = self._expect_ident("field name")
            field_name = self._ident_text(field_token)
            self._skip_newlines()
            if self.at(":"):
                self.advance()
                self._skip_newlines()
                sub = self._parse_binding_target()
            else:
                sub = ast.BindingPat(field_name, field_token.span)
            fields.append(
                ast.StructPatField(
                    field_name,
                    sub,
                    merge_spans(field_token.span, self._prev_span())
                    or field_token.span,
                )
            )
            self._skip_newlines()
            if self.at(","):
                self.advance()
                continue
            if not self.at("}"):
                if self.index == before:
                    self.advance()
                if not self.at("}") and not self.at("EOF"):
                    self._error(
                        "E1001",
                        self.current.span,
                        expected="`,` or `}`",
                        found=self._found(),
                    )
                    self._sync({"NEWLINE", ",", "}"})
        span = merge_spans(start, close.span) or start
        return ast.StructPat(type_name, fields, span)

    def _parse_guard(self) -> ast.GuardStmt:
        start_token = self.advance()  # guard
        cond = self._parse_condition()
        self._skip_newline_before("else")
        else_block: ast.Block
        if self.at("else"):
            self.advance()
            self._skip_newlines()
            else_block = self._parse_block()
        else:
            self._error(
                "E1001",
                self.current.span,
                expected="`else`",
                found=self._found(),
            )
            else_block = ast.Block([], self.current.span)
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.GuardStmt(cond, else_block, span)

    def _parse_defer(self) -> ast.DeferStmt:
        start_token = self.advance()  # defer
        self._skip_newlines()
        if self.at("{"):
            body = self._parse_block()
        else:
            expr = self._parse_expr()
            body = ast.Block([expr], expr.span)
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.DeferStmt(body, span)

    # ------------------------------------------------------------------
    # Expressions
    # ------------------------------------------------------------------
    def _parse_expr(self) -> ast.Expr:
        return self._parse_assign()

    def _parse_assign(self) -> ast.Expr:
        left = self._parse_range()
        if self.kind in _ASSIGN_OPS:
            op_token = self.advance()
            self._skip_newlines()
            right = self._parse_assign()
            if not isinstance(left, (ast.Var, ast.Index, ast.FieldAccess)) and not (
                isinstance(left, ast.Unary) and left.op == "*"
            ):
                self._error("E1010", left.span)
            return ast.Assign(
                left, op_token.kind, right, merge_spans(left.span, right.span) or left.span
            )
        return left

    def _parse_range(self) -> ast.Expr:
        low = self._parse_binary(0)
        if self.at(".."):
            self.advance()
            self._skip_newlines()
            if self._can_start_expr(self.kind):
                high = self._parse_binary(0)
            else:
                self._error("E1003", self.current.span, found=self._found())
                high = ast.NilLit(self.current.span)
            return ast.RangeExpr(
                low, high, merge_spans(low.span, high.span) or low.span
            )
        return low

    def _parse_is(self, level: int) -> ast.Expr:
        expr = self._parse_binary(level)
        while True:
            negated = False
            if self.at("is"):
                self.advance()
                if self.at("not"):
                    self.advance()
                    negated = True
            elif self.at("not") and self.tokens[self.index + 1].kind == "is":
                self.advance()  # not
                self.advance()  # is
                negated = True
            else:
                break
            self._skip_newlines()
            target = self._parse_type()
            expr = ast.TypeTest(
                expr,
                target,
                negated,
                merge_spans(expr.span, target.span) or expr.span,
            )
        return expr

    def _parse_binary(self, level: int) -> ast.Expr:
        if level >= len(_BINARY_LEVELS):
            return self._parse_cast()
        if level == _IS_LEVEL:
            return self._parse_is(level + 1)
        ops = _BINARY_LEVELS[level]
        left = self._parse_binary(level + 1)
        while self.kind in ops:
            op_token = self.advance()
            self._skip_newlines()
            right = self._parse_binary(level + 1)
            left = ast.Binary(
                op_token.kind,
                left,
                right,
                merge_spans(left.span, right.span) or left.span,
            )
        return left

    def _parse_cast(self) -> ast.Expr:
        expr = self._parse_unary()
        while self.at("as") and not self._no_as_cast:
            self.advance()
            safe = False
            if self.at("?"):
                safe = True
                self.advance()
            self._skip_newlines()
            target = self._parse_type()
            expr = ast.Cast(
                expr,
                target,
                merge_spans(expr.span, target.span) or expr.span,
                safe,
            )
        return expr

    def _parse_unary(self) -> ast.Expr:
        if self.at("++") or self.at("--"):
            op_token = self.advance()
            op = "+" if op_token.kind == "++" else "-"
            operand = self._parse_unary()
            if not isinstance(operand, (ast.Var, ast.Index, ast.FieldAccess)):
                self._error("E3033", op_token.span, found=self._found())
            span = merge_spans(op_token.span, operand.span) or op_token.span
            one = ast.IntLit(1, op_token.span)
            value = ast.Binary(op, copy.deepcopy(operand), one, span)
            return ast.Assign(operand, "=", value, span)
        if self.at("await"):
            token = self.advance()
            operand = self._parse_unary()
            return ast.AwaitExpr(
                operand, merge_spans(token.span, operand.span) or token.span
            )
        if self.at("async"):
            token = self.advance()
            operand = self._parse_unary()
            if not isinstance(operand, ast.Call):
                self._error("E1002", token.span,
                            found="`async` without a function call")
            return ast.AsyncExpr(
                operand, merge_spans(token.span, operand.span) or token.span
            )
        if self.kind in ("-", "!", "~", "&", "*", "not"):
            op_token = self.advance()
            op = op_token.kind
            if op == "&" and self.at("mut"):
                self.advance()  # `&mut x` — a mutable borrow
                op = "&mut"
            operand = self._parse_unary()
            return ast.Unary(
                op,
                operand,
                merge_spans(op_token.span, operand.span) or op_token.span,
            )
        if self.at("**"):
            # Two adjacent `*` prefix operators tokenize as one `**`.
            op_token = self.advance()
            operand = self._parse_unary()
            span = merge_spans(op_token.span, operand.span) or op_token.span
            inner = ast.Unary("*", operand, span)
            return ast.Unary("*", inner, span)
        return self._parse_power()

    def _parse_power(self) -> ast.Expr:
        left = self._parse_postfix()
        if self.at("**"):
            self.advance()
            self._skip_newlines()
            right = self._parse_unary()
            return ast.Binary(
                "**", left, right, merge_spans(left.span, right.span) or left.span
            )
        return left

    def _parse_postfix(self) -> ast.Expr:
        expr = self._parse_primary()
        while True:
            if self.at("("):
                args = self._parse_call_args()
                # A generic path stores its type arguments dynamically; move
                # them onto the call node.
                type_args = (
                    getattr(expr, "type_args", None)
                    if isinstance(expr, (ast.Var, ast.Path, ast.FieldAccess))
                    else None
                )
                expr = ast.Call(
                    expr,
                    args,
                    type_args,
                    merge_spans(expr.span, self._prev_span()) or expr.span,
                )
            elif self.at("["):
                expr = self._parse_index_or_slice(expr)
            elif self.at("."):
                self.advance()
                self._skip_newlines()
                if self.kind == "INT":
                    index_token = self.advance()
                    field_name = str(
                        index_token.value
                        if isinstance(index_token.value, int)
                        else 0
                    )
                    field_span = index_token.span
                else:
                    name_token = self._expect_ident("field or method name")
                    field_name = self._ident_text(name_token)
                    field_span = name_token.span
                field = ast.FieldAccess(
                    expr,
                    field_name,
                    merge_spans(expr.span, field_span) or expr.span,
                )
                if self.at("["):
                    spec = self._try_generic_type_args()
                    if spec is not None:
                        type_args, close_index = spec
                        if self.tokens[close_index + 1].kind == "(":
                            self.index = close_index + 1
                            # Moved onto the Call node by the postfix loop.
                            field.type_args = type_args
                expr = field
            elif self.at("!"):
                token = self.advance()
                expr = ast.Unwrap(
                    expr, merge_spans(expr.span, token.span) or expr.span
                )
            elif (
                self.at("{")
                and self._no_struct_lit == 0
                and isinstance(expr, (ast.Var, ast.Path))
            ):
                type_expr = self._expr_to_type_name(expr)
                expr, _close = self._parse_struct_lit(type_expr)
            else:
                break
        return expr

    def _parse_lambda(self) -> ast.LambdaExpr:
        """``fn(params) -> Ret { body }`` in expression position."""
        start = self.current.span
        self.advance()  # fn
        params = self._parse_params()
        self._skip_newline_before("->", "{")
        ret: ast.TypeExpr | None = None
        if self.at("->"):
            self.advance()
            self._skip_newlines()
            ret = self._parse_type()
            self._skip_newline_before("{")
        if not self.at("{"):
            self._error("E1011", self.current.span)
            body = ast.Block([], self.current.span)
        else:
            body = self._parse_block()
        span = merge_spans(start, self._prev_span()) or start
        return ast.LambdaExpr(params, ret, body, span)

    def _parse_call_args(self) -> list[ast.Expr]:
        self.advance()  # (
        args: list[ast.Expr] = []
        saved = self._no_struct_lit
        self._no_struct_lit = 0
        try:
            self._skip_newlines()
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                args.append(self._parse_expr())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    self._skip_newlines()
                    continue
                break
        finally:
            self._no_struct_lit = saved
        self._expect(")", expected="`)`")
        return args

    def _parse_index_or_slice(self, obj: ast.Expr) -> ast.Expr:
        self.advance()  # [
        start: ast.Expr | None = None
        if not self.at("..") and not self.at("]"):
            start = self._parse_binary(0)
        if self.at(".."):
            self.advance()
            end: ast.Expr | None = None
            if not self.at("]"):
                end = self._parse_binary(0)
            close = self._expect("]", expected="`]`")
            return ast.Slice(
                obj, start, end, merge_spans(obj.span, close.span) or obj.span
            )
        close = self._expect("]", expected="`]`")
        if start is None:
            self._error("E1003", close.span, found="`]`")
            start = ast.NilLit(close.span)
        return ast.Index(obj, start, merge_spans(obj.span, close.span) or obj.span)

    # -- primary expressions -------------------------------------------
    def _parse_primary(self) -> ast.Expr:
        token = self.current
        if token.kind == "INT":
            self.advance()
            value = token.value if isinstance(token.value, int) else 0
            return ast.IntLit(value, token.span)
        if token.kind == "LONG":
            self.advance()
            value = token.value if isinstance(token.value, int) else 0
            return ast.LongLit(value, token.span)
        if token.kind == "FLOAT":
            self.advance()
            value = token.value if isinstance(token.value, float) else 0.0
            return ast.FloatLit(value, token.span)
        if token.kind == "STR":
            self.advance()
            value = token.value if isinstance(token.value, str) else ""
            return ast.StrLit(value, token.span)
        if token.kind == "CHAR":
            self.advance()
            value = token.value if isinstance(token.value, int) else 0
            return ast.CharLit(value, token.span)
        if token.kind == "true" or token.kind == "false":
            self.advance()
            return ast.BoolLit(token.kind == "true", token.span)
        if token.kind == "nil":
            self.advance()
            return ast.NilLit(token.span)
        if token.kind == "(":
            return self._parse_paren_expr()
        if token.kind == "[":
            typed_empty = self._try_parse_array_new()
            if typed_empty is not None:
                return typed_empty
            return self._parse_array_lit()
        if token.kind == "$":
            return self._parse_interpolated_str()
        if token.kind == "{":
            return self._parse_block()
        if token.kind == "if":
            return self._parse_if()
        if token.kind == "while":
            return self._parse_while()
        if token.kind == "for":
            return self._parse_for()
        if token.kind == "loop":
            return self._parse_loop()
        if token.kind == "do":
            return self._parse_do_while()
        if token.kind == "match":
            return self._parse_match()
        if token.kind == "switch":
            return self._parse_switch()
        if token.kind == "try":
            return self._parse_try()
        if token.kind == "raise":
            return self._parse_raise()
        if token.kind == "with":
            return self._parse_with()
        if token.kind == "believe":
            return self._parse_believe()
        if token.kind == "together":
            return self._parse_together()
        if token.kind == "share":
            return self._parse_share_expr()
        if token.kind == "super":
            self.advance()
            return ast.SuperExpr(token.span)
        if token.kind == "return":
            return self._parse_return()
        if token.kind == "move":
            move_token = self.advance()
            operand = self._parse_unary()
            return ast.MoveExpr(
                operand,
                merge_spans(move_token.span, operand.span) or move_token.span,
            )
        if token.kind == "fn":
            return self._parse_lambda()
        if token.kind == "break":
            self.advance()
            return ast.BreakExpr(token.span)
        if token.kind == "continue":
            self.advance()
            return ast.ContinueExpr(token.span)
        if token.kind == "IDENT":
            return self._parse_ident_primary()
        if token.kind == "export":
            # `export` only names a function declaration (handled by the
            # declaration parser) or a path segment after `::`; in expression
            # position it is still a reserved keyword, so `export(...)` is not
            # a valid plain call.
            self._error("E1015", token.span, name=token.text)
            self.advance()
            return ast.NilLit(token.span)
        if token.kind in ("EOF", "NEWLINE", "}", "]", ")", ";", ",", "=>"):
            self._error("E1003", token.span, found=self._found())
            return ast.NilLit(token.span)
        # Type keywords and declaration keywords cannot start an expression, but
        # consume them so the caller always makes progress.
        self._error("E1003", token.span, found=self._found())
        self.advance()
        return ast.NilLit(token.span)

    # -- v0.2.5-PreRelease1 syntax -------------------------------------
    def _parse_storage_decl(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start: Span,
    ) -> ast.GlobalDecl:
        """``const NAME: T = literal`` / ``static [mut] NAME: T = expr``."""
        keyword = self.advance()
        kind = keyword.kind
        mutable = False
        if kind == "static" and self.at("mut"):
            self.advance()
            mutable = True
        self._skip_newlines()
        name_token = self._expect_ident("storage name")
        type_expr: ast.TypeExpr | None = None
        if self.at(":"):
            self.advance()
            self._skip_newlines()
            type_expr = self._parse_type()
        if not self.at("="):
            self._error("E1001", self.current.span, expected="`=`", found=self._found())
            init: ast.Expr | None = None
        else:
            self.advance()
            self._skip_newlines()
            init = self._parse_expr()
        span = merge_spans(start, self._prev_span()) or start
        return ast.GlobalDecl(
            self._ident_text(name_token), mutable, type_expr, init,
            attrs, doc, exported, False, span, storage=kind,
        )

    def _parse_switch(self) -> ast.MatchExpr:
        """``switch subject { case v: body ... default: body }`` desugars to
        an ordinary ``match`` so the checker, codegen and formatter need no
        new node kinds."""
        start = self.advance()  # switch
        subject = self._parse_condition()
        if not self.at("{"):
            self._error("E1001", self.current.span, expected="`{`", found=self._found())
            span = merge_spans(start.span, self._prev_span()) or start.span
            return ast.MatchExpr(subject, [], span)
        self.advance()
        self._skip_newlines()
        arms: list[ast.MatchArm] = []
        while not self.at("}") and not self.at("EOF"):
            before = self.index
            if self.at("case"):
                self.advance()
                self._skip_newlines()
                patterns = [self._parse_pattern()]
                while self.at(","):
                    self.advance()
                    self._skip_newlines()
                    patterns.append(self._parse_pattern())
                if self.at(":") or self.at("=>"):
                    self.advance()
                elif not self.at("{"):
                    self._error("E1001", self.current.span, expected="`:`", found=self._found())
                self._skip_newlines()
                body = self._parse_expr()
                for pattern in patterns:
                    arms.append(
                        ast.MatchArm(
                            pattern, None, body,
                            merge_spans(pattern.span, body.span) or pattern.span,
                        )
                    )
            elif self.at("default"):
                token = self.advance()
                if self.at(":") or self.at("=>"):
                    self.advance()
                self._skip_newlines()
                body = self._parse_expr()
                arms.append(
                    ast.MatchArm(
                        ast.WildcardPat(token.span), None, body,
                        merge_spans(token.span, body.span) or token.span,
                    )
                )
            else:
                self._error("E1002", self.current.span, found=self._found())
                self._sync({"NEWLINE", ";", "}", "case", "default"})
            if self.at(";") or self.at("NEWLINE"):
                self._skip_newlines()
            if self.index == before:
                self.advance()
        close = self.current
        if self.at("}"):
            self.advance()
        else:
            self._error("E1007", start.span, ch="{")
        span = merge_spans(start.span, close.span) or start.span
        return ast.MatchExpr(subject, arms, span)

    def _parse_interpolated_str(self) -> ast.Expr:
        """``$"text {expr} text"`` -> ``"text " + str(expr) + " text"``."""
        dollar = self.advance()  # $
        if not self.at("STR"):
            self._error("E1001", self.current.span, expected="string literal", found=self._found())
            return ast.NilLit(dollar.span)
        token = self.advance()
        span = merge_spans(dollar.span, token.span) or dollar.span
        text = token.value if isinstance(token.value, str) else ""
        chunks: list[tuple[str, str]] = []  # ("lit" | "expr", content)
        pos = 0
        while pos < len(text):
            opening = text.find("{", pos)
            if opening < 0:
                chunks.append(("lit", text[pos:]))
                break
            if opening > pos:
                chunks.append(("lit", text[pos:opening]))
            depth = 1
            end = opening + 1
            while end < len(text) and depth:
                if text[end] == "{":
                    depth += 1
                elif text[end] == "}":
                    depth -= 1
                end += 1
            if depth:
                self._error("E1007", span, ch="{")
                break
            chunks.append(("expr", text[opening + 1:end - 1]))
            pos = end
        result: ast.Expr | None = None
        for kind, content in chunks:
            part: ast.Expr
            if kind == "lit":
                if not content:
                    continue
                part = ast.StrLit(content, span)
            else:
                if not content.strip():
                    self._error("E1003", span, found=self._found())
                    continue
                sub_bag = DiagnosticBag()
                tokens = tokenize(content, self.file, sub_bag)
                sub = Parser(tokens, self.file, self.module_path, sub_bag)
                inner = sub._parse_expr()
                for diagnostic in sub_bag.diagnostics:
                    self.bag.diagnostics.append(diagnostic)
                part = ast.Call(ast.Var("str", span), [inner], None, span)
            result = part if result is None else ast.Binary("+", result, part, span)
        return result if result is not None else ast.StrLit("", span)

    def _try_parse_array_new(self) -> ast.ArrayLit | None:
        """``[Int]()`` -> an empty array literal with a known element type.

        Speculative: on failure the index is restored and no diagnostics are
        emitted, so ordinary ``[expr, ...]`` literals are unaffected.
        """
        saved = self.index
        saved_bag = self.bag
        sub_bag = DiagnosticBag()
        self.bag = sub_bag
        try:
            self.advance()  # [
            element = self._parse_type()
            if not self.at("]"):
                raise ValueError("not an array type")
            self.advance()
            if not self.at("("):
                raise ValueError("missing call")
            self.advance()
            if not self.at(")"):
                raise ValueError("arguments are not supported")
            close = self.advance()
            if sub_bag.diagnostics:
                raise ValueError("diagnostics in speculative parse")
            span = merge_spans(self.tokens[saved].span, close.span) or close.span
            node = ast.ArrayLit([], span)
            node.element_type = element  # type: ignore[attr-defined]
            node.typed_empty = True  # type: ignore[attr-defined]
            return node
        except (ValueError, IndexError):
            self.index = saved
            return None
        finally:
            self.bag = saved_bag

    def _parse_paren_expr(self) -> ast.Expr:
        open_token = self.advance()  # (
        saved = self._no_struct_lit
        self._no_struct_lit = 0
        try:
            if self.at(")"):
                close = self.advance()
                return ast.TupleLit(
                    [], merge_spans(open_token.span, close.span) or open_token.span
                )
            first = self._parse_expr()
            if self.at(","):
                items: list[ast.Expr] = [first]
                while self.at(","):
                    self.advance()
                    if self.at(")"):
                        break
                    items.append(self._parse_expr())
                close = self._expect(")", expected="`)`")
                return ast.TupleLit(
                    items, merge_spans(open_token.span, close.span) or open_token.span
                )
            self._expect(")", expected="`)`")
            return first
        finally:
            self._no_struct_lit = saved

    def _parse_array_lit(self) -> ast.ArrayLit:
        open_token = self.advance()  # [
        items: list[ast.Expr] = []
        saved = self._no_struct_lit
        self._no_struct_lit = 0
        try:
            while not self.at("]") and not self.at("EOF"):
                before = self.index
                items.append(self._parse_expr())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
        finally:
            self._no_struct_lit = saved
        close = self._expect("]", expected="`]`")
        return ast.ArrayLit(
            items, merge_spans(open_token.span, close.span) or open_token.span
        )

    def _parse_turbofish_args(self) -> list[ast.TypeExpr]:
        """Parse ``T, U`` after ``::<`` until the next non-type token."""
        args: list[ast.TypeExpr] = []
        while True:
            args.append(self._parse_type())
            if self.at(","):
                self.advance()
                self._skip_newlines()
                continue
            break
        return args

    def _parse_ident_primary(self) -> ast.Expr:
        token = self.advance()
        segments = [token.text]
        while self.at("::"):
            if (self.index + 1 < len(self.tokens)
                    and self.tokens[self.index + 1].kind == "<"):
                break  # `::<...>` turbofish, handled below
            self.advance()
            next_token = self.current
            # `export` is allowed after `::` (e.g. `vas::export(...)`), see
            # `_is_path_segment`; every other keyword is still rejected.
            if self._is_path_segment(next_token):
                self.advance()
                segments.append(next_token.text)
            else:
                self._error("E1006", next_token.span, found=self._found())
                break
        base: ast.Expr
        if len(segments) == 1:
            base = ast.Var(segments[0], token.span)
        else:
            base = ast.Path(
                segments, merge_spans(token.span, self._prev_span()) or token.span
            )
        if self.at("::") and self.tokens[self.index + 1].kind == "<":
            # Explicit type arguments for a generic function value: `id::<Int>`.
            # Unambiguous with index expressions (unlike a standalone `[T]`).
            self.advance()  # ::
            self.advance()  # <
            self._skip_newlines()
            base.type_args = self._parse_turbofish_args()
            self._skip_newlines()
            self._expect(">", expected="`>`")
            return base
        if self.at("["):
            spec = self._try_generic_type_args()
            if spec is not None:
                type_args, close_index = spec
                after_kind = self.tokens[close_index + 1].kind
                # In the head expression of if/while/for/match a following `{`
                # is the body, not a struct literal, so an ambiguous
                # `name[Type] {` stays an index expression there.
                if after_kind == "{" and self._no_struct_lit > 0:
                    spec = None
                else:
                    self.index = close_index + 1
                    if after_kind == "(":
                        args = self._parse_call_args()
                        return ast.Call(
                            base,
                            args,
                            type_args,
                            merge_spans(base.span, self._prev_span()) or base.span,
                        )
                    if after_kind == "{":
                        type_expr = self._expr_to_type_name(base, type_args)
                        struct, _close = self._parse_struct_lit(type_expr)
                        return struct
                    if after_kind == "::":
                        path_segments = (
                            list(base.segments)
                            if isinstance(base, ast.Path)
                            else [base.name]
                        )
                        while self.at("::"):
                            self.advance()
                            next_token = self.current
                            if self._is_path_segment(next_token):
                                self.advance()
                                path_segments.append(next_token.text)
                            else:
                                self._error(
                                    "E1006", next_token.span, found=self._found()
                                )
                                break
                        path = ast.Path(
                            path_segments,
                            merge_spans(base.span, self._prev_span()) or base.span,
                        )
                        # The AST `Path` node has no type-argument field; keep
                        # them as a dynamic attribute so the checker can report
                        # a clean error / resolve them.
                        path.type_args = type_args
                        return path
        return base

    def _expr_to_type_name(
        self, expr: ast.Expr, type_args: list[ast.TypeExpr] | None = None
    ) -> ast.TypeName:
        if isinstance(expr, ast.Path):
            name = expr.segments[-1]
            qualifier = list(expr.segments[:-1])
        elif isinstance(expr, ast.Var):
            name = expr.name
            qualifier = []
        else:  # pragma: no cover - callers only pass Var/Path
            name = ""
            qualifier = []
        if type_args is None:
            type_args = getattr(expr, "type_args", None) or []
        return ast.TypeName(name, list(type_args), qualifier, expr.span)

    def _parse_struct_lit(
        self, type_expr: ast.TypeExpr
    ) -> tuple[ast.StructLit, Token | None]:
        open_token = self.current
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return ast.StructLit(type_expr, [], type_expr.span), None
        self.advance()
        fields, close = self._parse_braced_list(self._parse_field_init, open_token)
        span = merge_spans(type_expr.span, self._prev_span()) or type_expr.span
        return ast.StructLit(type_expr, fields, span), close

    def _parse_field_init(self) -> ast.FieldInit | None:
        start = self.current.span
        if not self.at("IDENT"):
            self._error("E1006", self.current.span, found=self._found())
            return None
        name_token = self.advance()
        if self.at(":"):
            self.advance()
            self._skip_newlines()
            value = self._parse_expr()
        else:
            value = ast.Var(name_token.text, name_token.span)
        span = merge_spans(start, self._prev_span()) or start
        return ast.FieldInit(name_token.text, value, span)

    # -- control flow --------------------------------------------------
    def _parse_condition(self) -> ast.Expr:
        saved = self._no_struct_lit
        self._no_struct_lit = saved + 1
        try:
            return self._parse_expr()
        finally:
            self._no_struct_lit = saved

    # -- v0.2.4 collaboration: together / share ------------------------
    def _parse_together(self) -> ast.TogetherExpr:
        start_token = self.advance()  # together
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return ast.TogetherExpr([], start_token.span)
        self.advance()  # {
        shares: list[ast.Expr] = []
        saved = self._no_struct_lit
        self._no_struct_lit = 0
        try:
            while True:
                self._skip_newlines()
                if self.at("COMMENT") or self.at("DOC_COMMENT"):
                    self.advance()
                    continue
                if self.at(";"):
                    self.advance()
                    continue
                if self.at("}"):
                    self.advance()
                    break
                if self.at("EOF"):
                    self._error("E1007", start_token.span, ch="{")
                    break
                if not self.at("share"):
                    self._error(
                        "E1001",
                        self.current.span,
                        expected="`share`",
                        found=self._found(),
                    )
                    self._sync({"NEWLINE", ";", "}", "share"})
                    continue
                share_token = self.advance()  # share
                self._skip_newlines()
                if not self._can_start_expr(self.kind):
                    self._error("E1003", self.current.span, found=self._found())
                    value: ast.Expr = ast.NilLit(self.current.span)
                else:
                    value = self._parse_expr()
                shares.append(
                    ast.ShareExpr(
                        value,
                        merge_spans(share_token.span, value.span)
                        or share_token.span,
                    )
                )
                if self.at(";"):
                    self.advance()
                    continue
                if self.at("NEWLINE"):
                    self._skip_newlines()
                    continue
                if self.at("}") or self.at("EOF"):
                    continue
                self._error(
                    "E1001",
                    self.current.span,
                    expected="`;` or `}`",
                    found=self._found(),
                )
                self._sync({"NEWLINE", ";", "}"})
        finally:
            self._no_struct_lit = saved
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.TogetherExpr(shares, span)

    def _parse_share_expr(self) -> ast.ShareExpr:
        share_token = self.advance()  # share
        if not self._can_start_expr(self.kind):
            self._error("E1003", self.current.span, found=self._found())
            value: ast.Expr = ast.NilLit(self.current.span)
        else:
            value = self._parse_expr()
        return ast.ShareExpr(
            value,
            merge_spans(share_token.span, value.span) or share_token.span,
        )

    # -- v0.2 statements: class / type aliases / try / raise / with ----
    def _parse_class(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.ClassDecl:
        self.advance()  # class
        name_token = self._expect_ident("class name")
        base: ast.TypeExpr | None = None
        traits: list[ast.TypeExpr] = []
        if self.at("("):
            self.advance()
            self._skip_newlines()
            if not self.at(")"):
                base = self._parse_type()
                while self.at(","):
                    self.advance()
                    self._skip_newlines()
                    traits.append(self._parse_type())
            self._expect(")", expected="`)`")
        fields: list[ast.ClassField] = []
        methods: list[ast.FnDecl] = []
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return ast.ClassDecl(
                self._ident_text(name_token), base, traits, fields, methods,
                attrs, doc, exported, merge_spans(start_span, self._prev_span())
                or start_span,
            )
        self.advance()  # {
        while True:
            self._skip_newlines()
            if self.at("EOF"):
                self._error("E1007", start_span, ch="{")
                break
            if self.at("}"):
                self.advance()
                break
            if self.at("COMMENT") or self.at("DOC_COMMENT"):
                self.advance()
                continue
            if self.at(";"):
                # Semicolons are optional separators throughout the language;
                # tolerate them between class members as well.
                self.advance()
                continue
            if self.at("let") or self.at("mut"):
                keyword = self.advance()
                self._skip_newlines()
                field_name = self._expect_ident("field name")
                if not self.at(":"):
                    self._error(
                        "E1001", self.current.span, expected="`:`",
                        found=self._found(),
                    )
                    field_type: ast.TypeExpr = ast.TypeName(
                        "", [], [], self.current.span
                    )
                else:
                    self.advance()
                    self._skip_newlines()
                    field_type = self._parse_type()
                default: ast.Expr | None = None
                if self.at("="):
                    self.advance()
                    self._skip_newlines()
                    default = self._parse_expr()
                fields.append(
                    ast.ClassField(
                        self._ident_text(field_name),
                        field_type,
                        keyword.kind == "mut",
                        default,
                        merge_spans(keyword.span, self._prev_span()) or keyword.span,
                    )
                )
                continue
            if self.at("fn") or self.at("@") or self.at("#"):
                if self.at("fn"):
                    method = self._parse_fn(
                        [], None, False, in_trait=False,
                        start_span=self.current.span,
                    )
                else:
                    # Method attributes/directives (e.g. ``@inline`` or
                    # ``@test``) are parsed like module-level method items.
                    parsed = self._parse_method_item(in_trait=False)
                    if parsed is None:
                        continue
                    method = parsed
                # Python-like methods: an omitted receiver is implicit.
                if not method.params or method.params[0].name != "self":
                    method.params.insert(
                        0, ast.Param("self", None, method.span)
                    )
                methods.append(method)
                continue
            before = self.index
            self._error("E1002", self.current.span, found=self._found())
            self._sync_decl()
            if self.index == before:
                # ``_sync_decl`` stops at declaration starters (and at ``;`` or
                # ``}``); inside a class body those tokens are not all consumed
                # by the member loop, so make progress explicitly.  Without
                # this guard a single invalid class member produced an
                # infinite error/recovery loop.
                self.advance()
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.ClassDecl(
            self._ident_text(name_token), base, traits, fields, methods,
            attrs, doc, exported, span,
        )

    def _parse_team(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.ClassDecl:
        """Parse ``team Name { fn ... }`` into a team-flavoured ClassDecl."""
        self.advance()  # team
        name_token = self._expect_ident("team name")
        methods: list[ast.FnDecl] = []
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            span = merge_spans(start_span, self._prev_span()) or start_span
            return ast.ClassDecl(
                self._ident_text(name_token), None, [], [], methods,
                attrs, doc, exported, span, is_team=True,
            )
        self.advance()  # {
        while True:
            self._skip_newlines()
            if self.at("EOF"):
                self._error("E1007", start_span, ch="{")
                break
            if self.at("}"):
                self.advance()
                break
            if self.at("COMMENT") or self.at("DOC_COMMENT"):
                self.advance()
                continue
            if self.at(";"):
                self.advance()
                continue
            if self.at("fn") or self.at("@") or self.at("#"):
                method = self._parse_method_item(in_trait=False)
                if method is not None:
                    # Teams reuse the method calling convention (an implicit
                    # receiver slot); non-static members are rejected by the
                    # checker with E2021 when called as Team::fn(...).
                    if not method.params or method.params[0].name != "self":
                        method.params.insert(
                            0, ast.Param("self", None, method.span)
                        )
                    methods.append(method)
                continue
            before = self.index
            self._error(
                "E1001", self.current.span, expected="`fn`", found=self._found()
            )
            self._sync({"NEWLINE", ";", "}", "fn"})
            if self.index == before:
                self.advance()
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.ClassDecl(
            self._ident_text(name_token), None, [], [], methods,
            attrs, doc, exported, span, is_team=True,
        )

    def _parse_type_alias(
        self,
        attrs: list[ast.Attr],
        doc: str | None,
        exported: bool,
        start_span: Span,
    ) -> ast.TypeAliasDecl:
        keyword = self.advance()  # type / newtype
        newtype = keyword.kind == "newtype"
        name_token = self._expect_ident("type name")
        type_params = self._parse_type_params() if not newtype else []
        if not self.at("="):
            self._error(
                "E1001", self.current.span, expected="`=`", found=self._found()
            )
            target: ast.TypeExpr = ast.TypeName("", [], [], self.current.span)
        else:
            self.advance()
            self._skip_newlines()
            target = self._parse_type()
        span = merge_spans(start_span, self._prev_span()) or start_span
        return ast.TypeAliasDecl(
            self._ident_text(name_token), type_params, target, newtype,
            attrs, doc, exported, span,
        )

    def _parse_error_pattern(self) -> ast.ErrorPattern:
        start = self.current.span
        if self.at("{"):
            return ast.ErrorPattern(None, None, None, start)
        kind: str | None = None
        code: ast.Expr | None = None
        if self.at("IDENT") and self.current.text in ("E", "W", "R"):
            kind = self.advance().text
        elif self.at("IDENT") and self.current.text == "CustomError":
            self.advance()
            self._expect("(", expected="`(`")
            self._skip_newlines()
            kind_token = self.current
            if kind_token.kind == "IDENT" and kind_token.text in ("E", "W", "R"):
                kind = self.advance().text
            else:
                self._error("E2002", kind_token.span, found=self._found())
                if kind_token.kind not in ("EOF", ",", ")"):
                    self.advance()
            self._skip_newlines()
            if self.at(","):
                self.advance()
                self._skip_newlines()
                if self.at("IDENT") and self.current.text == "_":
                    self.advance()
                    code = None
                elif self.at(")"):
                    code = None
                else:
                    code = self._parse_expr()
            self._expect(")", expected="`)`")
        else:
            self._error("E2002", self.current.span, found=self._found())
        name: str | None = None
        if self.at("as"):
            self.advance()
            name_token = self._expect_ident("error binding name")
            name = self._ident_text(name_token)
        span = merge_spans(start, self._prev_span()) or start
        return ast.ErrorPattern(kind, code, name, span)

    def _parse_believe(self) -> ast.BelieveExpr:
        start_token = self.advance()  # believe
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            return ast.BelieveExpr([], start_token.span)
        self.advance()
        beliefs: list[ast.Belief] = []
        while True:
            self._skip_newlines()
            if self.at("EOF"):
                self._error("E1007", start_token.span, ch="{")
                break
            if self.at("}"):
                self.advance()
                break
            if self.at("COMMENT") or self.at("DOC_COMMENT"):
                self.advance()
                continue
            belief_start = self.current.span
            lhs = self._parse_range()
            if not self.at("="):
                self._error(
                    "E1001", self.current.span, expected="`=`",
                    found=self._found(),
                )
                self._sync({"NEWLINE", ";", "}"})
                if self.at("NEWLINE") or self.at(";"):
                    self.advance()
                continue
            self.advance()
            self._skip_newlines()
            rhs = self._parse_expr()
            beliefs.append(
                ast.Belief(
                    lhs,
                    rhs,
                    merge_spans(belief_start, self._prev_span()) or belief_start,
                )
            )
            if self.at(";"):
                self.advance()
                continue
            if self.at("NEWLINE"):
                self._skip_newlines()
                continue
            if self.at("}"):
                continue
            self._error(
                "E1001", self.current.span, expected="`;` or `}`",
                found=self._found(),
            )
            self._sync({"NEWLINE", ";", "}"})
            if self.at(";") or self.at("NEWLINE"):
                self.advance()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.BelieveExpr(beliefs, span)

    def _parse_try(self) -> ast.TryExpr:
        start_token = self.advance()  # try
        body = self._parse_block()
        handlers: list[ast.ExceptHandler] = []
        while True:
            checkpoint = self.index
            self._skip_newlines()
            if not self.at("except"):
                self.index = checkpoint
                break
            except_token = self.advance()
            self._skip_newlines()
            pattern = self._parse_error_pattern()
            self._skip_newlines()
            handler_body = self._parse_block()
            handlers.append(
                ast.ExceptHandler(
                    pattern,
                    handler_body,
                    merge_spans(except_token.span, self._prev_span())
                    or except_token.span,
                )
            )
        finally_body: ast.Block | None = None
        checkpoint = self.index
        self._skip_newlines()
        if self.at("finally"):
            self.advance()
            self._skip_newlines()
            finally_body = self._parse_block()
        else:
            # Leave the newline for the enclosing block: a try/except without
            # ``finally`` may be followed by another statement at the same
            # indentation level.
            self.index = checkpoint
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.TryExpr(body, handlers, finally_body, span)

    def _parse_raise(self) -> ast.RaiseExpr:
        start_token = self.advance()  # raise
        if not self._can_start_expr(self.kind):
            self._error("E1003", self.current.span, found=self._found())
            return ast.RaiseExpr(ast.NilLit(start_token.span), start_token.span)
        self._skip_newlines()
        error = self._parse_expr()
        return ast.RaiseExpr(
            error, merge_spans(start_token.span, error.span) or start_token.span
        )

    def _parse_with(self) -> ast.WithExpr:
        start_token = self.advance()  # with
        managers: list[ast.WithBinding] = []
        saved = self._no_as_cast
        self._no_as_cast = True
        try:
            while True:
                self._skip_newlines()
                manager_start = self.current.span
                manager = self._parse_expr()
                name: str | None = None
                if self.at("as"):
                    self.advance()
                    name_token = self._expect_ident("with binding name")
                    name = self._ident_text(name_token)
                managers.append(
                    ast.WithBinding(
                        manager,
                        name,
                        merge_spans(manager_start, self._prev_span())
                        or manager_start,
                    )
                )
                if self.at(","):
                    self.advance()
                    continue
                break
        finally:
            self._no_as_cast = saved
        self._skip_newlines()
        body = self._parse_block()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        # Desugar to try/finally so `exit` also runs while unwinding.
        result: ast.Expr = body
        index = len(managers) - 1
        while index >= 0:
            binding = managers[index]
            temp_name = f"_with_mgr_{start_token.span.start_offset}_{index}"
            enter_call = ast.Call(
                ast.FieldAccess(
                    ast.Var(temp_name, binding.span), "enter", binding.span
                ),
                [],
                None,
                binding.span,
            )
            manager_let = ast.LetStmt(
                temp_name, None, binding.manager, False, binding.span
            )
            enter_let = ast.LetStmt(
                binding.name or f"_with_value_{index}",
                None,
                enter_call,
                False,
                binding.span,
            )
            exit_call = ast.Call(
                ast.FieldAccess(
                    ast.Var(temp_name, binding.span), "exit", binding.span
                ),
                [],
                None,
                binding.span,
            )
            finally_block = ast.Block([exit_call], binding.span)
            result = ast.Block(
                [
                    manager_let,
                    enter_let,
                    ast.TryExpr(result, [], finally_block, binding.span),
                ],
                binding.span,
            )
            index -= 1
        return result

    def _parse_if(self) -> ast.IfExpr:
        start_token = self.advance()  # if
        cond = self._parse_condition()
        then = self._parse_block()
        else_: ast.Block | ast.IfExpr | None = None
        self._skip_newline_before("else")
        if self.at("else"):
            self.advance()
            self._skip_newlines()
            if self.at("if"):
                else_ = self._parse_if()
            elif self.at("{"):
                else_ = self._parse_block()
            else:
                self._error(
                    "E1001",
                    self.current.span,
                    expected="`{` or `if`",
                    found=self._found(),
                )
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.IfExpr(cond, then, else_, span)

    def _parse_while(self) -> ast.WhileExpr:
        start_token = self.advance()  # while
        cond = self._parse_condition()
        body = self._parse_block()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.WhileExpr(cond, body, span)

    def _parse_for(self) -> ast.ForExpr:
        start_token = self.advance()  # for
        self._skip_newlines()
        pattern: ast.Pattern | None = None
        name = ""
        mutable = False
        if self.at("mut"):
            self.advance()  # for mut name in ...
            mutable = True
            self._skip_newlines()
        if self.at("(") or self._looks_like_struct_pattern():
            pattern = self._parse_binding_target()
        else:
            name_token = self._expect_ident("loop variable")
            name = self._ident_text(name_token)
        self._skip_newlines()
        self._expect("in", expected="`in`")
        iterable = self._parse_condition()
        body = self._parse_block()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.ForExpr(name, iterable, body, span, pattern, mutable)

    def _parse_do_while(self) -> ast.DoWhileExpr:
        start_token = self.advance()  # do
        self._skip_newlines()
        body = self._parse_block()
        self._skip_newline_before("while", "until")
        until = False
        cond: ast.Expr
        if self.at("while") or self.at("until"):
            until = self.at("until")
            self.advance()
            cond = self._parse_condition()
        else:
            self._error(
                "E1001",
                self.current.span,
                expected="`while` or `until`",
                found=self._found(),
            )
            cond = ast.NilLit(self.current.span)
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.DoWhileExpr(body, cond, until, span)

    def _parse_loop(self) -> ast.LoopExpr:
        start_token = self.advance()  # loop
        body = self._parse_block()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.LoopExpr(body, span)

    def _parse_return(self) -> ast.ReturnExpr:
        start_token = self.advance()  # return
        value: ast.Expr | None = None
        if self.kind not in ("NEWLINE", ";", "}", "EOF") and self._can_start_expr(
            self.kind
        ):
            value = self._parse_expr()
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.ReturnExpr(value, span)

    def _parse_match(self) -> ast.MatchExpr:
        start_token = self.advance()  # match
        subject = self._parse_condition()
        open_token = self.current
        if not self.at("{"):
            self._error(
                "E1001", self.current.span, expected="`{`", found=self._found()
            )
            span = merge_spans(start_token.span, self._prev_span()) or start_token.span
            return ast.MatchExpr(subject, [], span)
        self.advance()
        arms, _close = self._parse_braced_list(self._parse_match_arm, open_token)
        span = merge_spans(start_token.span, self._prev_span()) or start_token.span
        return ast.MatchExpr(subject, arms, span)

    def _parse_match_arm(self) -> ast.MatchArm | None:
        start = self.current.span
        pattern = self._parse_pattern()
        guard: ast.Expr | None = None
        if self.at("if"):
            self.advance()
            guard = self._parse_expr()
        if self.at("=>"):
            self.advance()
        else:
            self._error(
                "E1001", self.current.span, expected="`=>`", found=self._found()
            )
        self._skip_newlines()
        body = self._parse_expr()
        span = merge_spans(start, self._prev_span()) or start
        return ast.MatchArm(pattern, guard, body, span)

    # ------------------------------------------------------------------
    # Patterns
    # ------------------------------------------------------------------
    def _parse_pattern(self) -> ast.Pattern:
        token = self.current
        if token.kind == "IDENT" and token.text == "_":
            self.advance()
            return ast.WildcardPat(token.span)
        if token.kind == "nil":
            self.advance()
            return ast.NilPat(token.span)
        if token.kind == "true" or token.kind == "false":
            self.advance()
            return ast.LitPat(
                ast.BoolLit(token.kind == "true", token.span), token.span
            )
        if token.kind == "INT":
            self.advance()
            value = token.value if isinstance(token.value, int) else 0
            if self.at(".."):
                self.advance()
                high_token = self.current
                if high_token.kind == "INT":
                    self.advance()
                    high = (
                        high_token.value if isinstance(high_token.value, int) else 0
                    )
                    return ast.RangePat(
                        value,
                        high,
                        merge_spans(token.span, high_token.span) or token.span,
                    )
                self._error(
                    "E1005", self.current.span, found=self._found()
                )
                return ast.LitPat(ast.IntLit(value, token.span), token.span)
            return ast.LitPat(ast.IntLit(value, token.span), token.span)
        if token.kind == "FLOAT":
            self.advance()
            value = token.value if isinstance(token.value, float) else 0.0
            return ast.LitPat(ast.FloatLit(value, token.span), token.span)
        if token.kind == "STR":
            self.advance()
            value = token.value if isinstance(token.value, str) else ""
            return ast.LitPat(ast.StrLit(value, token.span), token.span)
        if token.kind == "CHAR":
            self.advance()
            value = token.value if isinstance(token.value, int) else 0
            return ast.LitPat(ast.CharLit(value, token.span), token.span)
        if token.kind == "-":
            self.advance()
            number_token = self.current
            if number_token.kind == "INT":
                self.advance()
                value = -(
                    number_token.value
                    if isinstance(number_token.value, int)
                    else 0
                )
                span = merge_spans(token.span, number_token.span) or token.span
                if self.at(".."):
                    self.advance()
                    sign = 1
                    if self.at("-"):
                        sign = -1
                        self.advance()
                    high_token = self.current
                    if high_token.kind == "INT":
                        self.advance()
                        high_value = high_token.value if isinstance(
                            high_token.value, int
                        ) else 0
                        return ast.RangePat(
                            value,
                            sign * high_value,
                            merge_spans(span, high_token.span) or span,
                        )
                    self._error("E1005", self.current.span, found=self._found())
                return ast.LitPat(ast.IntLit(value, span), span)
            self._error("E1005", self.current.span, found=self._found())
            return ast.LitPat(ast.IntLit(0, token.span), token.span)
        if token.kind == "(":
            return self._parse_tuple_pattern()
        if token.kind == "IDENT":
            return self._parse_ident_pattern()
        self._error("E1005", token.span, found=self._found())
        if token.kind not in ("EOF", "NEWLINE", "}", ")", "]", ","):
            self.advance()
        return ast.WildcardPat(token.span)

    def _parse_tuple_pattern(self) -> ast.TuplePat:
        open_token = self.advance()  # (
        items: list[ast.Pattern] = []
        while not self.at(")") and not self.at("EOF"):
            before = self.index
            items.append(self._parse_pattern())
            if self.index == before:
                break
            if self.at(","):
                self.advance()
                continue
            break
        close = self._expect(")", expected="`)`")
        return ast.TuplePat(
            items, merge_spans(open_token.span, close.span) or open_token.span
        )

    def _parse_ident_pattern(self) -> ast.Pattern:
        token = self.advance()
        segments = [token.text]
        while self.at("::"):
            self.advance()
            next_token = self.current
            if next_token.kind == "IDENT":
                self.advance()
                segments.append(next_token.text)
            else:
                self._error("E1006", next_token.span, found=self._found())
                break
        name = segments[-1]
        qualifier = "::".join(segments[:-1]) if len(segments) > 1 else None
        payload: list[ast.Pattern] = []
        if self.at("("):
            self.advance()
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                payload.append(self._parse_pattern())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
            self._expect(")", expected="`)`")
        span = merge_spans(token.span, self._prev_span()) or token.span
        if payload or qualifier is not None or (name[:1].isupper()):
            return ast.EnumPat(name, qualifier, payload, span)
        return ast.BindingPat(name, span)

    # ------------------------------------------------------------------
    # Bracket disambiguation
    # ------------------------------------------------------------------
    def _find_matching(self, start: int, open_kind: str, close_kind: str) -> int | None:
        depth = 0
        index = start
        while index < len(self.tokens):
            kind = self.tokens[index].kind
            if kind == open_kind:
                depth += 1
            elif kind == close_kind:
                depth -= 1
                if depth == 0:
                    return index
            elif kind == "EOF":
                return None
            index += 1
        return None

    def _try_generic_type_args(self) -> tuple[list[ast.TypeExpr], int] | None:
        """Speculatively parse ``[ Type, ... ]`` after an identifier/path.

        Returns ``(types, closing_index)`` when the bracket really is a generic
        application (the closing ``]`` is followed by ``(``, ``{`` or ``::``),
        otherwise ``None`` and the caller parses index/slice.  The speculative
        pass uses a throw-away parser and diagnostic bag so a failed attempt
        never leaks diagnostics or mutates the main token position.
        """
        close_index = self._find_matching(self.index, "[", "]")
        if close_index is None:
            return None
        after = close_index + 1
        if after >= len(self.tokens):
            return None
        if self.tokens[after].kind not in ("(", "{", "::"):
            return None
        sub_tokens = self.tokens[self.index:close_index + 1]
        sub_bag = DiagnosticBag()
        sub = Parser(sub_tokens, self.file, self.module_path, sub_bag)
        types = sub._parse_type_arg_list_strict()
        if types is None or sub_bag.diagnostics:
            return None
        if sub.index != len(sub.tokens) - 1:
            return None
        return types, close_index

    def _parse_type_arg_list_strict(self) -> list[ast.TypeExpr] | None:
        """Parse ``[ T, ... ]`` strictly; ``None`` on any problem (speculation)."""
        if not self.at("["):
            return None
        self.advance()
        types: list[ast.TypeExpr] = []
        if self.at("]"):
            return None
        while True:
            if self.at("EOF"):
                return None
            before = self.index
            types.append(self._parse_type())
            if self.index == before:
                return None
            if self.bag.diagnostics:
                return None
            if self.at(","):
                self.advance()
                if self.at("]"):
                    break
                continue
            break
        if not self.at("]"):
            return None
        self.advance()
        return types

    # ------------------------------------------------------------------
    # Types
    # ------------------------------------------------------------------
    def _parse_type(self) -> ast.TypeExpr:
        token = self.current
        node: ast.TypeExpr
        if token.kind == "&":
            amp = self.advance()
            inner = self._parse_type()
            node = ast.TypePtr(
                inner, merge_spans(amp.span, inner.span) or amp.span
            )
        elif token.kind == "[":
            open_token = self.advance()
            element = self._parse_type()
            close = self._expect("]", expected="`]`")
            node = ast.TypeArray(
                element, merge_spans(open_token.span, close.span) or open_token.span
            )
        elif token.kind == "(":
            open_token = self.advance()
            if self.at(")"):
                close = self.advance()
                node = ast.TypeTuple(
                    [], merge_spans(open_token.span, close.span) or open_token.span
                )
            else:
                items = [self._parse_type()]
                had_comma = False
                while self.at(","):
                    self.advance()
                    had_comma = True
                    if self.at(")"):
                        break
                    items.append(self._parse_type())
                close = self._expect(")", expected="`)`")
                if len(items) == 1 and not had_comma:
                    node = items[0]
                else:
                    node = ast.TypeTuple(
                        items,
                        merge_spans(open_token.span, close.span) or open_token.span,
                    )
        elif token.kind == "fn":
            fn_token = self.advance()
            self._expect("(", expected="`(`")
            params: list[ast.TypeExpr] = []
            while not self.at(")") and not self.at("EOF"):
                before = self.index
                params.append(self._parse_type())
                if self.index == before:
                    break
                if self.at(","):
                    self.advance()
                    continue
                break
            self._expect(")", expected="`)`")
            ret: ast.TypeExpr | None = None
            if self.at("->"):
                self.advance()
                self._skip_newlines()
                ret = self._parse_type()
            node = ast.TypeFn(
                params, ret, merge_spans(fn_token.span, self._prev_span()) or fn_token.span
            )
        elif token.kind == "IDENT" or token.kind in TYPE_KEYWORDS:
            start_span = token.span
            name_token = self.advance()
            name = name_token.text
            qualifier: list[str] = []
            while self.at("::"):
                self.advance()
                qualifier.append(name)
                next_token = self.current
                if next_token.kind == "IDENT" or next_token.kind in TYPE_KEYWORDS:
                    self.advance()
                    name = next_token.text
                else:
                    self._error("E1004", next_token.span, found=self._found())
                    name = ""
                    break
            args: list[ast.TypeExpr] = []
            if self.at("["):
                args = self._parse_type_args()
            node = ast.TypeName(
                name,
                args,
                qualifier,
                merge_spans(start_span, self._prev_span()) or start_span,
            )
        else:
            self._error("E1004", token.span, found=self._found())
            return ast.TypeName("", [], [], token.span)
        while self.at("?"):
            question = self.advance()
            node = ast.TypeOptional(
                node, merge_spans(node.span, question.span) or node.span
            )
        return node

    def _parse_type_args(self) -> list[ast.TypeExpr]:
        args: list[ast.TypeExpr] = []
        if not self.at("["):
            return args
        self.advance()
        while not self.at("]") and not self.at("EOF"):
            before = self.index
            args.append(self._parse_type())
            if self.index == before:
                break
            if self.at(","):
                self.advance()
                continue
            break
        self._expect("]", expected="`]`")
        return args


def parse_source(
    source: str, file: str, module_path: str, bag: DiagnosticBag
) -> ast.Module:
    """Tokenize and parse ``source``; lexical and syntax errors go to ``bag``."""
    from . import macros

    cleaned, inner = macros.preprocess(source, file, bag)
    tokens = tokenize(cleaned, file, bag)
    tokens = macros.expand_tokens(tokens, inner.macros, bag, file)
    module = Parser(tokens, file, module_path, bag).parse_module()
    module.inner_attributes = inner
    return module


def parse_script(
    source: str, file: str, module_path: str, bag: DiagnosticBag
) -> ast.Module:
    """Tokenize and parse a ``.lks`` script (declarations + top-level statements)."""
    from . import macros

    cleaned, inner = macros.preprocess(source, file, bag)
    tokens = tokenize(cleaned, file, bag)
    tokens = macros.expand_tokens(tokens, inner.macros, bag, file)
    module = Parser(tokens, file, module_path, bag).parse_script()
    module.inner_attributes = inner
    return module


def parse_file(path: str | Path, module_path: str, bag: DiagnosticBag) -> ast.Module:
    """Read, tokenize and parse one ``.lk`` file."""
    path = Path(path)
    file_name = str(path)
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        span = synthetic_span(file_name)
        bag.add("E5001", span, module=module_path)
        return ast.Module(module_path, [], None, span)
    return parse_source(source, file_name, module_path, bag)

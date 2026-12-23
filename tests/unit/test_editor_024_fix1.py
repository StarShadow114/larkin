"""Regression tests for the 0.2.4-fix1 editor completion/highlight update.

At the time of the fix the version string stayed ``0.2.4``; the snapshot series
that follows bumps it, so this test asserts the current version instead.  Covered here:

* LSP keyword completion and hover help for ``move`` (ownership transfer),
  ``fn`` (declarations, lambda expressions and function types) and ``mut``;
* turbofish completion inside ``name::<...>``: built-in type keywords plus
  types declared in the current buffer;
* ``<`` as a completion trigger character;
* Vim syntax groups and highlight links for the new formal-release syntax
  (``fn(...)`` lambdas, ``::<T>``, ``&mut`` and ``move``), including the
  previously missing ``larkinMove`` link;
* fallback omnifunc keyword list and optional Tree-sitter queries.

Editor assets are read as text: the sandbox has no Neovim/Vim to render them.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from larkin import __version__
from larkin.lsp import (
    _KEYWORDS,
    _KEYWORD_HELP,
    _server_capabilities,
    completion_items,
    hover_at,
)

_ROOT = Path(__file__).resolve().parents[2]
_EDITOR = _ROOT / "editors" / "lazyvim"


def _text(relative: str) -> str:
    return (_EDITOR / relative).read_text(encoding="utf-8")


class CompletionTests(unittest.TestCase):
    def test_version_is_still_024(self) -> None:
        self.assertEqual(__version__, "0.2.5-PreRelease1")

    def test_move_is_completed_with_documentation(self) -> None:
        items = completion_items("", None, {"line": 0, "character": 0})
        move = [item for item in items if item["label"] == "move"]
        self.assertEqual(len(move), 1)
        self.assertEqual(move[0]["kind"], 14)  # CompletionItemKind.Keyword
        self.assertIn("ownership", move[0]["documentation"]["value"])

    def test_keyword_help_covers_formal_release_syntax(self) -> None:
        self.assertIn("move", _KEYWORDS)
        self.assertIn("anonymous function", _KEYWORD_HELP["fn"])
        self.assertIn("&mut", _KEYWORD_HELP["mut"])
        self.assertIn("E4006", _KEYWORD_HELP["move"])

    def test_hover_on_move_shows_ownership_help(self) -> None:
        source = "fn main() -> Void {\n    let x = 1\n    let y = move x\n}\n"
        hover = hover_at(source, None, {"line": 2, "character": 12})
        self.assertIsNotNone(hover)
        self.assertIn("keyword", hover["contents"]["value"])
        self.assertIn("E4006", hover["contents"]["value"])

    def test_turbofish_completion_offers_type_keywords(self) -> None:
        source = "fn id[T](x: T) -> T { x }\nfn main() -> Void {\n    let f = id::<\n}\n"
        items = completion_items(source, None, {"line": 2, "character": 17})
        labels = {item["label"] for item in items}
        for expected in ("Int", "Str", "Bool", "Float"):
            self.assertIn(expected, labels)
        self.assertNotIn("println", labels)

    def test_turbofish_completion_includes_buffer_types(self) -> None:
        source = (
            "struct Box { value: Int }\n"
            "fn id[T](x: T) -> T { x }\n"
            "fn main() -> Void {\n"
            "    let f = id::<Box\n"
            "}\n"
        )
        items = completion_items(source, None, {"line": 3, "character": 19})
        labels = {item["label"] for item in items}
        self.assertIn("Box", labels)
        self.assertIn("Int", labels)

    def test_lt_is_a_completion_trigger(self) -> None:
        triggers = _server_capabilities()["completionProvider"]["triggerCharacters"]
        self.assertIn("<", triggers)
        self.assertIn(":", triggers)

    def test_plain_double_colon_still_uses_member_completion(self) -> None:
        items = completion_items("std::", None, {"line": 0, "character": 5})
        self.assertIn("io", {item["label"] for item in items})


class VimSyntaxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.syntax = _text("syntax/larkin.vim")

    def test_every_new_group_has_a_highlight_link(self) -> None:
        for group in ("larkinMove", "larkinLambda", "larkinTurbofish",
                      "larkinBorrow", "larkinDocComment", "larkinSlashComment"):
            self.assertRegex(
                self.syntax, rf"hi def link {group}\s+\S+",
                f"missing highlight link for {group}",
            )

    def test_keyword_line_contains_formal_release_keywords(self) -> None:
        line = next(
            line for line in self.syntax.splitlines()
            if line.startswith("syn keyword larkinKeyword ")
        )
        for keyword in ("move", "team", "together", "share"):
            self.assertIn(keyword, line.split())

    def test_new_syntax_patterns_are_present(self) -> None:
        for pattern in (r"\<fn\ze\s*(", r"::<[^>]*>", r"&mut\>"):
            self.assertIn(pattern, self.syntax)

    def test_omnifunc_keyword_list_contains_move(self) -> None:
        omni = _text("autoload/larkin/omni.vim")
        self.assertIn("'move'", omni)

    def test_treesitter_queries_cover_formal_release_syntax(self) -> None:
        queries = _text("queries/larkin/highlights.scm")
        for keyword in ('"move"', '"team"', '"together"', '"share"'):
            self.assertIn(keyword, queries)
        for node in ("(lambda_expression", "(move_expression",
                     "(borrow_expression", "(turbofish"):
            self.assertIn(node, queries)


if __name__ == "__main__":
    unittest.main()

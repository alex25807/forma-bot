"""Telegram HTML layout: no crooked Unicode box-drawing walls."""

from __future__ import annotations

import ast
import inspect
import re
import unittest
from pathlib import Path

from app.handlers import calc as calc_handlers
from app.texts import format_kbju_orientiry_card

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_ROOT = REPO_ROOT / "app"

# Vertical walls and corners used to fake a table in proportional fonts.
# Horizontal rules (━ ─ ═) are fine and used throughout FORMA.
BOX_FRAME_CHARS = frozenset("║│┃╔╗╚╝╠╣┌┐└┘┏┓┗┛")

# Telegram parse_mode=HTML subset we actually emit in static templates.
_ALLOWED_TAGS = frozenset(
    {"b", "i", "u", "s", "em", "strong", "code", "pre", "a", "blockquote"}
)
_TAG_RE = re.compile(r"</?([a-z]+)(?:\s[^>]*)?>", re.IGNORECASE)


def _python_files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _string_literals(source: str) -> list[str]:
    """Collect string/f-string literal values from a Python module.

    Docstrings are skipped: they are not sent to Telegram.
    """
    tree = ast.parse(source)
    docstring_ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstring_ids.add(id(body[0].value))

    chunks: list[str] = []

    class Visitor(ast.NodeVisitor):
        def visit_Constant(self, node: ast.Constant) -> None:
            if isinstance(node.value, str) and id(node) not in docstring_ids:
                chunks.append(node.value)

    Visitor().visit(tree)
    return chunks


class KbjuCardTests(unittest.TestCase):
    def setUp(self):
        self.card = format_kbju_orientiry_card(1790, 160, 80, 110)

    def test_keeps_same_numbers_and_labels(self):
        self.assertIn("ВАШИ ОРИЕНТИРЫ", self.card)
        self.assertIn("1790", self.card)
        self.assertIn("ккал", self.card)
        self.assertIn("Белки", self.card)
        self.assertIn("160", self.card)
        self.assertIn("Жиры", self.card)
        self.assertIn("80", self.card)
        self.assertIn("Углеводы", self.card)
        self.assertIn("110", self.card)

    def test_uses_telegram_html_not_space_padded_walls(self):
        self.assertIn("<b>ВАШИ ОРИЕНТИРЫ</b>", self.card)
        self.assertIn("<b>1790 ккал</b>", self.card)
        self.assertIn("Белки — <b>160 г</b>", self.card)
        self.assertIn("Жиры — <b>80 г</b>", self.card)
        self.assertIn("Углеводы — <b>110 г</b>", self.card)
        self.assertIn("<blockquote>", self.card)
        self.assertIn("</blockquote>", self.card)
        self.assertIn("━━━", self.card)
        self.assertNotIn("║", self.card)
        # Old layout padded the right wall with runs of spaces.
        self.assertFalse(re.search(r" {4,}", self.card))

    def test_html_tags_are_valid_for_telegram(self):
        tags = _TAG_RE.findall(self.card)
        self.assertTrue(tags)
        for name in tags:
            self.assertIn(name.lower(), _ALLOWED_TAGS)
        self.assertEqual(self.card.count("<b>"), self.card.count("</b>"))
        self.assertEqual(self.card.count("<blockquote>"), self.card.count("</blockquote>"))
        self.assertNotIn("<br", self.card.lower())

    def test_show_kbju_uses_the_card_helper(self):
        src = inspect.getsource(calc_handlers._show_kbju)
        self.assertIn("format_kbju_orientiry_card", src)
        self.assertNotIn("║", src)
        self.assertNotIn("╔", src)


class NoBoxWallsInTelegramTemplatesTests(unittest.TestCase):
    def test_user_facing_templates_have_no_vertical_box_walls(self):
        offenders: list[str] = []
        for path in _python_files_under(APP_ROOT):
            source = path.read_text(encoding="utf-8")
            rel = path.relative_to(REPO_ROOT)
            for lit in _string_literals(source):
                hits = sorted({ch for ch in lit if ch in BOX_FRAME_CHARS})
                if hits:
                    preview = lit.replace("\n", "\\n")[:80]
                    offenders.append(f"{rel}: {''.join(hits)!r} in {preview!r}")
        self.assertEqual(
            offenders,
            [],
            "vertical box-drawing walls in Telegram templates:\n"
            + "\n".join(offenders),
        )


if __name__ == "__main__":
    unittest.main()

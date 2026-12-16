import inspect
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from app.handlers import calc as calc_handlers
from app.services.export import (
    USER_MENU_MISSING,
    USER_MENU_UNUSABLE,
    USER_RECIPE_MISSING,
    MenuExportError,
    ascii_filename,
    build_menu_export,
    build_recipe_export,
    cyrillic_font_paths,
    generate_history_xlsx,
    generate_pdf_document,
    generate_text_document,
    make_html_doc,
    menu_date_stamp,
    strip_html,
)
from app.services.llm import USER_ERROR_UNAVAILABLE


CYRILLIC_MENU = (
    "🗓 <b>День 1</b>\n"
    "Завтрак: овсянка 60 г с ягодами\n"
    "Обед: борщ 300 г, гречка 80 г\n"
    "Ужин: запечённая рыба 150 г\n"
    "━━━━━━━━━━━━━━━━━━━━━\n"
    "Ккал: 1800"
)


def _menu_row(**overrides):
    row = {
        "user_id": 1,
        "calories": 1800,
        "protein_g": 120,
        "fat_g": 50,
        "carbs_g": 180,
        "menu_text": CYRILLIC_MENU,
        "created_at": "2026-12-16T21:59:38.123456",
    }
    row.update(overrides)
    return row


class StripHtmlTests(unittest.TestCase):
    def test_tags_and_entities(self):
        self.assertEqual(strip_html("<b>борщ</b> &amp; щи"), "борщ & щи")

    def test_br(self):
        self.assertEqual(strip_html("а<br>б<br/>в"), "а\nб\nв")

    def test_none_and_empty(self):
        self.assertEqual(strip_html(""), "")
        self.assertEqual(strip_html(None), "")


class FilenameAndDateTests(unittest.TestCase):
    def test_ascii_filename_drops_cyrillic(self):
        name = ascii_filename("forma_menu_борщ 1", ".pdf", default="forma_menu")
        self.assertEqual(name, "forma_menu_1.pdf")
        self.assertTrue(name.isascii())

    def test_ascii_filename_default_when_empty(self):
        self.assertEqual(ascii_filename("Русский", ".txt", default="forma_file"), "forma_file.txt")

    def test_date_from_isoformat(self):
        self.assertEqual(menu_date_stamp("2026-12-16T21:59:38.123456"), "2026-12-16")

    def test_date_from_datetime(self):
        self.assertEqual(menu_date_stamp(datetime(2026, 12, 16, 22, 0, 39)), "2026-12-16")

    def test_date_none_is_today_shaped(self):
        stamp = menu_date_stamp(None)
        self.assertRegex(stamp, r"^\d{4}-\d{2}-\d{2}$")

    def test_date_garbage_falls_back(self):
        stamp = menu_date_stamp("not-a-date")
        self.assertRegex(stamp, r"^\d{4}-\d{2}-\d{2}$")


class PdfAndTextExportTests(unittest.TestCase):
    def test_cyrillic_font_is_found_on_linux(self):
        regular, bold = cyrillic_font_paths()
        self.assertIsNotNone(regular)
        self.assertTrue(regular.is_file())
        self.assertTrue("dejavu" in regular.name.lower() or "arial" in regular.name.lower())

    def test_pdf_contains_cyrillic_menu(self):
        pdf = generate_pdf_document(
            "FORMA — Меню на 3 дня",
            "Ориентир: 1800 ккал\nДата: 2026-12-16",
            CYRILLIC_MENU,
        )
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 2000)
        self.assertIn(b"DejaVu", pdf)
        # ToUnicode cmap stores Cyrillic codepoints from the body (борщ / Меню).
        self.assertIn(b"<0431>", pdf)  # б
        self.assertIn(b"<043E>", pdf)  # о
        self.assertIn(b"<041C>", pdf)  # М

    def test_text_fallback_is_utf8_cyrillic(self):
        blob = generate_text_document("FORMA — Меню", "Дата: 2026-12-16", CYRILLIC_MENU)
        text = blob.decode("utf-8")
        self.assertIn("овсянка", text)
        self.assertIn("борщ", text)
        self.assertNotIn("<b>", text)

    def test_html_helper_escapes_title(self):
        doc = make_html_doc("FORMA & co", "info", "body")
        self.assertIn("FORMA &amp; co", doc)
        self.assertNotIn("<script>", make_html_doc("<script>x</script>", "info", "body"))


class BuildMenuExportTests(unittest.TestCase):
    def test_happy_path_pdf_ascii_filename(self):
        export = build_menu_export(_menu_row())
        self.assertTrue(export.filename.endswith(".pdf") or export.filename.endswith(".txt"))
        self.assertTrue(export.filename.isascii())
        self.assertIn("forma_menu_2026-12-16", export.filename)
        self.assertNotIn(".html", export.filename)
        self.assertGreater(len(export.content), 100)
        if export.filename.endswith(".pdf"):
            self.assertTrue(export.content.startswith(b"%PDF"))

    def test_missing_row(self):
        with self.assertRaises(MenuExportError) as ctx:
            build_menu_export(None)
        self.assertEqual(str(ctx.exception), USER_MENU_MISSING)

    def test_empty_menu_text(self):
        with self.assertRaises(MenuExportError) as ctx:
            build_menu_export(_menu_row(menu_text="   "))
        self.assertEqual(str(ctx.exception), USER_MENU_MISSING)

    def test_llm_stub_is_rejected(self):
        with self.assertRaises(MenuExportError) as ctx:
            build_menu_export(_menu_row(menu_text=USER_ERROR_UNAVAILABLE))
        self.assertEqual(str(ctx.exception), USER_MENU_UNUSABLE)

    def test_pdf_failure_falls_back_to_txt(self):
        with patch(
            "app.services.export.generate_pdf_document",
            side_effect=RuntimeError("no font"),
        ):
            export = build_menu_export(_menu_row())
        self.assertTrue(export.filename.endswith(".txt"))
        self.assertIn("овсянка", export.content.decode("utf-8"))

    def test_none_macros_do_not_crash(self):
        export = build_menu_export(
            _menu_row(calories=None, protein_g=None, fat_g=None, carbs_g=None)
        )
        self.assertGreater(len(export.content), 100)


class RecipeExportTests(unittest.TestCase):
    def test_cyrillic_dish_name_ascii_file(self):
        export = build_recipe_export("Смешать гречку с яйцом", "Гречка с яйцом")
        self.assertTrue(export.filename.isascii())
        self.assertTrue(export.filename.startswith("forma_recipe"))
        self.assertNotIn(".html", export.filename)

    def test_missing_recipe(self):
        with self.assertRaises(MenuExportError) as ctx:
            build_recipe_export("", "борщ")
        self.assertEqual(str(ctx.exception), USER_RECIPE_MISSING)


class HistoryXlsxTests(unittest.TestCase):
    def test_cyrillic_history(self):
        blob = generate_history_xlsx(
            daily_history=[{"log_date": "2026-12-16", "food_text": "борщ", "morning_state": "ок"}],
            weight_history=[{"logged_at": "2026-12-16T10:00:00", "weight_kg": 74.5}],
            profile={"gender": "female", "calories": 1800},
            first_name="Ольга",
        )
        self.assertGreater(len(blob), 100)
        self.assertTrue(blob[:2] == b"PK")


class HandlerContractTests(unittest.TestCase):
    def test_download_menu_logs_exceptions_and_does_not_send_html(self):
        src = inspect.getsource(calc_handlers.download_menu)
        self.assertIn("logger.exception", src)
        self.assertIn("build_menu_export", src)
        self.assertNotIn(".html", src)

    def test_download_recipe_logs_exceptions(self):
        src = inspect.getsource(calc_handlers.download_recipe)
        self.assertIn("logger.exception", src)
        self.assertIn("build_recipe_export", src)


class DownloadHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._prev = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = str(Path(self.tmp.name) / "forma.db")
        from app.services import database as db

        db.init_db()
        self.db = db

    async def asyncTearDown(self):
        if self._prev is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self._prev
        self.tmp.cleanup()

    async def test_saved_menu_roundtrip_export(self):
        self.db.save_menu(42, 1800, 120, 50, 180, CYRILLIC_MENU)
        last = self.db.get_last_menu(42)
        export = build_menu_export(last)
        self.assertIn("forma_menu_", export.filename)
        self.assertGreater(len(export.content), 100)

    async def test_unsaved_user_raises_missing(self):
        last = self.db.get_last_menu(999)
        with self.assertRaises(MenuExportError):
            build_menu_export(last)


if __name__ == "__main__":
    unittest.main()

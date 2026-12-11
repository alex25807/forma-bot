import inspect
import os
import tempfile
import unittest
from pathlib import Path

from app.config import Settings
from app.handlers import calc as calc_handlers
from app.keyboards import kb_after_menu
from app.services.access import can_generate_menu, can_show_renew_menu
from app.services.llm import (
    LLMResult,
    USER_ERROR_HTTP,
    USER_ERROR_UNAVAILABLE,
    is_llm_failure_text,
    is_usable_menu_text,
)
from app.services.telegram_text import chunk_text


class LLMResultTests(unittest.TestCase):
    def test_failure_markers(self):
        self.assertTrue(is_llm_failure_text(USER_ERROR_UNAVAILABLE))
        self.assertTrue(is_llm_failure_text(USER_ERROR_HTTP))
        self.assertTrue(is_llm_failure_text("Произошла непредвиденная ошибка. Попробуйте позже."))
        self.assertFalse(is_llm_failure_text("🗓 День 1\nОвсянка 60 г"))
        self.assertFalse(is_usable_menu_text(USER_ERROR_UNAVAILABLE))
        self.assertTrue(is_usable_menu_text("🗓 День 1\nОвсянка 60 г"))
        self.assertFalse(is_usable_menu_text(""))
        self.assertFalse(is_usable_menu_text(None))

    def test_result_message(self):
        ok = LLMResult(ok=True, text="меню")
        self.assertEqual(ok.message, "меню")
        bad = LLMResult(ok=False, error=USER_ERROR_HTTP)
        self.assertEqual(bad.message, USER_ERROR_HTTP)


class RenewButtonTests(unittest.TestCase):
    def test_mailing_list_is_not_enough(self):
        self.assertFalse(
            can_show_renew_menu(plan="free", has_profile=True, days_since=5)
        )
        self.assertTrue(
            can_show_renew_menu(plan="standard", has_profile=True, days_since=5)
        )
        self.assertFalse(
            can_show_renew_menu(plan="standard", has_profile=True, days_since=1)
        )


class RecipeKeyboardTests(unittest.TestCase):
    def test_free_sees_locked_recipe(self):
        kb = kb_after_menu(has_standard_access=False)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("menu:recipe_locked", payloads)
        self.assertNotIn("menu:recipe", payloads)

    def test_standard_sees_recipe(self):
        kb = kb_after_menu(has_standard_access=True)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("menu:recipe", payloads)
        self.assertNotIn("menu:recipe_locked", payloads)


class TelegramChunkTests(unittest.TestCase):
    def test_chunks(self):
        self.assertEqual(chunk_text("abc", 2), ["ab", "c"])
        self.assertEqual(chunk_text(""), [""])


class VipConfigTests(unittest.TestCase):
    def test_default_vip_code_is_empty(self):
        self.assertEqual(Settings.model_fields["VIP_CODE"].default, "")


class CalcHandlerPolicyTests(unittest.TestCase):
    def test_questionnaire_is_not_gated_by_menu_quota(self):
        start_src = inspect.getsource(calc_handlers.calc_start)
        gen_src = inspect.getsource(calc_handlers.generate_menu)
        self.assertNotIn("can_generate_menu", start_src)
        self.assertIn("can_generate_menu", gen_src)


class MenuQuotaTests(unittest.IsolatedAsyncioTestCase):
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

    async def test_error_stub_does_not_consume_free_quota(self):
        self.db.save_menu(11, 1800, 120, 50, 180, USER_ERROR_UNAVAILABLE)
        self.assertTrue(await can_generate_menu(11))

    async def test_real_menu_consumes_free_quota(self):
        self.db.save_menu(12, 1800, 120, 50, 180, "🗓 День 1\nОвсянка")
        self.assertFalse(await can_generate_menu(12))

    async def test_no_menu_allows_generation(self):
        self.assertTrue(await can_generate_menu(13))


if __name__ == "__main__":
    unittest.main()

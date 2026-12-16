import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery

from app.middleware import CallbackSafetyMiddleware
from app.services.telegram_text import (
    is_not_modified_error,
    safe_callback_answer,
    safe_edit_reply_markup,
    safe_edit_text,
)


def _bad_request(message: str) -> TelegramBadRequest:
    return TelegramBadRequest(method="editMessageText", message=message)


class NotModifiedDetectionTests(unittest.TestCase):
    def test_detects_production_wording(self):
        exc = _bad_request(
            "Telegram server says - Bad Request: message is not modified: "
            "specified new message content and reply markup are exactly the same "
            "as a current content and reply markup of the message"
        )
        self.assertTrue(is_not_modified_error(exc))

    def test_other_bad_request_is_not_swallowed(self):
        self.assertFalse(is_not_modified_error(_bad_request("message to edit not found")))


class SafeEditTextTests(unittest.IsolatedAsyncioTestCase):
    async def test_success_calls_edit_text(self):
        message = MagicMock()
        message.edit_text = AsyncMock(return_value="ok")
        result = await safe_edit_text(message, "hello", parse_mode="HTML")
        self.assertEqual(result, "ok")
        message.edit_text.assert_awaited_once_with("hello", parse_mode="HTML")

    async def test_not_modified_is_ignored(self):
        message = MagicMock()
        message.edit_text = AsyncMock(side_effect=_bad_request("message is not modified"))
        result = await safe_edit_text(message, "same")
        self.assertIsNone(result)

    async def test_other_errors_are_reraised(self):
        message = MagicMock()
        message.edit_text = AsyncMock(side_effect=_bad_request("message to edit not found"))
        with self.assertRaises(TelegramBadRequest):
            await safe_edit_text(message, "x")

    async def test_none_message(self):
        self.assertIsNone(await safe_edit_text(None, "x"))


class SafeEditReplyMarkupTests(unittest.IsolatedAsyncioTestCase):
    async def test_not_modified_is_ignored(self):
        message = MagicMock()
        message.edit_reply_markup = AsyncMock(
            side_effect=_bad_request("message is not modified")
        )
        result = await safe_edit_reply_markup(message, reply_markup=None)
        self.assertIsNone(result)

    async def test_other_errors_are_reraised(self):
        message = MagicMock()
        message.edit_reply_markup = AsyncMock(
            side_effect=_bad_request("message to edit not found")
        )
        with self.assertRaises(TelegramBadRequest):
            await safe_edit_reply_markup(message, reply_markup=None)


class SafeCallbackAnswerTests(unittest.IsolatedAsyncioTestCase):
    async def test_already_answered_is_ignored(self):
        cb = MagicMock(spec=CallbackQuery)
        cb.answer = AsyncMock(side_effect=_bad_request("query is too old and response timeout expired or query ID is invalid"))
        await safe_callback_answer(cb)

    async def test_success(self):
        cb = MagicMock(spec=CallbackQuery)
        cb.answer = AsyncMock()
        await safe_callback_answer(cb, "ok", show_alert=True)
        cb.answer.assert_awaited_once_with("ok", show_alert=True)


class CallbackSafetyMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_not_modified_is_swallowed_and_callback_answered(self):
        mw = CallbackSafetyMiddleware()
        cb = MagicMock(spec=CallbackQuery)
        cb.data = "back:menu"
        cb.answer = AsyncMock()

        async def handler(event, data):
            raise _bad_request("message is not modified")

        result = await mw(handler, cb, {})
        self.assertIsNone(result)
        cb.answer.assert_awaited()

    async def test_other_errors_still_answer_then_reraise(self):
        mw = CallbackSafetyMiddleware()
        cb = MagicMock(spec=CallbackQuery)
        cb.data = "main:calc"
        cb.answer = AsyncMock()

        async def handler(event, data):
            raise _bad_request("message to edit not found")

        with self.assertRaises(TelegramBadRequest):
            await mw(handler, cb, {})
        cb.answer.assert_awaited()

    async def test_success_still_answers_so_spinner_stops(self):
        mw = CallbackSafetyMiddleware()
        cb = MagicMock(spec=CallbackQuery)
        cb.data = "menu:download"
        cb.answer = AsyncMock()

        async def handler(event, data):
            return "ok"

        self.assertEqual(await mw(handler, cb, {}), "ok")
        cb.answer.assert_awaited()


class DownloadMenuHandlerLoggingTests(unittest.IsolatedAsyncioTestCase):
    async def test_unexpected_error_logs_exception_and_answers(self):
        from app.handlers.calc import download_menu

        cb = MagicMock(spec=CallbackQuery)
        cb.from_user = MagicMock(id=7)
        cb.data = "menu:download"
        cb.answer = AsyncMock()
        cb.message = MagicMock()
        cb.message.answer = AsyncMock()
        cb.message.answer_document = AsyncMock()

        with (
            patch("app.handlers.calc.log_growth_event", new=AsyncMock()),
            patch("app.handlers.calc.has_standard_access", new=AsyncMock(return_value=True)),
            patch("app.handlers.calc.get_last_menu", new=AsyncMock(side_effect=RuntimeError("db down"))),
            patch("app.handlers.calc.logger.exception") as logged,
        ):
            await download_menu(cb)

        logged.assert_called()
        self.assertTrue(
            any("menu download failed" in str(c.args[0]) for c in logged.call_args_list)
        )
        cb.answer.assert_awaited()

    async def test_missing_menu_logs_and_alerts_in_russian(self):
        from app.handlers.calc import download_menu
        from app.services.export import USER_MENU_MISSING

        cb = MagicMock(spec=CallbackQuery)
        cb.from_user = MagicMock(id=8)
        cb.answer = AsyncMock()
        cb.message = MagicMock()

        with (
            patch("app.handlers.calc.log_growth_event", new=AsyncMock()),
            patch("app.handlers.calc.has_standard_access", new=AsyncMock(return_value=True)),
            patch("app.handlers.calc.get_last_menu", new=AsyncMock(return_value=None)),
            patch("app.handlers.calc.logger.exception") as logged,
        ):
            await download_menu(cb)

        logged.assert_called()
        cb.answer.assert_awaited()
        alert = cb.answer.await_args.args[0]
        self.assertEqual(alert, USER_MENU_MISSING)


if __name__ == "__main__":
    unittest.main()

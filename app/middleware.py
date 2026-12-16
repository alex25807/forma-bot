"""Middleware to enforce consent before any interaction."""

import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message, CallbackQuery, Update

from app.services.database import a_has_consent as has_consent
from app.keyboards import kb_consent
from app.services.telegram_text import is_not_modified_error, safe_callback_answer

logger = logging.getLogger(__name__)

CONSENT_TEXT = (
    "━━━━━━━━━━━━━━━━━━━━━\n"
    "       <b>F O R M A</b>\n"
    "━━━━━━━━━━━━━━━━━━━━━\n\n"
    "Для продолжения необходимо\n"
    "принять условия обработки\n"
    "персональных данных.\n\n"
    "Нажмите «✅ Принимаю» ниже"
)

ALLOWED_CALLBACKS = {"consent:accept", "consent:policy"}
ALLOWED_COMMANDS = {"/start", "/deletedata", "/myid", "/growth", "/reactivate_d1", "/stats"}


class ConsentMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Update, Dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: Dict[str, Any],
    ) -> Any:
        user = event.from_user
        if not user:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            if event.data in ALLOWED_CALLBACKS:
                return await handler(event, data)

        if isinstance(event, Message) and getattr(event, "successful_payment", None):
            return await handler(event, data)

        if isinstance(event, Message) and event.text:
            cmd = event.text.split()[0].lower().split("@", 1)[0]
            if cmd in ALLOWED_COMMANDS:
                return await handler(event, data)

        if await has_consent(user.id):
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer(
                "Необходимо принять условия.\nНажмите «✅ Принимаю»",
                show_alert=True,
            )
            return
        elif isinstance(event, Message):
            await event.answer(
                CONSENT_TEXT,
                parse_mode="HTML",
                reply_markup=kb_consent(),
            )
            return


class CallbackSafetyMiddleware(BaseMiddleware):
    """Swallow Telegram 'message is not modified' and always answer the callback.

    Double-taps and re-opening the same screen raise TelegramBadRequest; without
    this, `cb.answer()` never runs and the client spinner hangs. Other errors
    are logged and re-raised after answering so the button still stops spinning.
    """

    async def __call__(
        self,
        handler: Callable[[Update, Dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: Dict[str, Any],
    ) -> Any:
        if not isinstance(event, CallbackQuery):
            return await handler(event, data)
        try:
            return await handler(event, data)
        except TelegramBadRequest as e:
            if is_not_modified_error(e):
                logger.info(
                    "Ignored not-modified callback data=%s",
                    getattr(event, "data", None),
                )
                return None
            logger.exception(
                "TelegramBadRequest in callback data=%s",
                getattr(event, "data", None),
            )
            raise
        except Exception:
            logger.exception(
                "Unhandled error in callback data=%s",
                getattr(event, "data", None),
            )
            raise
        finally:
            await safe_callback_answer(event)

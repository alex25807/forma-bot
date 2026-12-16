"""Send model output to Telegram without dying on broken HTML.

Also: safe edit helpers so double-taps do not crash on
`TelegramBadRequest: message is not modified`.
"""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

logger = logging.getLogger(__name__)

TELEGRAM_LIMIT = 4096

NOT_MODIFIED_MARKERS = (
    "message is not modified",
    "message not modified",
)


def chunk_text(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    if not text:
        return [""]
    return [text[i : i + limit] for i in range(0, len(text), limit)]


def is_not_modified_error(exc: BaseException) -> bool:
    blob = str(exc).lower()
    return any(marker in blob for marker in NOT_MODIFIED_MARKERS)


def is_callback_already_answered_error(exc: BaseException) -> bool:
    blob = str(exc).lower()
    return (
        "query is too old" in blob
        or "query id is invalid" in blob
        or "response timeout expired" in blob
    )


async def answer_llm_html(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    """Try HTML (prompts use <b>), fall back to plain text if Telegram rejects it."""
    chunks = chunk_text(text)
    for i, chunk in enumerate(chunks):
        markup = reply_markup if i == len(chunks) - 1 else None
        try:
            await message.answer(chunk, parse_mode="HTML", reply_markup=markup)
        except TelegramBadRequest:
            logger.exception("answer_llm_html: HTML rejected, falling back to plain text")
            await message.answer(chunk, reply_markup=markup)


async def safe_edit_text(message: Message | None, text: str, **kwargs):
    """edit_text that treats 'message is not modified' as a no-op (double-tap / same screen)."""
    if message is None:
        logger.warning("safe_edit_text: message is None")
        return None
    try:
        return await message.edit_text(text, **kwargs)
    except TelegramBadRequest as e:
        if is_not_modified_error(e):
            logger.info("edit_text skipped: message is not modified")
            return None
        logger.exception("edit_text failed")
        raise


async def safe_edit_reply_markup(message: Message | None, reply_markup=None, **kwargs):
    """edit_reply_markup that ignores 'message is not modified' (double-tap toggles)."""
    if message is None:
        logger.warning("safe_edit_reply_markup: message is None")
        return None
    try:
        return await message.edit_reply_markup(reply_markup=reply_markup, **kwargs)
    except TelegramBadRequest as e:
        if is_not_modified_error(e):
            logger.info("edit_reply_markup skipped: message is not modified")
            return None
        logger.exception("edit_reply_markup failed")
        raise


async def safe_callback_answer(cb: CallbackQuery, *args, **kwargs) -> None:
    """Answer a callback; ignore already-answered / stale query errors."""
    try:
        await cb.answer(*args, **kwargs)
    except TelegramBadRequest as e:
        if is_not_modified_error(e) or is_callback_already_answered_error(e):
            logger.info("callback answer skipped: %s", e)
            return
        logger.exception("callback answer failed")
    except Exception:
        logger.exception("callback answer failed")

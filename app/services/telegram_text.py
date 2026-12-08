"""Send model output to Telegram without dying on broken HTML."""

from __future__ import annotations

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message

TELEGRAM_LIMIT = 4096


def chunk_text(text: str, limit: int = TELEGRAM_LIMIT) -> list[str]:
    if not text:
        return [""]
    return [text[i : i + limit] for i in range(0, len(text), limit)]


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
            await message.answer(chunk, reply_markup=markup)

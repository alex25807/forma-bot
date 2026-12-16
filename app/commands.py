"""Telegram Bot API command menu (left-side Menu button)."""

import logging

from aiogram import Bot
from aiogram.types import BotCommand, MenuButtonCommands

logger = logging.getLogger(__name__)

# Public user-facing commands only. Admin commands (/stats, /growth, …)
# stay callable by ID but must not appear in the default Menu list.
USER_BOT_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="calc", description="Рассчитать ориентир"),
    BotCommand(command="help", description="Как это работает"),
    BotCommand(command="myid", description="Мой Telegram ID"),
    BotCommand(command="deletedata", description="Удалить мои данные"),
]


async def setup_bot_menu(bot: Bot) -> None:
    """Register commands and the left Menu button. Never abort startup."""
    try:
        await bot.set_my_commands(USER_BOT_COMMANDS)
        await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
        logger.info("Telegram command menu configured")
    except Exception as exc:
        logger.warning("Не удалось настроить меню команд: %s", exc)

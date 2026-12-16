import asyncio
import logging
import os
from aiohttp import web
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramConflictError,
    TelegramNetworkError,
    TelegramUnauthorizedError,
)

from app.bot import bot, dp
from app.commands import setup_bot_menu
from app.config import settings
from app.services.storage_path import get_db_path, missing_persistent_storage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def health_handler(request):
    return web.Response(text="OK")


async def run_health_server():
    """Minimal HTTP server so systemd / the host can probe /health."""
    port = int(os.environ.get("PORT", 8080))
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("Health-check server listening on port %s", port)


async def main():
    logger.info("Starting bot in polling mode...")
    if not (settings.BOT_TOKEN or "").strip():
        logger.error(
            "BOT_TOKEN пустой. Задайте BOT_TOKEN в .env на Timeweb VDS "
            "(или в Variables, если ещё крутите Railway)."
        )
        raise SystemExit(1)
    if missing_persistent_storage():
        logger.error(
            "Railway без Volume: SQLite на эфемерном диске, редеплой сотрёт профили и оплаты. "
            "Добавьте Volume в сервис и задайте DATABASE_PATH (например /data/forma.db) "
            "или смонтируйте том в /data."
        )
        raise SystemExit(1)
    logger.info("SQLite database: %s", get_db_path())
    await run_health_server()
    try:
        me = await bot.get_me()
        logger.info("Telegram OK, logged in as @%s (id=%s)", me.username, me.id)
    except TelegramUnauthorizedError as e:
        logger.error(
            "Telegram отклонил токен (неверный или отозван BOT_TOKEN). Проверьте .env. %s",
            e,
        )
        raise SystemExit(1) from e
    except TelegramConflictError as e:
        logger.error(
            "Конфликт: уже запущен другой процесс long polling с этим BOT_TOKEN "
            "(Railway ещё не остановлен, второй systemd, локальный запуск или webhook). "
            "Остановите лишний. %s",
            e,
        )
        raise SystemExit(1) from e
    except TelegramNetworkError as e:
        logger.error(
            "Не удаётся подключиться к api.telegram.org (%s). "
            "Проверьте интернет, файрвол, VPN (в РФ Telegram API часто блокируется), DNS.",
            e,
        )
        raise SystemExit(1) from e
    except TelegramAPIError as e:
        logger.error("Ошибка Telegram API при getMe: %s", e)
        raise SystemExit(1) from e
    # Keep pending updates: dropping them on restart loses successful_payment
    # and leaves the user charged without a subscription.
    await bot.delete_webhook(drop_pending_updates=False)
    logger.info("Webhook cleared, starting polling (pending updates kept)")
    await setup_bot_menu(bot)
    await dp.start_polling(bot, handle_signals=True)


if __name__ == "__main__":
    asyncio.run(main())

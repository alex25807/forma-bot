from aiogram import Bot, Dispatcher

from app.config import settings
from app.handlers.start import router as start_router
from app.handlers.calc import router as calc_router
from app.handlers.daily import router as daily_router
from app.handlers.admin import router as admin_router
from app.handlers.payments import router as payments_router
from app.handlers.fitness import router as fitness_router
from app.handlers.challenge import router as challenge_router
from app.handlers.stories import router as stories_router
from app.middleware import CallbackSafetyMiddleware, ConsentMiddleware
from app.services.fsm_storage import SQLiteFSMStorage

bot = Bot(token=settings.BOT_TOKEN)
dp = Dispatcher(storage=SQLiteFSMStorage())

dp.message.middleware(ConsentMiddleware())
dp.callback_query.middleware(ConsentMiddleware())
dp.callback_query.middleware(CallbackSafetyMiddleware())

dp.include_router(admin_router)
dp.include_router(payments_router)
dp.include_router(fitness_router)
dp.include_router(challenge_router)
dp.include_router(stories_router)
dp.include_router(daily_router)
dp.include_router(calc_router)
dp.include_router(start_router)

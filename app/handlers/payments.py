"""Telegram Payments: subscription purchase via ЮKassa / Telegram Payments."""

import logging

from aiogram import Router, F
from aiogram.types import (
    CallbackQuery, Message,
    LabeledPrice, PreCheckoutQuery,
)

from app.config import settings
from app.services.billing import (
    PLAN_LABEL,
    can_purchase,
    format_rub,
    parse_invoice_payload,
    validate_pre_checkout,
)
from app.services.database import (
    a_apply_processed_payment as apply_processed_payment,
    a_get_subscription as get_subscription,
    a_get_user_plan as get_user_plan,
    a_is_whitelisted as is_whitelisted,
    a_log_growth_event as log_growth_event,
)
from app.keyboards import kb_payment_plans

logger = logging.getLogger(__name__)

router = Router()

PLAN_INFO = {
    "standard": {
        "title": "FORMA Стандарт",
        "description": (
            "Безлимитные меню, рецепты блюд, "
            "скачивание меню, экспорт истории"
        ),
        "price": settings.STANDARD_PRICE,
        "duration_days": 30,
    },
    "premium": {
        "title": "FORMA Премиум",
        "description": (
            "Всё из Стандарт + анализ фото еды, "
            "персональные рекомендации по фото"
        ),
        "price": settings.PREMIUM_PRICE,
        "duration_days": 30,
    },
}


def _price_map() -> dict[str, int]:
    return {
        "standard": PLAN_INFO["standard"]["price"],
        "premium": PLAN_INFO["premium"]["price"],
    }


@router.callback_query(F.data == "pay:choose")
async def choose_plan(cb: CallbackQuery):
    uid = cb.from_user.id

    plan = await get_user_plan(uid)
    is_admin = bool(settings.ADMIN_ID and uid == settings.ADMIN_ID)
    is_vip = await is_whitelisted(uid)
    test_mode = is_admin or is_vip

    await log_growth_event(uid, "pay_open", {"test_mode": test_mode, "plan": plan})

    if not settings.PAYMENT_PROVIDER_TOKEN:
        await cb.answer(
            "Оплата временно недоступна.\nОбратитесь к @admin",
            show_alert=True,
        )
        return

    sub = await get_subscription(uid)
    std = format_rub(PLAN_INFO["standard"]["price"])
    prem = format_rub(PLAN_INFO["premium"]["price"])

    header = (
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "   💎 <b>Тарифы FORMA</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
    )
    status = ""
    if plan != "free":
        exp = sub["expires_at"][:10] if sub and sub.get("expires_at") else "∞"
        status = (
            f"Сейчас: <b>{PLAN_LABEL.get(plan, plan)}</b> до {exp}\n"
            "Можно продлить текущий тариф или перейти на более высокий.\n\n"
        )
    test_hint = (
        "🧪 <b>Режим теста оплаты</b>\n"
        "У вас VIP/админ-доступ, поэтому покупка нужна только\n"
        "для проверки сценария выставления счёта и оплаты.\n"
        "<b>Важно:</b> списание реальное, если продолжить оплату.\n\n"
    ) if test_mode else ""

    await cb.message.answer(
        header + status + test_hint +
        f"🔹 <b>Стандарт — {std} ₽/мес</b>\n"
        "  ✅ Безлимитные меню на 3 дня\n"
        "  ✅ Выбор кухни (7+ вариантов)\n"
        "  ✅ Рецепты блюд с граммовками\n"
        "  ✅ Скачивание меню и рецептов\n"
        "  ✅ Фитнес-модуль (5-10 мин/день)\n"
        "  ✅ Экспорт истории в Excel\n\n"
        f"🔸 <b>Премиум — {prem} ₽/мес</b>\n"
        "  ✅ Всё из Стандарт\n"
        "  ✅ Анализ фото еды через AI\n"
        "  ✅ Подсчёт КБЖУ по фото\n"
        "  ✅ Персональные рекомендации\n"
        "  ✅ Приоритетная поддержка\n\n"
        "💡 <b>Преимущества от использования бота</b>\n"
        "  ✅ Экономит время: меню и рецепты — уже готовы\n"
        "  ✅ Снимает «что поесть?»: меньше срывов и хаоса\n"
        "  ✅ Даёт структуру: ориентир КБЖУ + трекинг прогресса\n"
        "  ✅ Поддерживает каждый день: утро/вечер, без давления\n"
        "  ✅ Помогает держаться курса дешевле, чем\n"
        "     1 тренировка в зале или 2-3 доставки еды в месяц\n\n"
        "🎁 <b>Бонусы после подключения</b>\n"
        "  В рамках акций/челленджей FORMA\n"
        "  могут открываться временные тесты\n"
        "  отдельных расширенных функций.\n\n"
        "<i>Оплата через Telegram · Безопасно</i>",
        parse_mode="HTML",
        reply_markup=kb_payment_plans(current_plan=plan),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pay:plan:"))
async def send_invoice(cb: CallbackQuery):
    plan_key = cb.data.split(":")[-1]
    info = PLAN_INFO.get(plan_key)
    if not info:
        await cb.answer("Неизвестный тариф", show_alert=True)
        return

    if not settings.PAYMENT_PROVIDER_TOKEN:
        await cb.answer("Оплата временно недоступна", show_alert=True)
        return

    sub = await get_subscription(cb.from_user.id)
    if not can_purchase(sub, plan_key):
        await cb.answer(
            "У вас уже Премиум. Продлите Премиум — Стандарт при активном Премиум недоступен.",
            show_alert=True,
        )
        return

    await log_growth_event(cb.from_user.id, "invoice_open", {"plan": plan_key})

    prices = [LabeledPrice(label=info["title"], amount=info["price"])]

    await cb.message.answer_invoice(
        title=info["title"],
        description=info["description"],
        payload=f"sub:{plan_key}:{info['duration_days']}",
        provider_token=settings.PAYMENT_PROVIDER_TOKEN,
        currency="RUB",
        prices=prices,
        start_parameter=f"forma-{plan_key}",
    )
    await cb.answer()


@router.pre_checkout_query()
async def process_pre_checkout(pre: PreCheckoutQuery):
    sub = await get_subscription(pre.from_user.id)
    ok, error = validate_pre_checkout(
        payload=pre.invoice_payload,
        currency=pre.currency,
        amount=pre.total_amount,
        prices=_price_map(),
        current=sub,
    )
    if not ok:
        logger.warning(
            "Pre-checkout rejected user=%s payload=%s amount=%s: %s",
            pre.from_user.id, pre.invoice_payload, pre.total_amount, error,
        )
        await pre.answer(ok=False, error_message=error)
        return
    await pre.answer(ok=True)


@router.message(F.successful_payment)
async def process_payment(m: Message):
    payment = m.successful_payment
    payload = payment.invoice_payload
    parsed = parse_invoice_payload(payload)
    if not parsed:
        logger.error(
            "Paid but payload is unusable: user=%s payload=%s charge=%s",
            m.from_user.id, payload, payment.telegram_payment_charge_id,
        )
        await m.answer(
            "Оплата прошла, но не удалось распознать тариф.\n"
            "Напишите в поддержку и приложите это сообщение — доступ выдадим вручную.",
        )
        return

    plan_key, days = parsed
    uid = m.from_user.id
    result = await apply_processed_payment(
        user_id=uid,
        telegram_charge_id=payment.telegram_payment_charge_id,
        provider_charge_id=payment.provider_payment_charge_id,
        paid_plan=plan_key,
        days=days,
        amount=payment.total_amount,
        currency=payment.currency,
        payload=payload,
    )

    plan_label = PLAN_LABEL.get(result["plan"], result["plan"])
    expires = result["expires_at"][:10]
    if result["duplicate"]:
        await m.answer(
            f"✅ Подписка «{plan_label}» уже активна.\n\n"
            f"Действует до: {expires}",
            parse_mode="HTML",
        )
        logger.info(
            "Payment duplicate ignored: user=%s plan=%s charge=%s",
            uid, result["plan"], payment.telegram_payment_charge_id,
        )
        return

    if plan_key != result["plan"]:
        verb = "обновлена"
    else:
        verb = "активирована"
    await log_growth_event(
        uid,
        "pay_success",
        {
            "plan": result["plan"],
            "paid_plan": plan_key,
            "amount": payment.total_amount,
            "currency": payment.currency,
        },
    )
    await m.answer(
        f"🎉 <b>Подписка «{plan_label}» {verb}!</b>\n\n"
        f"Действует до: {expires}\n\n"
        "Спасибо, что выбрали FORMA!\n"
        "Вернитесь в главное меню и выберите действие 👇",
        parse_mode="HTML",
    )
    logger.info(
        "Payment: user=%s paid=%s active=%s amount=%s until=%s",
        uid, plan_key, result["plan"], payment.total_amount, expires,
    )

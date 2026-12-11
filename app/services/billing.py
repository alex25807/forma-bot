"""Paid-plan rules used by invoices, pre-checkout and successful_payment."""

from __future__ import annotations

from datetime import datetime, timedelta

PAID_PLANS = ("standard", "premium")
PLAN_RANK = {"free": 0, "standard": 1, "premium": 2}
PLAN_LABEL = {"standard": "Стандарт", "premium": "Премиум"}


def format_rub(kopecks: int) -> str:
    """Human-readable ruble amount from Telegram's integer kopecks."""
    if kopecks % 100 == 0:
        return str(kopecks // 100)
    return f"{kopecks / 100:.2f}".replace(".", ",")


def parse_invoice_payload(payload: str | None) -> tuple[str, int] | None:
    parts = (payload or "").split(":")
    if len(parts) < 3 or parts[0] != "sub":
        return None
    plan = parts[1]
    if plan not in PAID_PLANS:
        return None
    try:
        days = int(parts[2])
    except ValueError:
        return None
    if days <= 0 or days > 366:
        return None
    return plan, days


def _active_paid_plan(current: dict | None, now: datetime) -> tuple[str, datetime | None]:
    if not current:
        return "free", None
    plan = current.get("plan") or "free"
    if plan not in PAID_PLANS:
        return "free", None
    raw = current.get("expires_at")
    if not raw:
        return plan, None
    try:
        expires = datetime.fromisoformat(raw)
    except ValueError:
        return "free", None
    if expires <= now:
        return "free", expires
    return plan, expires


def can_purchase(current: dict | None, paid_plan: str, now: datetime | None = None) -> bool:
    """Whether we should offer / accept an invoice for this plan."""
    if paid_plan not in PAID_PLANS:
        return False
    now = now or datetime.now()
    current_plan, _ = _active_paid_plan(current, now)
    if current_plan == "premium" and paid_plan == "standard":
        return False
    return True


def compute_next_subscription(
    current: dict | None,
    paid_plan: str,
    days: int,
    now: datetime | None = None,
) -> tuple[str, str]:
    """
    Plan + expiry after a successful charge.

    Extends from the later of now and the current expiry. An upgrade to a
    higher plan keeps remaining paid time. A cheaper plan paid while Premium
    is still active does not downgrade — remaining Premium is extended.
    """
    now = now or datetime.now()
    if paid_plan not in PAID_PLANS:
        paid_plan = "standard"
    days = max(1, min(int(days), 366))

    current_plan, current_exp = _active_paid_plan(current, now)
    if PLAN_RANK.get(paid_plan, 0) >= PLAN_RANK.get(current_plan, 0):
        new_plan = paid_plan
    else:
        new_plan = current_plan or paid_plan

    base = now
    if current_exp and current_exp > now:
        base = current_exp
    return new_plan, (base + timedelta(days=days)).isoformat()


def validate_pre_checkout(
    payload: str | None,
    currency: str | None,
    amount: int | None,
    prices: dict[str, int],
    current: dict | None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    parsed = parse_invoice_payload(payload)
    if not parsed:
        return False, "Некорректный платёж. Начните оплату заново из тарифов."
    plan, _days = parsed
    if (currency or "").upper() != "RUB":
        return False, "Поддерживается только оплата в рублях."
    expected = prices.get(plan)
    if expected is None or amount != expected:
        return False, "Сумма не совпадает с тарифом. Начните оплату заново."
    if not can_purchase(current, plan, now=now):
        return False, "У вас уже Премиум. Продлите Премиум — Стандарт при активном Премиум недоступен."
    return True, ""

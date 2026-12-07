"""Menu-completion rules for the 3-day challenge.

Day 1 requires a menu generated after that step started. Days 2 and 3 reuse
the same 3-day menu — they must not demand a newer generation.
"""

from __future__ import annotations

from datetime import datetime

DAY1_MENU_STEP = "d1_menu_pending"


def has_required_menu(
    step: str,
    menu_created_at: str | None,
    step_updated_at: str | None,
) -> bool:
    if not menu_created_at:
        return False
    if step != DAY1_MENU_STEP:
        return True
    if not step_updated_at:
        return True
    try:
        created = datetime.fromisoformat(menu_created_at)
        since = datetime.fromisoformat(step_updated_at)
    except ValueError:
        return True
    return created >= since


def missing_menu_alert(step: str) -> str:
    if step == DAY1_MENU_STEP:
        return "Сначала получите меню на 3 дня для текущего шага 📋"
    return "Сначала получите меню на 3 дня (кнопка на Дне 1) 📋"

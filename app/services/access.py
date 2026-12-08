"""Access control: free / standard / premium.

`is_subscribed` in the database means «есть в таблице рассылки после /start»,
not a paid plan. Paid checks go through has_standard_access / has_premium_access.
"""

from app.services.database import (
    a_get_last_menu as get_last_menu,
    a_has_standard_access as has_standard_access,
)
from app.services.llm import is_usable_menu_text

MENU_PERIOD = 3
MAX_DISH_NAME_LEN = 80


async def can_recipe(user_id: int) -> bool:
    """Recipes require standard+ or whitelist."""
    return await has_standard_access(user_id)


async def can_export(user_id: int) -> bool:
    """Export (Excel + save chart) requires standard+ or whitelist."""
    return await has_standard_access(user_id)


async def can_download_menu(user_id: int) -> bool:
    """Download menu as file requires standard+."""
    return await has_standard_access(user_id)


def can_view_chart(user_id: int) -> bool:
    """Everyone can view the progress chart in the bot."""
    return True


def can_show_renew_menu(
    *,
    plan: str,
    has_profile: bool,
    days_since: int | None,
    period: int = MENU_PERIOD,
) -> bool:
    """Renew button: paid plan only. Mailing-list `is_subscribed` is not enough."""
    return bool(
        has_profile
        and plan != "free"
        and days_since is not None
        and days_since >= period
    )


async def can_generate_menu(user_id: int) -> bool:
    """Free plan: one successful menu. A saved LLM error stub does not consume the quota."""
    if await has_standard_access(user_id):
        return True
    last = await get_last_menu(user_id)
    if not last:
        return True
    return not is_usable_menu_text(last.get("menu_text"))

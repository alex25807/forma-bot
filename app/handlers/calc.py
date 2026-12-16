import asyncio
import logging

from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.filters import StateFilter

from app.states import (
    CalcForm,
    RecipeForm,
    DailyForm,
    WeightForm,
    ReviewForm,
    PhotoForm,
    FitnessForm,
    ChallengeForm,
)
from aiogram.types import BufferedInputFile

from app.keyboards import (
    kb_gender,
    kb_activity,
    kb_after_recipe,
    kb_target,
    kb_goal_weight_skip,
    kb_restrictions,
    kb_restrictions_done,
    kb_food_prefs,
    kb_food_prefs_done,
    kb_cuisine,
    kb_cuisine_done,
    CUISINE_LABELS,
    kb_soup_pref,
    kb_menu_confirm,
    kb_accelerate,
    kb_accelerate_level,
    kb_after_menu,
    kb_start,
    kb_cancel_inline,
    kb_post_menu_upsell,
    kb_locked_offer,
    RESTRICTION_LABELS,
    FOOD_PREF_LABELS,
)
from app.services.nutrition import compute_kbju
from app.services.llm import chat_completion
from app.services.access import (
    MAX_DISH_NAME_LEN,
    can_generate_menu,
    can_recipe,
    can_show_renew_menu,
)
from app.services.export import (
    USER_DOWNLOAD_FAIL,
    ExportFile,
    MenuExportError,
    build_menu_export,
    build_recipe_export,
)
from app.services.telegram_text import (
    answer_llm_html,
    safe_edit_reply_markup,
    safe_edit_text,
)
from app.services.database import (
    a_is_subscribed as is_subscribed,
    a_get_profile as get_profile,
    a_get_menu_count as get_menu_count,
    a_days_since_last_menu as days_since_last_menu,
    a_save_profile as save_profile,
    a_save_menu as save_menu,
    a_get_latest_weight as get_latest_weight,
    a_get_last_menu as get_last_menu,
    a_has_standard_access as has_standard_access,
    a_get_user_plan as get_user_plan,
    a_is_newbie_mode as is_newbie_mode,
    a_log_growth_event as log_growth_event,
    a_set_profile_soup_pref as set_profile_soup_pref,
    a_get_challenge_state as get_challenge_state,
)
from app.prompts import MENU_SYSTEM_SOUP, MENU_SYSTEM_NO_SOUP, RECIPE_SYSTEM

logger = logging.getLogger(__name__)

router = Router()

MENU_PERIOD = 3


async def _kb(user_id: int):
    sub = await is_subscribed(user_id)
    profile = await get_profile(user_id)
    has_profile = profile is not None
    plan = await get_user_plan(user_id)
    days = await days_since_last_menu(user_id)
    can_renew = can_show_renew_menu(
        plan=plan, has_profile=has_profile, days_since=days, period=MENU_PERIOD
    )
    newbie = await is_newbie_mode(user_id)
    return kb_start(sub, has_profile, can_renew, plan=plan, newbie_mode=newbie)

GENDER_LABEL = {"male": "мужской", "female": "женский"}
ACTIVITY_LABEL = {
    "sedentary": "сидячий",
    "light": "лёгкая",
    "moderate": "умеренная",
    "high": "высокая",
    "very_high": "очень высокая",
}
TARGET_LABEL = {"cut": "снижение", "maintain": "поддержание", "gain": "набор"}

EXERCISE_LEVELS = {
    "easy": ("🌱 Мягкий старт", 100),
    "medium": ("🚶 Умеренно", 160),
    "active": ("💪 Уверенно", 220),
}

PREF_KEYWORDS = {
    "meat": ["говя", "свин", "теля", "барани", "мясо"],
    "poultry": ["кур", "индей", "утк", "птиц"],
    "fish": ["рыб", "лосос", "тунец", "треск", "хек", "скумбр", "семг"],
    "potato": ["картоф", "пюре"],
    "pasta": ["макарон", "паста", "спагет", "фетуч", "пенне", "лапш"],
    "cereals": ["греч", "рис", "овся", "булгур", "перлов", "пшен", "киноа"],
    "vegs": ["овощ", "салат", "огур", "помид", "кабач", "брокколи", "морков"],
    "fruits": ["фрукт", "яблок", "банан", "груш", "ягод", "апельсин", "киви"],
    "coffee": ["кофе", "латте", "капуч", "эспрессо"],
    "tea": ["чай", "улун", "пуэр", "зеленый чай", "черный чай"],
    "compot": ["компот", "сок", "морс"],
    "kefir": ["кефир", "ряженк"],
    "tvorog": ["творог", "йогурт", "сырок"],
    "milk": ["молок", "какао"],
}


def _apply_acceleration_strategy(
    base_calories: int,
    exercise_kcal: int,
    gender: str,
    target: str,
) -> tuple[int, int]:
    """Variant C: exercise adds deficit, menu adjusts moderately for comfort."""
    if target != "cut" or exercise_kcal <= 0:
        return base_calories, 0
    floor = 1200 if gender == "female" else 1400
    delta = int(exercise_kcal * 0.30)
    adjusted = max(base_calories - delta, floor)
    return adjusted, base_calories - adjusted


def _build_cuisine_prompt(cuisine: list[str]) -> str:
    """Convert cuisine list into a prompt line for LLM."""
    if not cuisine or cuisine == ["any"]:
        return ""
    labels = [CUISINE_LABELS.get(c, c) for c in cuisine]
    return f"Предпочитаемая кухня: {', '.join(labels)}. Приоритет блюдам этих кухонь.\n"


def _build_prefs_prompt(food_prefs: list[str]) -> str:
    """Convert food_prefs list into a human-readable prompt line for LLM."""
    if not food_prefs or food_prefs == ["all"]:
        return "Предпочтения по продуктам: без особых предпочтений, всё подходит."
    labels = []
    for p in food_prefs:
        if p in FOOD_PREF_LABELS:
            labels.append(FOOD_PREF_LABELS[p].split(" ", 1)[1])
        else:
            labels.append(p)
    return (
        "Предпочтения по продуктам (ОБЯЗАТЕЛЬНО учитывать — "
        "включать эти продукты в меню приоритетно): " + ", ".join(labels) + "."
    )


def _build_prefs_exclusion_prompt(food_prefs: list[str]) -> str:
    """Build an exclusion guard: avoid non-selected predefined product groups."""
    if not food_prefs or food_prefs == ["all"]:
        return ""
    selected_keys = [p for p in food_prefs if p in FOOD_PREF_LABELS]
    if not selected_keys:
        return ""
    excluded = [k for k in FOOD_PREF_LABELS.keys() if k not in selected_keys]
    if not excluded:
        return ""
    excluded_labels = [FOOD_PREF_LABELS[k].split(" ", 1)[1] for k in excluded]
    return (
        "СТРОГОЕ ПРАВИЛО: не включайте в меню продукты из невыбранных групп: "
        + ", ".join(excluded_labels)
        + ". Исключения допустимы только для минимального количества базовых ингредиентов/приправ."
    )


def _detect_disallowed_groups(menu_text: str, food_prefs: list[str]) -> list[str]:
    """Detect non-selected predefined groups in generated menu text."""
    if not food_prefs or food_prefs == ["all"]:
        return []
    selected_keys = {p for p in food_prefs if p in FOOD_PREF_LABELS}
    if not selected_keys:
        return []
    text = menu_text.lower()
    bad: list[str] = []
    for key, keywords in PREF_KEYWORDS.items():
        if key in selected_keys:
            continue
        if any(word in text for word in keywords):
            bad.append(key)
    return bad


def _format_selected_restrictions(selected: list[str]) -> str:
    if not selected:
        return ""
    labels = []
    for r in selected:
        if r in RESTRICTION_LABELS:
            labels.append(RESTRICTION_LABELS[r])
        else:
            labels.append(f"✏️ {r}")
    return ", ".join(labels)


# ── Отмена ────────────────────────────────────────────────────────

@router.message(
    CommandStart(),
    StateFilter(
        CalcForm.gender,
        CalcForm.height,
        CalcForm.weight,
        CalcForm.age,
        CalcForm.activity,
        CalcForm.target,
        CalcForm.goal_weight,
        CalcForm.restrictions,
        CalcForm.restrictions_detail,
        CalcForm.accelerate,
        CalcForm.accelerate_level,
        CalcForm.food_prefs,
        CalcForm.food_prefs_custom,
        CalcForm.cuisine,
        CalcForm.cuisine_custom,
        CalcForm.soup_pref,
        CalcForm.menu_confirm,
        RecipeForm.dish_name,
        DailyForm.food_log,
        WeightForm.weight,
        ReviewForm.text,
        PhotoForm.waiting,
        FitnessForm.level,
        ChallengeForm.final_feedback,
    ),
)
@router.message(
    F.text.in_({"↩️ Возврат в главное меню", "🏠 Старт"}),
    StateFilter(
        CalcForm.gender,
        CalcForm.height,
        CalcForm.weight,
        CalcForm.age,
        CalcForm.activity,
        CalcForm.target,
        CalcForm.goal_weight,
        CalcForm.restrictions,
        CalcForm.restrictions_detail,
        CalcForm.accelerate,
        CalcForm.accelerate_level,
        CalcForm.food_prefs,
        CalcForm.food_prefs_custom,
        CalcForm.cuisine,
        CalcForm.cuisine_custom,
        CalcForm.soup_pref,
        CalcForm.menu_confirm,
        RecipeForm.dish_name,
        DailyForm.food_log,
        WeightForm.weight,
        ReviewForm.text,
        PhotoForm.waiting,
        FitnessForm.level,
        ChallengeForm.final_feedback,
    ),
)
async def restart_from_calc_state(m: Message, state: FSMContext):
    """Make /start always recover from interrupted calc/recipe text states."""
    await state.clear()
    await m.answer(
        "Предыдущий ввод сброшен ✅\n"
        "Возвращаю в главное меню.",
    )
    await m.answer(
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "       <b>F O R M A</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Выберите действие 👇",
        parse_mode="HTML",
        reply_markup=await _kb(m.from_user.id),
    )


@router.callback_query(F.data == "calc:cancel")
async def cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_text(cb.message, "Расчёт отменён.")
    await cb.message.answer(
        "━━━━━━━━━━━━━━━━━━━━━\n"
        "       <b>F O R M A</b>\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Выберите действие 👇",
        parse_mode="HTML",
        reply_markup=await _kb(cb.from_user.id),
    )
    await cb.answer()


@router.callback_query(F.data == "calc:edit_restart")
async def edit_restart(cb: CallbackQuery, state: FSMContext):
    """Restart profile questionnaire to quickly correct input mistakes."""
    await state.clear()
    await state.set_state(CalcForm.gender)
    await safe_edit_text(cb.message, 
        "📊 <b>Исправление данных</b>\n\n"
        "Давайте быстро введём анкету заново.\n"
        "Укажите ваш пол:",
        parse_mode="HTML",
        reply_markup=kb_gender(),
    )
    await cb.answer()


# ── Шаг 1: Пол ───────────────────────────────────────────────────

@router.callback_query(F.data == "main:calc")
async def calc_start(cb: CallbackQuery, state: FSMContext):
    # Quota is for generating a menu, not for recalculating KBJU / editing the profile.
    await state.set_state(CalcForm.gender)
    await safe_edit_text(cb.message, 
        "📊 <b>Расчёт ориентира</b>\n\n"
        "Укажите ваш пол:",
        parse_mode="HTML",
        reply_markup=kb_gender(),
    )
    await cb.answer()


@router.callback_query(CalcForm.gender, F.data.startswith("gender:"))
async def set_gender(cb: CallbackQuery, state: FSMContext):
    gender = cb.data.split(":")[1]
    await state.update_data(gender=gender)
    await state.set_state(CalcForm.height)

    label = "👨 Мужской" if gender == "male" else "👩 Женский"
    await safe_edit_text(cb.message, f"Пол: {label} ✓")
    await cb.message.answer(
        "Укажите <b>рост</b> в см\n<i>например: 175</i>",
        parse_mode="HTML",
        reply_markup=kb_cancel_inline(),
    )
    await cb.answer()


# ── Шаг 2: Рост ──────────────────────────────────────────────────

@router.message(CalcForm.height)
async def set_height(m: Message, state: FSMContext):
    try:
        height = float(m.text.replace(",", "."))
        if not (100 <= height <= 250):
            raise ValueError
    except (ValueError, AttributeError):
        await m.answer("Введите число от 100 до 250.\n<i>Например: 175</i>", parse_mode="HTML")
        return
    await state.update_data(height=height)
    await state.set_state(CalcForm.weight)
    await m.answer(
        "Укажите <b>вес</b> в кг\n<i>например: 70</i>",
        parse_mode="HTML",
        reply_markup=kb_cancel_inline(),
    )


# ── Шаг 3: Вес ───────────────────────────────────────────────────

@router.message(CalcForm.weight)
async def set_weight(m: Message, state: FSMContext):
    try:
        weight = float(m.text.replace(",", "."))
        if not (30 <= weight <= 300):
            raise ValueError
    except (ValueError, AttributeError):
        await m.answer("Введите число от 30 до 300.\n<i>Например: 70</i>", parse_mode="HTML")
        return
    await state.update_data(weight=weight)
    await state.set_state(CalcForm.age)
    await m.answer(
        "Укажите <b>возраст</b> (полных лет)\n<i>например: 30</i>",
        parse_mode="HTML",
        reply_markup=kb_cancel_inline(),
    )


# ── Шаг 4: Возраст ───────────────────────────────────────────────

@router.message(CalcForm.age)
async def set_age(m: Message, state: FSMContext):
    try:
        age = int(m.text)
        if not (14 <= age <= 100):
            raise ValueError
    except (ValueError, AttributeError):
        await m.answer("Введите число от 14 до 100.\n<i>Например: 30</i>", parse_mode="HTML")
        return
    await state.update_data(age=age)
    await state.set_state(CalcForm.activity)
    await m.answer(
        "Выберите уровень <b>активности</b>:",
        parse_mode="HTML",
        reply_markup=kb_activity(),
    )


# ── Шаг 5: Активность ────────────────────────────────────────────

@router.callback_query(CalcForm.activity, F.data.startswith("act:"))
async def set_activity(cb: CallbackQuery, state: FSMContext):
    activity = cb.data.split(":")[1]
    await state.update_data(activity=activity)
    await state.set_state(CalcForm.target)

    await safe_edit_text(cb.message, f"Активность: {ACTIVITY_LABEL[activity]} ✓")
    await cb.message.answer(
        "Какая у вас <b>цель</b>?",
        parse_mode="HTML",
        reply_markup=kb_target(),
    )
    await cb.answer()


# ── Шаг 6: Цель ──────────────────────────────────────────────────

@router.callback_query(CalcForm.target, F.data.startswith("target:"))
async def set_target(cb: CallbackQuery, state: FSMContext):
    target = cb.data.split(":")[1]
    await state.update_data(target=target, restrictions=[])
    await state.set_state(CalcForm.goal_weight)

    await safe_edit_text(cb.message, f"Цель: {TARGET_LABEL[target]} ✓")

    if target == "maintain":
        hint = "Если хотите зафиксировать желаемый вес — введите его.\nИначе нажмите <b>«Пропустить»</b>."
    elif target == "cut":
        hint = "Какой вес вы хотите достичь?\n<i>Например: 65</i>\n\nИли нажмите <b>«Пропустить»</b>."
    else:
        hint = "Какой вес вы хотите набрать?\n<i>Например: 80</i>\n\nИли нажмите <b>«Пропустить»</b>."

    await cb.message.answer(
        f"🎯 <b>Желаемый результат</b>\n\n{hint}",
        parse_mode="HTML",
        reply_markup=kb_goal_weight_skip(),
    )
    await cb.answer()


# ── Шаг 6b: Желаемый вес ────────────────────────────────────────

@router.message(CalcForm.goal_weight)
async def set_goal_weight(m: Message, state: FSMContext):
    try:
        goal = float(m.text.replace(",", "."))
        if not (30 <= goal <= 300):
            raise ValueError
    except (ValueError, AttributeError):
        await m.answer("Введите число от 30 до 300.\n<i>Например: 65</i>", parse_mode="HTML")
        return

    await state.update_data(goal_weight=goal)
    await state.set_state(CalcForm.restrictions)
    await m.answer(
        f"🎯 Желаемый вес: <b>{goal}</b> кг ✓\n\n"
        "⚕️ <b>Есть ли ограничения по здоровью?</b>\n\n"
        "Выберите все подходящие.\n"
        "Когда закончите — нажмите <b>«Готово»</b>.",
        parse_mode="HTML",
        reply_markup=kb_restrictions(),
    )


@router.callback_query(CalcForm.goal_weight, F.data == "goal:skip")
async def skip_goal_weight(cb: CallbackQuery, state: FSMContext):
    await state.update_data(goal_weight=None)
    await state.set_state(CalcForm.restrictions)

    await safe_edit_text(cb.message, "🎯 Желаемый вес: <i>не указан</i> ✓", parse_mode="HTML")
    await cb.message.answer(
        "⚕️ <b>Есть ли ограничения по здоровью?</b>\n\n"
        "Выберите все подходящие.\n"
        "Когда закончите — нажмите <b>«Готово»</b>.",
        parse_mode="HTML",
        reply_markup=kb_restrictions(),
    )
    await cb.answer()


# ── Шаг 7: Ограничения (множественный выбор) ─────────────────────

@router.callback_query(CalcForm.restrictions, F.data == "restr:none")
async def no_restrictions(cb: CallbackQuery, state: FSMContext):
    await state.update_data(restrictions=[])
    await _after_restrictions(cb, state)


@router.callback_query(CalcForm.restrictions, F.data == "restr:done")
async def restrictions_done(cb: CallbackQuery, state: FSMContext):
    await _after_restrictions(cb, state)


@router.callback_query(CalcForm.restrictions, F.data == "restr:custom")
async def custom_restriction(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CalcForm.restrictions_detail)
    await safe_edit_text(cb.message, 
        "✏️ Напишите ваши ограничения текстом.\n"
        "<i>Например: аллергия на орехи, вегетарианство</i>",
        parse_mode="HTML",
    )
    await cb.answer()


@router.callback_query(CalcForm.restrictions, F.data.startswith("restr:"))
async def toggle_restriction(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[1]
    data = await state.get_data()
    selected: list = data.get("restrictions", [])

    if key in selected:
        selected.remove(key)
    else:
        selected.append(key)

    await state.update_data(restrictions=selected)

    summary = _format_selected_restrictions(selected)
    text = (
        "⚕️ <b>Ограничения по здоровью</b>\n\n"
        f"Выбрано: {summary}\n\n"
        "Нажмите ещё или <b>«Готово»</b>."
    ) if selected else (
        "⚕️ <b>Есть ли ограничения по здоровью?</b>\n\n"
        "Выберите все подходящие.\n"
        "Когда закончите — нажмите <b>«Готово»</b>."
    )

    kb = kb_restrictions_done() if selected else kb_restrictions()
    await safe_edit_text(cb.message, text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


# ── Шаг 7b: Ввод своих ограничений текстом ───────────────────────

@router.message(CalcForm.restrictions_detail)
async def set_custom_restriction(m: Message, state: FSMContext):
    data = await state.get_data()
    selected: list = data.get("restrictions", [])
    selected.append(m.text.strip())
    await state.update_data(restrictions=selected)
    await state.set_state(CalcForm.restrictions)

    summary = _format_selected_restrictions(selected)
    await m.answer(
        f"⚕️ <b>Ограничения по здоровью</b>\n\n"
        f"Выбрано: {summary}\n\n"
        "Добавьте ещё или нажмите <b>«Готово»</b>.",
        parse_mode="HTML",
        reply_markup=kb_restrictions_done(),
    )


async def _after_restrictions(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    is_low_activity = data.get("activity") in ("sedentary", "light")
    if data.get("target") != "cut" or not is_low_activity:
        await state.update_data(accel_enabled=False, exercise_level=None, exercise_kcal=0)
        await _ask_food_prefs(cb, state)
        return

    await state.set_state(CalcForm.accelerate)
    await cb.message.answer(
        "🚀 <b>Ускорить результат?</b>\n\n"
        "Можно добавить мягкую активность\n"
        "на 5-10 минут в день.\n\n"
        "Мы учтём примерный расход калорий\n"
        "при расчёте меню (вариант C: без перегиба).",
        parse_mode="HTML",
        reply_markup=kb_accelerate(),
    )
    await cb.answer()


@router.callback_query(CalcForm.accelerate, F.data == "accel:no")
async def accel_no(cb: CallbackQuery, state: FSMContext):
    await state.update_data(accel_enabled=False, exercise_level=None, exercise_kcal=0)
    await safe_edit_text(cb.message, "🙂 Ускорение: комфортный режим ✓")
    await _ask_food_prefs(cb, state)


@router.callback_query(CalcForm.accelerate, F.data == "accel:yes")
async def accel_yes(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CalcForm.accelerate_level)
    await safe_edit_text(cb.message, 
        "Выберите уровень активности для ускорения:\n"
        "<i>При подборе будем бережно учитывать ограничения по здоровью.</i>",
        parse_mode="HTML",
        reply_markup=kb_accelerate_level(),
    )
    await cb.answer()


@router.callback_query(CalcForm.accelerate_level, F.data.startswith("accel_level:"))
async def accel_level(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[1]
    level_label, kcal = EXERCISE_LEVELS.get(key, EXERCISE_LEVELS["easy"])
    await state.update_data(accel_enabled=True, exercise_level=key, exercise_kcal=kcal)
    await safe_edit_text(cb.message, f"{level_label} ✓\nПримерный расход: ~{kcal} ккал/день")
    await _ask_food_prefs(cb, state)


# ── Шаг 8: Предпочтения по продуктам ─────────────────────────────

async def _ask_food_prefs(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    restrictions = data.get("restrictions", [])
    summary = _format_selected_restrictions(restrictions) if restrictions else "нет"
    await safe_edit_text(cb.message, f"Ограничения: {summary} ✓")

    await state.update_data(food_prefs=[])
    await state.set_state(CalcForm.food_prefs)
    await cb.message.answer(
        "🍽 <b>Предпочтения по продуктам</b>\n\n"
        "Выберите, что вы любите и хотите\n"
        "видеть в меню. Нажимайте на кнопки —\n"
        "выбранные отметятся ✅\n\n"
        "Невыбранные группы я постараюсь\n"
        "не включать в меню.\n\n"
        "Или нажмите <b>«Всё подходит»</b>.",
        parse_mode="HTML",
        reply_markup=kb_food_prefs(),
    )
    await cb.answer()


def _format_food_prefs(selected: list[str]) -> str:
    labels = []
    for p in selected:
        if p in FOOD_PREF_LABELS:
            labels.append(FOOD_PREF_LABELS[p])
        else:
            labels.append(f"✏️ {p}")
    return ", ".join(labels)


@router.callback_query(CalcForm.food_prefs, F.data == "pref:all")
async def food_prefs_all(cb: CallbackQuery, state: FSMContext):
    await state.update_data(food_prefs=["all"])
    await _ask_cuisine(cb, state)


@router.callback_query(CalcForm.food_prefs, F.data == "pref:done")
async def food_prefs_done(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = data.get("food_prefs", [])
    await _ask_cuisine(cb, state)


@router.callback_query(CalcForm.food_prefs, F.data == "pref:custom")
async def food_prefs_custom(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CalcForm.food_prefs_custom)
    await safe_edit_text(cb.message, 
        "✏️ Напишите ваши предпочтения текстом.\n"
        "<i>Например: люблю индейку, не ем свинину,\n"
        "утром обязательно кофе с молоком</i>",
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(CalcForm.food_prefs_custom)
async def set_food_prefs_custom(m: Message, state: FSMContext):
    data = await state.get_data()
    selected: list = data.get("food_prefs", [])
    selected.append(m.text.strip())
    await state.update_data(food_prefs=selected)
    await state.set_state(CalcForm.food_prefs)

    summary = _format_food_prefs(selected)
    await m.answer(
        f"🍽 <b>Предпочтения</b>\n\n"
        f"Выбрано: {summary}\n\n"
        "Добавьте ещё или нажмите <b>«Готово»</b>.",
        parse_mode="HTML",
        reply_markup=kb_food_prefs_done(selected),
    )


@router.callback_query(CalcForm.food_prefs, F.data.startswith("pref:"))
async def toggle_food_pref(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[1]
    data = await state.get_data()
    selected: list = data.get("food_prefs", [])

    if key in selected:
        selected.remove(key)
    else:
        selected.append(key)

    await state.update_data(food_prefs=selected)

    if selected:
        summary = _format_food_prefs(selected)
        text = (
            f"🍽 <b>Предпочтения</b>\n\n"
            f"Выбрано: {summary}\n\n"
            "Нажмите ещё или <b>«Готово»</b>."
        )
        kb = kb_food_prefs_done(selected)
    else:
        text = (
            "🍽 <b>Предпочтения по продуктам</b>\n\n"
            "Выберите, что вы любите и хотите\n"
            "видеть в меню.\n\n"
            "Или нажмите <b>«Всё подходит»</b>."
        )
        kb = kb_food_prefs(selected)

    await safe_edit_text(cb.message, text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


# ── Шаг 6.5: Предпочитаемая кухня ─────────────────────────────────

async def _ask_cuisine(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CalcForm.cuisine)
    await cb.message.answer(
        "🍽 <b>Предпочитаемая кухня</b>\n\n"
        "Выберите одну или несколько кухонь.\n"
        "Меню будет составлено с акцентом\n"
        "на блюда выбранных кухонь.",
        parse_mode="HTML",
        reply_markup=kb_cuisine(),
    )
    await cb.answer()


@router.callback_query(CalcForm.cuisine, F.data == "cuisine:any")
async def cuisine_any(cb: CallbackQuery, state: FSMContext):
    await state.update_data(cuisine=["any"])
    data = await state.get_data()
    prefs = data.get("food_prefs", [])
    summary = _format_food_prefs(prefs) if prefs and prefs != ["all"] else "всё подходит"
    await _show_kbju(cb, state, prefs_summary=summary)


@router.callback_query(CalcForm.cuisine, F.data == "cuisine:done")
async def cuisine_done(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = data.get("cuisine", [])
    prefs = data.get("food_prefs", [])
    summary = _format_food_prefs(prefs) if prefs and prefs != ["all"] else "всё подходит"
    await _show_kbju(cb, state, prefs_summary=summary)


@router.callback_query(CalcForm.cuisine, F.data == "cuisine:custom")
async def cuisine_custom(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CalcForm.cuisine_custom)
    await safe_edit_text(cb.message, 
        "✏️ Напишите предпочитаемую кухню.\n"
        "<i>Например: узбекская, мексиканская,\n"
        "средиземноморская</i>",
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(CalcForm.cuisine_custom)
async def set_cuisine_custom(m: Message, state: FSMContext):
    data = await state.get_data()
    selected: list = data.get("cuisine", [])
    selected.append(m.text.strip())
    await state.update_data(cuisine=selected)
    await state.set_state(CalcForm.cuisine)
    labels = [CUISINE_LABELS.get(c, c) for c in selected]
    await m.answer(
        f"🍽 <b>Кухня</b>\n\nВыбрано: {', '.join(labels)}\n\n"
        "Добавьте ещё или нажмите <b>«Готово»</b>.",
        parse_mode="HTML",
        reply_markup=kb_cuisine_done(selected),
    )


@router.callback_query(CalcForm.cuisine, F.data.startswith("cuisine:"))
async def toggle_cuisine(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":")[1]
    data = await state.get_data()
    selected: list = data.get("cuisine", [])
    if key in selected:
        selected.remove(key)
    else:
        selected.append(key)
    await state.update_data(cuisine=selected)

    if selected:
        await safe_edit_reply_markup(cb.message, reply_markup=kb_cuisine_done(selected))
    else:
        await safe_edit_reply_markup(cb.message, reply_markup=kb_cuisine())
    await cb.answer()


# ── Показ КБЖУ ───────────────────────────────────────────────────

async def _show_kbju(cb: CallbackQuery, state: FSMContext, prefs_summary: str = ""):
    data = await state.get_data()
    restrictions = data.get("restrictions", [])
    goal_weight = data.get("goal_weight")
    food_prefs = data.get("food_prefs", [])
    cuisine = data.get("cuisine", [])
    accel_enabled = bool(data.get("accel_enabled", False))
    exercise_level = data.get("exercise_level")
    exercise_kcal = int(data.get("exercise_kcal") or 0)

    cuisine_labels = [CUISINE_LABELS.get(c, c) for c in cuisine if c != "any"]
    cuisine_text = ", ".join(cuisine_labels) if cuisine_labels else "любая"
    await safe_edit_text(cb.message, f"Кухня: {cuisine_text} ✓")

    result = compute_kbju(
        height_cm=data["height"],
        weight_kg=data["weight"],
        age=data["age"],
        gender=data["gender"],
        activity_level=data["activity"],
        target=data["target"],
    )

    adjusted_calories, accel_delta = _apply_acceleration_strategy(
        result.calories,
        exercise_kcal,
        data["gender"],
        data["target"],
    )
    kbju_data = dict(result.__dict__)
    kbju_data["calories_base"] = result.calories
    kbju_data["calories"] = adjusted_calories
    kbju_data["exercise_kcal"] = exercise_kcal if accel_enabled else 0
    kbju_data["accel_delta"] = accel_delta if accel_enabled else 0
    await state.update_data(kbju=kbju_data)

    await save_profile(
        user_id=cb.from_user.id,
        gender=data["gender"],
        height_cm=data["height"],
        weight_kg=data["weight"],
        age=data["age"],
        activity=data["activity"],
        target=data["target"],
        restrictions=restrictions,
        soup_pref=True,
        calories=adjusted_calories,
        protein_g=result.protein_g,
        fat_g=result.fat_g,
        carbs_g=result.carbs_g,
        goal_weight=goal_weight,
        food_prefs=food_prefs,
        cuisine=cuisine,
        accel_enabled=accel_enabled,
        exercise_level=exercise_level,
        exercise_kcal=exercise_kcal if accel_enabled else 0,
    )
    await log_growth_event(cb.from_user.id, "calc_done", {"target": data["target"]})

    restr_summary = _format_selected_restrictions(restrictions) if restrictions else "нет"
    gender_icon = "👨" if data["gender"] == "male" else "👩"

    text = (
        f"  {gender_icon}  {GENDER_LABEL[data['gender']]}  ·  {int(data['height'])} см\n"
        f"  ⚖️  {data['weight']} кг  ·  {data['age']} лет\n"
        f"  🎯  {TARGET_LABEL[data['target']]}\n"
    )

    if goal_weight:
        text += f"  🏁  Желаемый вес: {goal_weight} кг\n"

    if restrictions:
        text += f"  ⚕️  {restr_summary}\n"

    if prefs_summary and prefs_summary != "всё подходит":
        text += f"  🍽  {prefs_summary}\n"

    if cuisine_labels:
        text += f"  🌍  {', '.join(cuisine_labels)}\n"

    if accel_enabled and data["target"] == "cut":
        level_title = EXERCISE_LEVELS.get(exercise_level, ("🚶 Активность", exercise_kcal))[0]
        text += f"  {level_title}: ~{exercise_kcal} ккал/день\n"

    text += (
        "\n"
        "╔═══════════════════════╗\n"
        "║  📊  <b>ВАШИ ОРИЕНТИРЫ</b>          ║\n"
        "╠═══════════════════════╣\n"
        "║                                              ║\n"
        f"║  🔥  <b>{adjusted_calories}</b> ккал                  ║\n"
        "║                                              ║\n"
        f"║  🥩  Белки         <b>{result.protein_g}</b> г         ║\n"
        f"║  🧈  Жиры          <b>{result.fat_g}</b> г         ║\n"
        f"║  🍞  Углеводы   <b>{result.carbs_g}</b> г         ║\n"
        "║                                              ║\n"
        "╚═══════════════════════╝\n"
        "\n"
        "<i>Хотите примерное меню на 3 дня?</i>"
    )
    if accel_enabled and data["target"] == "cut":
        text += (
            "\n\n<i>Учтено ускорение (вариант C): "
            "часть дефицита через активность, "
            "часть — через умеренную корректировку калорий.</i>"
        )

    await state.set_state(CalcForm.soup_pref)
    await cb.message.answer(text, parse_mode="HTML", reply_markup=kb_soup_pref())
    await cb.answer()


# ── Шаг 8: Супы ──────────────────────────────────────────────────

@router.callback_query(CalcForm.soup_pref, F.data.startswith("soup:"))
async def set_soup_pref(cb: CallbackQuery, state: FSMContext):
    wants_soup = cb.data.split(":")[1] == "yes"
    await state.update_data(wants_soup=wants_soup)
    await set_profile_soup_pref(cb.from_user.id, wants_soup)

    label = "🥣 С супами" if wants_soup else "🚫 Без супов"
    await safe_edit_text(cb.message, 
        f"{label} ✓\n\n"
        "<i>Хотите примерное меню на 3 дня?</i>",
        parse_mode="HTML",
        reply_markup=kb_menu_confirm(),
    )
    await state.set_state(CalcForm.menu_confirm)
    await cb.answer()


# ── Генерация меню ────────────────────────────────────────────────

@router.callback_query(CalcForm.menu_confirm, F.data == "menu:yes")
async def generate_menu(cb: CallbackQuery, state: FSMContext):
    if not await can_generate_menu(cb.from_user.id):
        await state.clear()
        await cb.answer()
        await safe_edit_text(cb.message, 
            "🔒 Бесплатно доступно одно меню на 3 дня.\n"
            "Обновление меню — на тарифе «Стандарт» и выше.",
            reply_markup=kb_locked_offer(),
        )
        return

    data = await state.get_data()
    kbju = data["kbju"]
    restrictions = data.get("restrictions", [])
    food_prefs = data.get("food_prefs", [])
    wants_soup = data.get("wants_soup", True)
    await state.clear()

    await safe_edit_reply_markup(cb.message, reply_markup=None)
    wait_msg = await cb.message.answer("⏳ Составляю меню, это займёт ~15 секунд...")
    await cb.answer()

    restrictions_text = _format_selected_restrictions(restrictions) if restrictions else "нет"
    prefs_text = _build_prefs_prompt(food_prefs)
    prefs_excl_text = _build_prefs_exclusion_prompt(food_prefs)
    cuisine_text = _build_cuisine_prompt(data.get("cuisine", []))
    exercise_kcal = int(data.get("exercise_kcal") or 0)
    accel_hint = ""
    if data.get("accel_enabled") and data.get("target") == "cut":
        level_title = EXERCISE_LEVELS.get(data.get("exercise_level"), ("активность", exercise_kcal))[0]
        accel_hint = (
            f"Ускорение включено: {level_title}, расход ~{exercise_kcal} ккал/день. "
            "Соблюдайте ограничения по здоровью, исключите ударные нагрузки/прыжки при рисках. "
            "Меню уже скорректировано по калорийности умеренно (вариант C).\n"
        )

    system_prompt = (MENU_SYSTEM_SOUP if wants_soup else MENU_SYSTEM_NO_SOUP).format(
        plan_duration=3,
    )
    user_prompt = (
        f"Дневной ориентир: {kbju['calories']} ккал, "
        f"Б {kbju['protein_g']} г, Ж {kbju['fat_g']} г, У {kbju['carbs_g']} г.\n"
        f"Пол: {GENDER_LABEL[data['gender']]}, "
        f"возраст {data['age']}, вес {data['weight']} кг.\n"
        f"Ограничения по здоровью: {restrictions_text}.\n"
        f"{accel_hint}"
        f"{cuisine_text}"
        f"{prefs_text}\n"
        f"{prefs_excl_text}"
    )

    result = await chat_completion(
        system=system_prompt, user=user_prompt,
        user_id=cb.from_user.id, action="menu_generate",
    )
    if result.ok:
        bad_groups = _detect_disallowed_groups(result.text, food_prefs)
        if bad_groups:
            bad_labels = ", ".join(FOOD_PREF_LABELS[g].split(" ", 1)[1] for g in bad_groups)
            retry_prompt = (
                user_prompt
                + "\n\n"
                + f"ПРЕДЫДУЩИЙ ВАРИАНТ нарушил ограничения по продуктам: {bad_labels}.\n"
                + "Сгенерируйте НОВОЕ меню заново и исключите эти группы."
            )
            result = await chat_completion(
                system=system_prompt,
                user=retry_prompt,
                user_id=cb.from_user.id,
                action="menu_generate_retry",
            )

    if not result.ok:
        await wait_msg.delete()
        await cb.message.answer(
            result.error,
            reply_markup=await _kb(cb.from_user.id),
        )
        return

    menu_text = result.text
    await save_menu(
        cb.from_user.id,
        kbju["calories"],
        kbju["protein_g"],
        kbju["fat_g"],
        kbju["carbs_g"],
        menu_text,
    )
    await log_growth_event(
        cb.from_user.id,
        "menu_done",
        {
            "source": "new",
            "calories": kbju["calories"],
            "has_accel": bool(data.get("accel_enabled")),
        },
    )

    await wait_msg.delete()

    standard = await has_standard_access(cb.from_user.id)
    is_low_activity = data.get("activity") in ("sedentary", "light")
    challenge = await get_challenge_state(cb.from_user.id)
    show_challenge_continue = bool(
        challenge
        and challenge.get("active")
        and challenge.get("step") != "completed"
    )
    kb = kb_after_menu(
        has_standard_access=standard,
        show_fitness=standard and is_low_activity,
        fitness_locked=(not standard) and is_low_activity,
        show_challenge_continue=show_challenge_continue,
    )
    await answer_llm_html(cb.message, menu_text)
    await cb.message.answer("✅ Меню готово. Что дальше?", reply_markup=kb)
    if show_challenge_continue:
        await cb.message.answer(
            "🎯 Следующий шаг челленджа уже готов.\n"
            "Нажмите «Продолжить челлендж».",
        )
    if not standard:
        await cb.message.answer(
            "💡 Хотите больше гибкости?\n"
            "В «Стандарте» доступны скачивание меню/рецептов,\n"
            "обновление меню и расширенные функции.",
            reply_markup=kb_post_menu_upsell(),
        )


@router.callback_query(CalcForm.menu_confirm, F.data == "menu:no")
async def skip_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit_reply_markup(cb.message, reply_markup=None)
    await cb.message.answer(
        "Хорошо! Если что — я здесь 👇",
        reply_markup=await _kb(cb.from_user.id),
    )
    await cb.answer()


# ── Обновить меню (на следующие 3 дня) ──────────────────────────

@router.callback_query(F.data == "main:renew_menu")
async def renew_menu(cb: CallbackQuery):
    uid = cb.from_user.id
    profile = await get_profile(uid)

    if not profile:
        await cb.answer("Сначала рассчитайте ориентир 📊", show_alert=True)
        return

    if not await has_standard_access(uid):
        await cb.answer(
            "Обновление меню доступно на тарифе «Стандарт» и выше.",
            show_alert=True,
        )
        return

    days = await days_since_last_menu(uid)
    if days is not None and days < MENU_PERIOD:
        left = MENU_PERIOD - days
        word = "день" if left == 1 else ("дня" if left in (2, 3, 4) else "дней")
        await cb.answer(
            f"⏳ Текущее меню ещё действует.\n"
            f"Новое будет доступно через {left} {word}.",
            show_alert=True,
        )
        return

    await safe_edit_reply_markup(cb.message, reply_markup=None)
    wait_msg = await cb.message.answer("⏳ Составляю новое меню на 3 дня...")
    await cb.answer()

    latest_weight = await get_latest_weight(uid)
    current_weight = latest_weight if latest_weight else profile["weight_kg"]
    accel_enabled = bool(profile.get("accel_enabled", False))
    exercise_level = profile.get("exercise_level")
    exercise_kcal = int(profile.get("exercise_kcal") or 0)

    if current_weight != profile["weight_kg"]:
        result = compute_kbju(
            height_cm=profile["height_cm"],
            weight_kg=current_weight,
            age=profile["age"],
            gender=profile["gender"],
            activity_level=profile["activity"],
            target=profile["target"],
        )
        adjusted_calories, _ = _apply_acceleration_strategy(
            result.calories,
            exercise_kcal if accel_enabled else 0,
            profile["gender"],
            profile["target"],
        )
        calories, protein_g, fat_g, carbs_g = (
            adjusted_calories, result.protein_g, result.fat_g, result.carbs_g,
        )
        await save_profile(
            user_id=uid,
            gender=profile["gender"],
            height_cm=profile["height_cm"],
            weight_kg=current_weight,
            age=profile["age"],
            activity=profile["activity"],
            target=profile["target"],
            restrictions=profile.get("restrictions", []),
            soup_pref=profile.get("soup_pref", True),
            calories=calories,
            protein_g=protein_g,
            fat_g=fat_g,
            carbs_g=carbs_g,
            goal_weight=profile.get("goal_weight"),
            food_prefs=profile.get("food_prefs", []),
            cuisine=profile.get("cuisine", []),
            accel_enabled=accel_enabled,
            exercise_level=exercise_level,
            exercise_kcal=exercise_kcal if accel_enabled else 0,
        )
    else:
        calories = profile["calories"]
        protein_g = profile["protein_g"]
        fat_g = profile["fat_g"]
        carbs_g = profile["carbs_g"]

    restrictions = profile.get("restrictions", [])
    restrictions_text = _format_selected_restrictions(restrictions) if restrictions else "нет"
    food_prefs = profile.get("food_prefs", [])
    prefs_text = _build_prefs_prompt(food_prefs)
    prefs_excl_text = _build_prefs_exclusion_prompt(food_prefs)
    cuisine = profile.get("cuisine", [])
    cuisine_text = _build_cuisine_prompt(cuisine if isinstance(cuisine, list) else [])
    wants_soup = profile.get("soup_pref", True)
    accel_hint = ""
    if accel_enabled and profile.get("target") == "cut":
        level_title = EXERCISE_LEVELS.get(exercise_level, ("активность", exercise_kcal))[0]
        accel_hint = (
            f"Ускорение включено: {level_title}, расход ~{exercise_kcal} ккал/день. "
            "Соблюдайте ограничения по здоровью, исключите ударные нагрузки/прыжки при рисках. "
            "Меню уже скорректировано по калорийности умеренно (вариант C).\n"
        )

    system_prompt = (MENU_SYSTEM_SOUP if wants_soup else MENU_SYSTEM_NO_SOUP).format(
        plan_duration=3,
    )

    user_prompt = (
        f"Дневной ориентир: {calories} ккал, "
        f"Б {protein_g} г, Ж {fat_g} г, У {carbs_g} г.\n"
        f"Пол: {GENDER_LABEL[profile['gender']]}, "
        f"возраст {profile['age']}, вес {current_weight} кг.\n"
        f"Ограничения по здоровью: {restrictions_text}.\n"
        f"{accel_hint}"
        f"{cuisine_text}"
        f"{prefs_text}\n"
        f"{prefs_excl_text}\n"
        "ВАЖНО: составьте НОВОЕ меню, с другими блюдами. Разнообразие важно!"
    )

    result = await chat_completion(
        system=system_prompt, user=user_prompt,
        user_id=uid, action="menu_renew",
    )
    if result.ok:
        bad_groups = _detect_disallowed_groups(result.text, food_prefs)
        if bad_groups:
            bad_labels = ", ".join(FOOD_PREF_LABELS[g].split(" ", 1)[1] for g in bad_groups)
            retry_prompt = (
                user_prompt
                + "\n\n"
                + f"ПРЕДЫДУЩИЙ ВАРИАНТ нарушил ограничения по продуктам: {bad_labels}.\n"
                + "Сгенерируйте НОВОЕ меню заново и исключите эти группы."
            )
            result = await chat_completion(
                system=system_prompt,
                user=retry_prompt,
                user_id=uid,
                action="menu_renew_retry",
            )

    if not result.ok:
        await wait_msg.delete()
        await cb.message.answer(
            result.error,
            reply_markup=await _kb(uid),
        )
        return

    menu_text = result.text
    await save_menu(uid, calories, protein_g, fat_g, carbs_g, menu_text)
    await log_growth_event(uid, "menu_done", {"source": "renew", "calories": calories})

    await wait_msg.delete()

    total = await get_menu_count(uid)

    weight_note = ""
    if latest_weight and latest_weight != profile["weight_kg"]:
        diff = latest_weight - profile["weight_kg"]
        sign = "+" if diff > 0 else ""
        weight_note = (
            f"⚖️ Вес обновлён: <b>{current_weight}</b> кг ({sign}{diff:.1f})\n"
            f"🔥 Новый ориентир: <b>{calories}</b> ккал "
            f"(Б {protein_g} / Ж {fat_g} / У {carbs_g})\n"
        )

    header = (
        "🔄 <b>Новое меню готово!</b>\n"
        f"{weight_note}"
        f"📋 Всего меню составлено: {total}\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
    )

    full_text = header + menu_text
    standard = await has_standard_access(uid)
    is_low_activity = profile.get("activity") in ("sedentary", "light")
    challenge = await get_challenge_state(uid)
    show_challenge_continue = bool(
        challenge
        and challenge.get("active")
        and challenge.get("step") != "completed"
    )
    kb = kb_after_menu(
        has_standard_access=standard,
        show_fitness=standard and is_low_activity,
        fitness_locked=(not standard) and is_low_activity,
        show_challenge_continue=show_challenge_continue,
    )

    await cb.message.answer(header, parse_mode="HTML")
    await answer_llm_html(cb.message, menu_text)
    await cb.message.answer("✅ Новое меню готово. Что дальше?", reply_markup=kb)
    if show_challenge_continue:
        await cb.message.answer(
            "🎯 Чтобы идти по шагам, нажмите «Продолжить челлендж».",
        )


# ── Скачать меню ─────────────────────────────────────────────────

@router.callback_query(F.data == "menu:download_locked")
async def download_menu_locked(cb: CallbackQuery):
    logger.warning(
        "menu download locked: user_id=%s tapped paywalled button",
        cb.from_user.id,
    )
    await log_growth_event(cb.from_user.id, "download_click", {"type": "menu", "locked": True})
    await cb.answer()
    await cb.message.answer(
        "🔒 Скачивание меню доступно на тарифе «Стандарт» и выше.\n"
        "Откройте тарифы, чтобы подключить доступ.",
        reply_markup=kb_locked_offer(),
    )


async def _deliver_export(cb: CallbackQuery, export: ExportFile, uid: int, kind: str) -> None:
    """Send the generated file; retry without HTML caption if Telegram rejects it."""
    doc = BufferedInputFile(export.content, filename=export.filename)
    try:
        await cb.message.answer_document(
            doc,
            caption=export.caption,
            parse_mode="HTML",
        )
    except TelegramBadRequest:
        logger.exception(
            "%s download: Telegram rejected document (HTML caption) "
            "user_id=%s filename=%s size=%s",
            kind,
            uid,
            export.filename,
            len(export.content),
        )
        await cb.message.answer_document(doc, caption=export.plain_caption)
    await cb.message.answer("Возвращаю в главное меню 👇", reply_markup=await _kb(uid))


@router.callback_query(F.data == "menu:download")
async def download_menu(cb: CallbackQuery):
    uid = cb.from_user.id
    await log_growth_event(uid, "download_click", {"type": "menu", "locked": False})
    try:
        if not await has_standard_access(uid):
            logger.warning("menu download denied: no standard access user_id=%s", uid)
            await cb.answer("📥 Скачивание доступно по подписке / VIP", show_alert=True)
            return

        last = await get_last_menu(uid)
        if not last:
            logger.warning("menu download: no menu_log row user_id=%s", uid)
        else:
            logger.info(
                "menu download: user_id=%s menu_len=%s created_at=%r",
                uid,
                len(str(last.get("menu_text") or "")),
                last.get("created_at"),
            )

        export = await asyncio.to_thread(build_menu_export, last)
        await _deliver_export(cb, export, uid, "menu")
        await cb.answer()
    except MenuExportError as e:
        logger.exception("menu download rejected user_id=%s: %s", uid, e)
        try:
            await cb.answer(str(e), show_alert=True)
        except Exception:
            logger.exception("menu download: failed to answer callback user_id=%s", uid)
    except Exception:
        logger.exception("menu download failed user_id=%s", uid)
        try:
            await cb.answer(USER_DOWNLOAD_FAIL, show_alert=True)
        except Exception:
            logger.exception("menu download: failed to answer callback user_id=%s", uid)
        try:
            if cb.message:
                await cb.message.answer(
                    "Не получилось сформировать файл меню. Попробуйте ещё раз позже."
                )
        except Exception:
            logger.exception("menu download: failed to send error message user_id=%s", uid)


# ── Рецепт блюда ────────────────────────────────────────────────

@router.callback_query(F.data == "menu:recipe_locked")
async def recipe_locked(cb: CallbackQuery):
    await log_growth_event(cb.from_user.id, "recipe_open", {"locked": True})
    await cb.answer()
    await cb.message.answer(
        "🔒 Рецепты блюд доступны на тарифе «Стандарт» и выше.\n"
        "Откройте тарифы, чтобы подключить доступ.",
        reply_markup=kb_locked_offer(),
    )


@router.callback_query(F.data == "menu:recipe")
async def ask_recipe(cb: CallbackQuery, state: FSMContext):
    if not await can_recipe(cb.from_user.id):
        await log_growth_event(cb.from_user.id, "recipe_open", {"locked": True})
        await cb.answer("Рецепты доступны по подписке", show_alert=True)
        await cb.message.answer(
            "🔒 Рецепты блюд доступны на тарифе «Стандарт» и выше.",
            reply_markup=kb_locked_offer(),
        )
        return
    await log_growth_event(cb.from_user.id, "recipe_open")
    await state.set_state(RecipeForm.dish_name)
    await cb.message.answer(
        "👨‍🍳 <b>Рецепт блюда</b>\n\n"
        "Скопируйте из меню название\n"
        "нужного блюда целиком\n"
        "и вставьте сюда.\n\n"
        "Я дам подробный рецепт\n"
        "со всеми ингредиентами:\n"
        "специи, масло, соусы и т.д.",
        parse_mode="HTML",
    )
    await cb.answer()


@router.message(RecipeForm.dish_name)
async def generate_recipe(m: Message, state: FSMContext):
    if not await can_recipe(m.from_user.id):
        await state.clear()
        await m.answer(
            "🔒 Рецепты блюд доступны на тарифе «Стандарт» и выше.",
            reply_markup=kb_locked_offer(),
        )
        return

    dish = m.text.strip() if m.text else ""
    if not dish:
        await m.answer("Введите название блюда.")
        return
    if len(dish) > MAX_DISH_NAME_LEN:
        await m.answer(
            f"Слишком длинное название. Сократите до {MAX_DISH_NAME_LEN} символов."
        )
        return

    await state.clear()
    wait_msg = await m.answer("👨‍🍳 Готовлю рецепт...")

    profile = await get_profile(m.from_user.id)
    restrictions_hint = ""
    if profile:
        restrictions = profile.get("restrictions", [])
        if restrictions:
            from app.keyboards import RESTRICTION_LABELS
            labels = [RESTRICTION_LABELS.get(r, r) for r in restrictions]
            restrictions_hint = f"\nУ пользователя ограничения: {', '.join(labels)}. Учтите их в рецепте."

    result = await chat_completion(
        system=RECIPE_SYSTEM,
        user=f"Рецепт блюда: {dish}{restrictions_hint}",
        user_id=m.from_user.id, action="recipe",
    )

    await wait_msg.delete()

    if not result.ok:
        await m.answer(result.error, reply_markup=await _kb(m.from_user.id))
        return

    recipe = result.text
    await state.update_data(last_recipe=recipe, last_recipe_dish=dish)

    standard = await has_standard_access(m.from_user.id)
    kb = kb_after_recipe(has_premium=standard)
    await answer_llm_html(m, recipe, reply_markup=kb)


@router.callback_query(F.data == "recipe:download")
async def download_recipe(cb: CallbackQuery, state: FSMContext):
    uid = cb.from_user.id
    await log_growth_event(uid, "download_click", {"type": "recipe", "locked": False})
    try:
        if not await has_standard_access(uid):
            logger.warning("recipe download denied: no standard access user_id=%s", uid)
            await cb.answer("📥 Скачивание доступно по подписке", show_alert=True)
            return

        data = await state.get_data()
        recipe_text = data.get("last_recipe")
        dish_name = data.get("last_recipe_dish", "рецепт")
        if not recipe_text:
            logger.warning(
                "recipe download: no last_recipe in FSM user_id=%s dish=%r",
                uid,
                dish_name,
            )

        export = await asyncio.to_thread(build_recipe_export, recipe_text, dish_name)
        await _deliver_export(cb, export, uid, "recipe")
        await cb.answer()
    except MenuExportError as e:
        logger.exception("recipe download rejected user_id=%s: %s", uid, e)
        try:
            await cb.answer(str(e), show_alert=True)
        except Exception:
            logger.exception("recipe download: failed to answer callback user_id=%s", uid)
    except Exception:
        logger.exception("recipe download failed user_id=%s", uid)
        try:
            await cb.answer(USER_DOWNLOAD_FAIL, show_alert=True)
        except Exception:
            logger.exception("recipe download: failed to answer callback user_id=%s", uid)
        try:
            if cb.message:
                await cb.message.answer(
                    "Не получилось сформировать файл рецепта. Попробуйте ещё раз позже."
                )
        except Exception:
            logger.exception("recipe download: failed to send error message user_id=%s", uid)


@router.callback_query(F.data == "recipe:download_locked")
async def download_recipe_locked(cb: CallbackQuery):
    logger.warning(
        "recipe download locked: user_id=%s tapped paywalled button",
        cb.from_user.id,
    )
    await log_growth_event(cb.from_user.id, "download_click", {"type": "recipe", "locked": True})
    await cb.answer()
    await cb.message.answer(
        "🔒 Скачивание рецепта доступно на тарифе «Стандарт» и выше.\n"
        "Откройте тарифы, чтобы подключить доступ.",
        reply_markup=kb_locked_offer(),
    )


@router.callback_query(F.data == "upsell:later")
async def upsell_later(cb: CallbackQuery):
    await log_growth_event(cb.from_user.id, "upsell_later")
    await cb.answer("Хорошо, можно вернуться позже 👍")

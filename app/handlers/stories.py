"""In-bot story carousel: recognition → everyday cost → first step → result."""

from aiogram import Router, F
from aiogram.types import CallbackQuery
from app.services.telegram_text import safe_edit_text

from app.keyboards import kb_story_catalog, kb_story_frame, kb_story_teaser
from app.stories import (
    TEASER_TEXT,
    catalog_text,
    format_frame,
    frame_count,
    get_story,
)
from app.services.database import a_log_growth_event as log_growth_event

router = Router()

STORY_FRAME = F.data.regexp(r"^story:(olga|dmitry|marina|sergey):\d+$")


@router.callback_query(F.data == "main:stories")
async def open_stories(cb: CallbackQuery):
    await log_growth_event(cb.from_user.id, "story_open", {"entry": "menu"})
    await safe_edit_text(cb.message, 
        catalog_text(),
        parse_mode="HTML",
        reply_markup=kb_story_catalog(),
    )
    await cb.answer()


@router.callback_query(F.data == "story:list")
async def list_stories(cb: CallbackQuery):
    await log_growth_event(cb.from_user.id, "story_open", {"entry": "list"})
    await safe_edit_text(cb.message, 
        catalog_text(),
        parse_mode="HTML",
        reply_markup=kb_story_catalog(),
    )
    await cb.answer()


@router.callback_query(F.data == "story:teaser")
async def show_teaser(cb: CallbackQuery):
    await safe_edit_text(cb.message, 
        TEASER_TEXT,
        parse_mode="HTML",
        reply_markup=kb_story_teaser(),
    )
    await cb.answer()


@router.callback_query(STORY_FRAME)
async def show_story_frame(cb: CallbackQuery):
    _, story_id, raw_index = (cb.data or "").split(":")
    story = get_story(story_id)
    if not story:
        await cb.answer("История не найдена", show_alert=True)
        return
    index = int(raw_index)
    total = frame_count(story)
    index = max(0, min(index, total - 1))
    if index == 0:
        await log_growth_event(cb.from_user.id, "story_read", {"id": story_id})
    await safe_edit_text(cb.message, 
        format_frame(story, index),
        parse_mode="HTML",
        reply_markup=kb_story_frame(story_id, index, total),
    )
    await cb.answer()

"""Navigation and contextual keyboard builders.

Keeps callback_data prefixes consistent across the codebase.
"""
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, WebAppInfo,
)
from sqlalchemy import select, or_

from database import AsyncSessionLocal
from models import Category
from app.i18n import SUPPORTED_LANGUAGES, tr
from app.ui.miniapp_urls import timezone_picker_url


# ----------------------------------------------------------------
# Generic
# ----------------------------------------------------------------
def home_nav_kb(lang: str | None = None) -> ReplyKeyboardMarkup:
    """Persistent main navigation below the chat."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=tr("nav.reminders", lang=lang)), KeyboardButton(text=tr("nav.today", lang=lang))],
            [KeyboardButton(text=tr("nav.habits", lang=lang)), KeyboardButton(text=tr("nav.tasks", lang=lang))],
            [KeyboardButton(text=tr("nav.categories", lang=lang)), KeyboardButton(text=tr("nav.settings", lang=lang))],
            [KeyboardButton(text=tr("nav.home", lang=lang))],
        ],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder=tr("nav.placeholder", lang=lang),
    )


def back_kb(target: str = "menu:root") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("back"), callback_data=target)],
    ])


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")],
    ])


# ----------------------------------------------------------------
# Habit creation flow
# ----------------------------------------------------------------
def habit_kind_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("habit.kind_do"), callback_data="habit_kind:do")],
        [InlineKeyboardButton(text=tr("habit.kind_dont"), callback_data="habit_kind:dont")],
        [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")],
    ])


def habit_frequency_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("habit.freq_daily"), callback_data="habit_freq:daily")],
        [InlineKeyboardButton(text=tr("habit.freq_weekly"), callback_data="habit_freq:weekly_quota")],
        [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")],
    ])


# ----------------------------------------------------------------
# Category picker (shared by habit + task flows)
# ----------------------------------------------------------------
async def category_picker_kb(user_id: int, prefix: str) -> InlineKeyboardMarkup:
    """prefix = 'habit_cat' or 'task_cat' — controls the callback_data shape."""
    async with AsyncSessionLocal() as db:
        cats = (await db.execute(
            select(Category)
            .where(or_(Category.is_global == True, Category.user_id == user_id))
            .order_by(Category.is_global.desc(), Category.sort_order, Category.name)
        )).scalars().all()

    rows = [[InlineKeyboardButton(
        text=f"{c.emoji or ''} {c.name}".strip(),
        callback_data=f"{prefix}:{c.id}",
    )] for c in cats]

    rows.append([InlineKeyboardButton(text=tr("category.skip"), callback_data=f"{prefix}:none")])
    rows.append([InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

# ----------------------------------------------------------------
# Settings / timezone picker
# ----------------------------------------------------------------
def settings_reply_kb(lang: str | None = None, tz_name: str = "UTC") -> ReplyKeyboardMarkup:
    picker_url = timezone_picker_url(tz_name)
    rows = []
    if picker_url:
        rows.append([KeyboardButton(text=tr("settings.change_timezone", lang=lang),
                                    web_app=WebAppInfo(url=picker_url))])
    rows.append([KeyboardButton(text=tr("settings.change_language", lang=lang))])
    rows.append([KeyboardButton(text=tr("nav.home", lang=lang))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def language_reply_kb(lang: str | None = None) -> ReplyKeyboardMarkup:
    names = [KeyboardButton(text=name) for name in SUPPORTED_LANGUAGES.values()]
    rows = [names[i:i + 2] for i in range(0, len(names), 2)]
    rows.append([KeyboardButton(text=tr("nav.settings", lang=lang)),
                 KeyboardButton(text=tr("nav.home", lang=lang))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def welcome_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("start.get_started"), callback_data="welcome:continue")],
    ])

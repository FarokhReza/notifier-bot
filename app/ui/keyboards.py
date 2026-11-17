"""Navigation and contextual keyboard builders.

Keeps callback_data prefixes consistent across the codebase.
"""
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton,
)
from sqlalchemy import select, or_

from database import AsyncSessionLocal
from models import Category
from app.i18n import SUPPORTED_LANGUAGES, tr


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
def settings_kb(lang: str | None = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("settings.change_timezone", lang=lang), callback_data="settings:tz")],
        [InlineKeyboardButton(text=tr("settings.change_language", lang=lang), callback_data="settings:language")],
        [InlineKeyboardButton(text=tr("back", lang=lang), callback_data="menu:root")],
    ])


def language_picker_kb() -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(text=name, callback_data=f"lang_pick:{code}")
               for code, name in SUPPORTED_LANGUAGES.items()]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton(text=tr("back"), callback_data="menu:settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


COMMON_TIMEZONES = [
    ("🇮🇷 Tehran",       "Asia/Tehran"),
    ("🇦🇪 Dubai",        "Asia/Dubai"),
    ("🇹🇷 Istanbul",     "Europe/Istanbul"),
    ("🇬🇧 London",       "Europe/London"),
    ("🇩🇪 Berlin",       "Europe/Berlin"),
    ("🇺🇸 New York",     "America/New_York"),
    ("🇺🇸 Los Angeles",  "America/Los_Angeles"),
    ("🇯🇵 Tokyo",        "Asia/Tokyo"),
    ("🇮🇳 Kolkata",      "Asia/Kolkata"),
    ("🌐 UTC",           "UTC"),
]


def timezone_picker_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=label, callback_data=f"tz_pick:{tz}")]
        for label, tz in COMMON_TIMEZONES
    ]
    rows.append([InlineKeyboardButton(text=tr("settings.manual_button"),
                                      callback_data="tz_pick:__manual__")])
    rows.append([InlineKeyboardButton(text=tr("cancel"),
                                      callback_data="menu:settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def welcome_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("start.get_started"), callback_data="welcome:continue")],
    ])

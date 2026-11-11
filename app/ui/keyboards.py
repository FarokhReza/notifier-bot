"""All inline keyboard builders. Handlers import from here.

Keeps callback_data prefixes consistent across the codebase.
"""
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton,
)
from sqlalchemy import select, or_

from database import AsyncSessionLocal
from models import Category


# ----------------------------------------------------------------
# Generic
# ----------------------------------------------------------------
def home_nav_kb() -> ReplyKeyboardMarkup:
    """Persistent Telegram keyboard below the chat, even after reminders."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🏠 Home")]],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Tap 🏠 Home to open the menu",
    )


def main_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔔 Reminders", callback_data="menu:reminders")],
        [
            InlineKeyboardButton(text="✅ Today",      callback_data="menu:today"),
            InlineKeyboardButton(text="📋 Habits",     callback_data="menu:habits"),
        ],
        [
            InlineKeyboardButton(text="🗂 Tasks",      callback_data="menu:tasks"),
            InlineKeyboardButton(text="📁 Categories", callback_data="menu:categories"),
        ],
        [
            InlineKeyboardButton(text="📊 Stats",      callback_data="menu:stats"),
            InlineKeyboardButton(text="⚙️ Settings",   callback_data="menu:settings"),
        ],
    ])


def back_kb(target: str = "menu:root") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Back", callback_data=target)],
    ])


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
    ])


# ----------------------------------------------------------------
# Habit creation flow
# ----------------------------------------------------------------
def habit_kind_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ DO — build this", callback_data="habit_kind:do")],
        [InlineKeyboardButton(text="🚫 DON'T — avoid",   callback_data="habit_kind:dont")],
        [InlineKeyboardButton(text="❌ Cancel",          callback_data="flow:cancel")],
    ])


def habit_frequency_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📅 Every day",      callback_data="habit_freq:daily")],
        [InlineKeyboardButton(text="🎯 N times a week", callback_data="habit_freq:weekly_quota")],
        [InlineKeyboardButton(text="❌ Cancel",         callback_data="flow:cancel")],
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

    rows.append([InlineKeyboardButton(text="⏭ Skip",   callback_data=f"{prefix}:none")])
    rows.append([InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

# ----------------------------------------------------------------
# Settings / timezone picker
# ----------------------------------------------------------------
def settings_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌍 Change timezone", callback_data="settings:tz")],
        [InlineKeyboardButton(text="⬅️ Back",           callback_data="menu:root")],
    ])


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
    rows.append([InlineKeyboardButton(text="✏️ Enter manually",
                                      callback_data="tz_pick:__manual__")])
    rows.append([InlineKeyboardButton(text="❌ Cancel",
                                      callback_data="menu:settings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def welcome_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Get started", callback_data="welcome:continue")],
    ])

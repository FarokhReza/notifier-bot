"""Shared render helpers.

Handlers call these to build a text + keyboard pair. No side effects,
no Telegram API calls. This avoids circular imports between routers
(e.g. start.py importing from habits.py).
"""
from datetime import datetime
from html import escape

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select

from database import AsyncSessionLocal
from models import (
    Habit, HabitLog, Task, Category,
    HabitKind, HabitFrequency, LogStatus, TaskStatus,
)
from app.core.time import get_user_tz


async def build_today_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    tz = await get_user_tz(user_id)
    today = datetime.now(tz).date()

    async with AsyncSessionLocal() as db:
        habits = (await db.execute(
            select(Habit).where(
                Habit.user_id == user_id,
                Habit.is_active == True,
            ).order_by(Habit.created_at)
        )).scalars().all()

        logs = {l.habit_id: l for l in (await db.execute(
            select(HabitLog).where(
                HabitLog.user_id == user_id,
                HabitLog.log_date == today,
            )
        )).scalars().all()}

    if not habits:
        return (
            "No habits yet. Add one from 📋 Habits.",
            InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📋 Habits", callback_data="menu:habits")],
                [InlineKeyboardButton(text="⬅️ Back",   callback_data="menu:root")],
            ]),
        )

    lines = [f"<b>Today — {today.strftime('%a %d %b')}</b>\n"]
    rows: list[list[InlineKeyboardButton]] = []

    for h in habits:
        log = logs.get(h.id)
        if log is None:
            icon, label = "⬜", "not logged"
        elif log.status == LogStatus.DONE:
            icon, label = "✅", "done"
        elif log.status == LogStatus.MISSED:
            icon, label = "❌", "missed"
        else:
            icon, label = "➖", "skipped"

        tag = "🚫" if h.kind == HabitKind.DONT else ""
        lines.append(f"{icon} {tag} <b>{escape(h.name)}</b> — {label}")

        if h.kind == HabitKind.DO:
            rows.append([
                InlineKeyboardButton(text="✅ Done",   callback_data=f"log:{h.id}:done"),
                InlineKeyboardButton(text="❌ Missed", callback_data=f"log:{h.id}:missed"),
            ])
        else:
            rows.append([
                InlineKeyboardButton(text="🟢 Clean",  callback_data=f"log:{h.id}:done"),
                InlineKeyboardButton(text="🔴 Failed", callback_data=f"log:{h.id}:missed"),
            ])

    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:root")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def build_habits_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Habit, Category)
            .outerjoin(Category, Habit.category_id == Category.id)
            .where(Habit.user_id == user_id, Habit.is_active == True)
            .order_by(Habit.created_at)
        )).all()

    if not rows:
        text = "You have no habits yet."
    else:
        lines = ["<b>Your habits</b>\n"]
        for h, c in rows:
            tag = "🚫" if h.kind == HabitKind.DONT else "✅"
            cat = f" · {escape(c.emoji or '')}{escape(c.name)}" if c else ""
            freq = ("daily" if h.frequency == HabitFrequency.DAILY
                    else f"{h.target_per_period}×/week")
            lines.append(f"{tag} <b>{escape(h.name)}</b>{cat} — <i>{freq}</i>")
        text = "\n".join(lines)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ New habit", callback_data="habit:new")],
        *[[InlineKeyboardButton(
            text=f"⚙️ {h.name[:40]}",
            callback_data=f"habit:open:{h.id}",
        )] for h, _ in rows],
        [InlineKeyboardButton(text="⬅️ Back", callback_data="menu:root")],
    ])
    return text, kb


async def build_tasks_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Task, Category)
            .outerjoin(Category, Task.category_id == Category.id)
            .where(Task.user_id == user_id, Task.status == TaskStatus.OPEN)
            .order_by(Task.due_at.is_(None), Task.due_at, Task.created_at)
        )).all()

    if not rows:
        text = "No open tasks."
    else:
        lines = ["<b>Open tasks</b>\n"]
        for t, c in rows:
            due = ""
            if t.due_at:
                # display in user's timezone
                tz = await get_user_tz(user_id)
                due = f" · due {t.due_at.astimezone(tz).strftime('%a %d %b %H:%M')}"
            cat = f"[{escape(c.name)}] " if c else ""
            lines.append(f"• {cat}<b>{escape(t.title)}</b>{due}")
        text = "\n".join(lines)

    kb_rows = [[InlineKeyboardButton(text="➕ New task", callback_data="task:new")]]
    for t, _ in rows:
        kb_rows.append([InlineKeyboardButton(
            text=f"⚙️ {t.title[:40]}",
            callback_data=f"task:open:{t.id}",
        )])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:root")])

    return text, InlineKeyboardMarkup(inline_keyboard=kb_rows)

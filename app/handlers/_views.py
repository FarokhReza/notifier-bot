"""Shared render helpers.

Handlers call these to build a text + keyboard pair. No side effects,
no Telegram API calls. This avoids circular imports between routers
(e.g. start.py importing from habits.py).
"""
from datetime import date, datetime, timedelta, timezone
from html import escape

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select

from database import AsyncSessionLocal
from models import (
    Habit, HabitLog, Task, Category,
    HabitKind, HabitFrequency, LogStatus, TaskStatus,
)
from app.core.time import get_user_tz
from app.i18n import current_language, tr


async def build_today_view(user_id: int, day: date | None = None) -> tuple[str, InlineKeyboardMarkup]:
    tz = await get_user_tz(user_id)
    today = datetime.now(tz).date()
    selected_day = day or today

    async with AsyncSessionLocal() as db:
        all_habits = (await db.execute(
            select(Habit).where(
                Habit.user_id == user_id,
                Habit.is_active == True,
            ).order_by(Habit.created_at)
        )).scalars().all()

        logs = {l.habit_id: l for l in (await db.execute(
            select(HabitLog).where(
                HabitLog.user_id == user_id,
                HabitLog.log_date == selected_day,
            )
        )).scalars().all()}

    def local_start(habit: Habit) -> date:
        created = habit.created_at
        if created is None:
            return today
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.astimezone(tz).date()

    earliest_day = min((local_start(h) for h in all_habits), default=selected_day)
    habits = [h for h in all_habits if local_start(h) <= selected_day]

    navigation = []
    if selected_day > earliest_day:
        previous = selected_day - timedelta(days=1)
        navigation.append(InlineKeyboardButton(text=tr("today.previous_day"), callback_data=f"day:{previous:%Y%m%d}"))
    if selected_day < today:
        following = selected_day + timedelta(days=1)
        navigation.append(InlineKeyboardButton(text=tr("today.next_day"), callback_data=f"day:{following:%Y%m%d}"))

    if not habits:
        return (
            tr("today.empty") if selected_day == today else tr("today.no_habits_day"),
            InlineKeyboardMarkup(inline_keyboard=[
                *([navigation] if navigation else []),
                [InlineKeyboardButton(text=tr("nav.habits"), callback_data="menu:habits")],
                [InlineKeyboardButton(text=tr("back"), callback_data="menu:root")],
            ]),
        )

    shown_day = selected_day.isoformat() if current_language() == "fa" else selected_day.strftime('%a %d %b %Y')
    heading = "today.title" if selected_day == today else "today.history_title"
    lines = [f"<b>{tr(heading, day=shown_day)}</b>\n"]
    rows: list[list[InlineKeyboardButton]] = []

    for number, h in enumerate(habits, start=1):
        log = logs.get(h.id)
        if log is None:
            icon, label = "⬜", tr("today.not_logged")
        elif log.status == LogStatus.DONE:
            icon, label = "✅", tr("today.done")
        elif log.status == LogStatus.MISSED:
            icon, label = "❌", tr("today.missed")
        else:
            icon, label = "➖", tr("today.skipped")

        tag = " 🚫" if h.kind == HabitKind.DONT else ""
        lines.append(f"{number}. {icon}{tag} <b>{escape(h.name)}</b> — {label}")

        if h.kind == HabitKind.DO:
            rows.append([
                InlineKeyboardButton(text=f"{number} - {tr('today.done_button')}", callback_data=f"log:{h.id}:{selected_day:%Y%m%d}:done"),
                InlineKeyboardButton(text=f"{number} - {tr('today.missed_button')}", callback_data=f"log:{h.id}:{selected_day:%Y%m%d}:missed"),
            ])
        else:
            rows.append([
                InlineKeyboardButton(text=f"{number} - {tr('today.clean_button')}", callback_data=f"log:{h.id}:{selected_day:%Y%m%d}:done"),
                InlineKeyboardButton(text=f"{number} - {tr('today.failed_button')}", callback_data=f"log:{h.id}:{selected_day:%Y%m%d}:missed"),
            ])

    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton(text=tr("back"), callback_data="menu:root")])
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
        text = tr("habits.empty")
    else:
        lines = [f"<b>{tr('habits.title')}</b>\n"]
        for h, c in rows:
            tag = "🚫" if h.kind == HabitKind.DONT else "✅"
            cat = f" · {escape(c.emoji or '')}{escape(c.name)}" if c else ""
            freq = (tr("habits.daily") if h.frequency == HabitFrequency.DAILY
                    else tr("habits.weekly", target=h.target_per_period))
            lines.append(f"{tag} <b>{escape(h.name)}</b>{cat} — <i>{freq}</i>")
        text = "\n".join(lines)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=tr("habits.new"), callback_data="habit:new")],
        *[[InlineKeyboardButton(
            text=f"⚙️ {h.name[:40]}",
            callback_data=f"habit:open:{h.id}",
        )] for h, _ in rows],
        [InlineKeyboardButton(text=tr("back"), callback_data="menu:root")],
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
        text = tr("tasks.empty")
    else:
        lines = [f"<b>{tr('tasks.title')}</b>\n"]
        for t, c in rows:
            due = ""
            if t.due_at:
                # display in user's timezone
                tz = await get_user_tz(user_id)
                shown_due = (t.due_at.astimezone(tz).strftime('%Y-%m-%d %H:%M')
                             if current_language() == "fa" else
                             t.due_at.astimezone(tz).strftime('%a %d %b %H:%M'))
                due = f" · {tr('tasks.due', day=shown_due)}"
            cat = f"[{escape(c.name)}] " if c else ""
            lines.append(f"• {cat}<b>{escape(t.title)}</b>{due}")
        text = "\n".join(lines)

    kb_rows = [[InlineKeyboardButton(text=tr("tasks.new"), callback_data="task:new")]]
    for t, _ in rows:
        kb_rows.append([InlineKeyboardButton(
            text=f"⚙️ {t.title[:40]}",
            callback_data=f"task:open:{t.id}",
        )])
    kb_rows.append([InlineKeyboardButton(text=tr("back"), callback_data="menu:root")])

    return text, InlineKeyboardMarkup(inline_keyboard=kb_rows)

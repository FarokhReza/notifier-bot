from datetime import datetime, timedelta, timezone
from html import escape
import json
import re
from types import SimpleNamespace
from aiogram import Router, F
from aiogram.types import (Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
                           CopyTextButton, ReplyKeyboardMarkup)
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, delete

from database import AsyncSessionLocal
from models import Task, Category, Reminder, TaskStatus
from states import TaskCreateStates, TaskRenameStates, TaskReminderStates
from app.core.time import get_user_tz, utcnow
from app.ui.keyboards import main_menu_kb, cancel_kb, category_picker_kb, home_nav_kb
from app.config import WEBAPP_URL
from app.ui.time_choices import task_date_kb, task_day_kb, time_choices_kb
from app.ui.miniapp_keyboard import picker_keyboard
from app.services.scheduler import schedule_task_reminder
from app.bot import scheduler
from app.handlers._views import build_tasks_view

router = Router(name="tasks")


def miniapp_kb(tz_name: str) -> ReplyKeyboardMarkup | None:
    return picker_keyboard(tz_name)


async def prompt_task_datetime(cb: CallbackQuery, mode: str, tz, *, due_at=None) -> None:
    picker = miniapp_kb(tz.key) if cb.message.chat.type == "private" else None
    if picker:
        rows = [[InlineKeyboardButton(text="⏭ No deadline", callback_data="task_due:none")]] if mode == "due" else []
        rows.append([InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")])
        await cb.message.edit_text(
            "Choose a date and time in the Mini App, or type YYYY-MM-DD HH:MM here.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )
        await cb.message.answer("Tap to open the date and time picker:", reply_markup=picker)
    else:
        await cb.message.edit_text(
            f"Choose a month, then a day and time ({tz.key}):",
            reply_markup=task_date_kb(f"task_pick:{mode}", datetime.now(tz), due_at=due_at),
        )


@router.callback_query(F.data == "menu:tasks")
async def tasks_menu_cb(cb: CallbackQuery):
    text, kb = await build_tasks_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("task:open:"))
async def task_open(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        t = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))).scalar_one_or_none()
        rems = (await db.execute(select(Reminder).where(
            Reminder.task_id == tid, Reminder.user_id == cb.from_user.id,
            Reminder.is_active.is_(True), Reminder.fire_at.is_not(None),
        ).order_by(Reminder.fire_at))).scalars().all() if t else []
    if not t:
        await cb.answer("Not found.", show_alert=True)
        return
    tz = await get_user_tz(cb.from_user.id)
    due = t.due_at.astimezone(tz).strftime("%a %d %b %Y %H:%M") if t.due_at else "no deadline"
    text = f"<b>{escape(t.title)}</b>\nStatus: {t.status.value}\nDue: {due}\n\nReminders:"
    now = utcnow()
    upcoming = [r for r in rems if r.fire_at > now]
    text += "\n" + "\n".join(f"• {r.fire_at.astimezone(tz):%Y-%m-%d %H:%M}" for r in upcoming) if upcoming else "\nNone upcoming"
    rows = [
        [InlineKeyboardButton(text="✏️ Edit title", callback_data=f"task:rename:{t.id}")],
        [InlineKeyboardButton(text="➕ Add reminder", callback_data=f"task:add_reminder:{t.id}")],
        *[[InlineKeyboardButton(text=f"🗑 Remove {r.fire_at.astimezone(tz):%b %d %H:%M}",
                                callback_data=f"task:remove_reminder:{r.id}")] for r in upcoming],
        [InlineKeyboardButton(text="✅ Complete", callback_data=f"task:done:{t.id}")],
        [InlineKeyboardButton(text="🗑 Delete",   callback_data=f"task:delete:{t.id}")],
        [InlineKeyboardButton(text="⬅️ Back",     callback_data="menu:tasks")],
    ]
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()


@router.callback_query(F.data.startswith("task:add_reminder:"))
async def task_add_reminder(cb: CallbackQuery, state: FSMContext):
    tid = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        task = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id,
            Task.status == TaskStatus.OPEN,
        ))).scalar_one_or_none()
    if task is None:
        await cb.answer("Open task not found.", show_alert=True)
        return
    await state.clear()
    await state.update_data(task_id=tid)
    await state.set_state(TaskReminderStates.time)
    tz = await get_user_tz(cb.from_user.id)
    await prompt_task_datetime(cb, "add", tz, due_at=task.due_at)
    await cb.answer()


@router.message(F.chat.type == "private", F.web_app_data)
async def task_miniapp_result(msg: Message, state: FSMContext):
    current = await state.get_state()
    if current not in (TaskCreateStates.due.state, TaskReminderStates.time.state):
        await msg.answer("This date picker has expired. Open the task again.", reply_markup=home_nav_kb())
        return
    try:
        payload = json.loads(msg.web_app_data.data)
        value = payload["value"]
        if payload.get("type") != "task_datetime" or not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", value
        ):
            raise ValueError
        local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        if local.strftime("%Y-%m-%dT%H:%M") != value:
            raise ValueError
        tz = await get_user_tz(msg.from_user.id)
        chosen = local.replace(tzinfo=tz)
        if chosen.astimezone(timezone.utc).astimezone(tz).replace(tzinfo=None) != local:
            raise ValueError
        if chosen.astimezone(timezone.utc) <= utcnow():
            await msg.answer("Choose a future date and time.", reply_markup=home_nav_kb())
            return
    except (ValueError, KeyError, TypeError):
        await msg.answer("I couldn't read that date. Please open the picker and try again.", reply_markup=home_nav_kb())
        return
    mode = "due" if current == TaskCreateStates.due.state else "add"
    await state.update_data(picker_pending=local.strftime("%Y-%m-%d %H:%M"))
    await msg.answer("Date received. Confirm it below:", reply_markup=home_nav_kb())
    await msg.answer(
        f"Confirm {('task deadline' if mode == 'due' else 'task reminder')}:\n"
        f"<b>{chosen:%a %d %b %Y at %H:%M}</b> ({escape(tz.key)})",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Save", callback_data=f"task_pick:{mode}:confirm")],
            [InlineKeyboardButton(text="🔄 Choose again", callback_data=f"task_pick:{mode}:back")],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )


@router.message(TaskReminderStates.time)
async def task_add_reminder_time(msg: Message, state: FSMContext):
    raw = (msg.text or "").strip()
    selected_date = (await state.get_data()).get("picker_date")
    if len(raw) == 5 and selected_date:
        raw = f"{selected_date} {raw}"
    try:
        local = datetime.strptime(raw, "%Y-%m-%d %H:%M")
        if local.strftime("%Y-%m-%d %H:%M") != raw:
            raise ValueError
        tz = await get_user_tz(msg.from_user.id)
        fire = local.replace(tzinfo=tz).astimezone(timezone.utc)
        if fire <= utcnow():
            await msg.answer("Choose a future time.", reply_markup=cancel_kb())
            return
    except ValueError:
        await msg.answer("Send a date and time like 2026-12-01 09:00.", reply_markup=cancel_kb())
        return
    tid = (await state.get_data()).get("task_id")
    async with AsyncSessionLocal() as db:
        task = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == msg.from_user.id,
            Task.status == TaskStatus.OPEN,
        ))).scalar_one_or_none()
        if task is not None:
            existing = (await db.execute(select(Reminder.id).where(
                Reminder.task_id == tid, Reminder.user_id == msg.from_user.id,
                Reminder.is_active.is_(True), Reminder.fire_at == fire,
            ))).scalar_one_or_none()
            if existing is None:
                rem = Reminder(user_id=msg.from_user.id, task_id=tid, fire_at=fire, is_active=True)
                db.add(rem)
                await db.commit()
                await db.refresh(rem)
    await state.clear()
    if WEBAPP_URL:
        await msg.answer("Home button restored.", reply_markup=home_nav_kb())
    if task is None:
        await msg.answer("Task not found. It may have been completed or deleted.")
    elif existing is not None:
        await msg.answer("This task already has a reminder at that time.")
    else:
        schedule_task_reminder(rem.id, msg.from_user.id, tid, fire)
        await msg.answer(
            f"🔔 Reminder added for {fire.astimezone(tz):%Y-%m-%d %H:%M}.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Back to task", callback_data=f"task:open:{tid}")],
            ]),
        )


@router.callback_query(F.data.startswith("task:remove_reminder:"))
async def task_remove_reminder(cb: CallbackQuery):
    rid = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(select(Reminder).where(
            Reminder.id == rid, Reminder.user_id == cb.from_user.id,
            Reminder.task_id.is_not(None),
        ))).scalar_one_or_none()
        if rem is None:
            await cb.answer("Reminder not found.", show_alert=True)
            return
        tid = rem.task_id
        await db.delete(rem)
        await db.commit()
    job_id = f"task_rem_{rid}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    await cb.message.edit_text(
        "Reminder removed.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Back to task", callback_data=f"task:open:{tid}")],
        ]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("task:rename:"))
async def task_rename_start(cb: CallbackQuery, state: FSMContext):
    tid = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        task = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id
        ))).scalar_one_or_none()
    if task is None:
        await cb.answer("Task not found.", show_alert=True)
        return
    await state.clear()
    await state.update_data(task_id=tid)
    await state.set_state(TaskRenameStates.title)
    await cb.message.edit_text(
        f"Current title:\n<code>{escape(task.title)}</code>\n\n"
        "Tap Copy title, paste it into the chat box, edit it, then send it "
        "(1–200 characters).",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📋 Copy title", copy_text=CopyTextButton(text=task.title))],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )
    await cb.answer()


@router.message(TaskRenameStates.title)
async def task_rename_save(msg: Message, state: FSMContext):
    title = (msg.text or "").strip()
    if not 1 <= len(title) <= 200:
        await msg.answer("Send a task title between 1 and 200 characters.", reply_markup=cancel_kb())
        return
    tid = (await state.get_data()).get("task_id")
    async with AsyncSessionLocal() as db:
        task = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == msg.from_user.id
        ))).scalar_one_or_none()
        if task is not None:
            task.title = title
            await db.commit()
    await state.clear()
    if task is None:
        await msg.answer("Task not found. It may have been deleted.")
        return
    await msg.answer(
        f"✅ Task renamed to <b>{escape(title)}</b>.", parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Back to task", callback_data=f"task:open:{tid}")],
        ]),
    )


@router.callback_query(F.data.startswith("task:done:"))
async def task_done(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        t = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))).scalar_one_or_none()
        if t:
            t.status = TaskStatus.DONE
            t.completed_at = utcnow()
            await db.commit()
    await cb.answer("Completed!")
    await tasks_menu_cb(cb)


@router.callback_query(F.data.startswith("task:delete:"))
async def task_delete(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))
        await db.commit()
    await cb.answer("Deleted.")
    await tasks_menu_cb(cb)


# ============ Create flow ============
@router.callback_query(F.data == "task:new")
async def task_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(TaskCreateStates.title)
    await cb.message.answer("Task title?", reply_markup=cancel_kb())
    await cb.answer()


@router.message(TaskCreateStates.title)
async def task_title(msg: Message, state: FSMContext):
    await state.update_data(title=msg.text.strip()[:200])
    await state.set_state(TaskCreateStates.category)
    kb = await category_picker_kb(msg.from_user.id, "task_cat")
    await msg.answer("Category?", reply_markup=kb)


@router.callback_query(TaskCreateStates.category, F.data.startswith("task_cat:"))
async def task_category(cb: CallbackQuery, state: FSMContext):
    raw = cb.data.split(":")[1]
    await state.update_data(category_id=None if raw == "none" else int(raw))
    await state.set_state(TaskCreateStates.due)
    tz = await get_user_tz(cb.from_user.id)
    await prompt_task_datetime(cb, "due", tz)
    await cb.answer()


@router.callback_query(F.data.startswith("task_pick:"))
async def task_pick(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    if len(parts) < 3:
        await cb.answer("Choose a date from the calendar.", show_alert=True)
        return
    _, mode, action, *rest = parts
    expected = TaskCreateStates.due.state if mode == "due" else TaskReminderStates.time.state
    if mode not in ("due", "add") or await state.get_state() != expected:
        await cb.answer("This picker expired.", show_alert=True)
        return
    tz = await get_user_tz(cb.from_user.id)
    now = datetime.now(tz)
    prefix = f"task_pick:{mode}"
    if action == "noop":
        await cb.answer()
        return
    if action == "back":
        if miniapp_kb(tz.key):
            await prompt_task_datetime(cb, mode, tz)
            await cb.answer()
            return
        await cb.message.edit_text(
            f"Choose a month, then a day and time ({tz.key}):",
            reply_markup=task_date_kb(prefix, now),
        )
        await cb.answer()
        return
    if action == "year":
        try:
            year = int(rest[0])
            if not now.year <= year <= now.year + 10:
                raise ValueError
        except (IndexError, ValueError):
            await cb.answer("This year is unavailable.", show_alert=True)
            return
        await cb.message.edit_text(
            f"Choose a month ({tz.key}):",
            reply_markup=task_date_kb(prefix, now, year=year),
        )
        await cb.answer()
        return
    if action == "month":
        try:
            month_date = datetime.strptime(rest[0], "%Y-%m")
            if (month_date.year, month_date.month) < (now.year, now.month) or month_date.year > now.year + 10:
                raise ValueError
        except (IndexError, ValueError):
            await cb.answer("This month is unavailable.", show_alert=True)
            return
        await cb.message.edit_text(
            f"Choose a day in {month_date:%B %Y} ({tz.key}):",
            reply_markup=task_day_kb(prefix, now, month_date.year, month_date.month),
        )
        await cb.answer()
        return
    if action == "confirm":
        raw = (await state.get_data()).get("picker_pending")
        if not raw:
            await cb.answer("Choose a time first.", show_alert=True)
            return
        source = SimpleNamespace(text=raw, from_user=cb.from_user, answer=cb.message.answer)
        if mode == "due":
            await task_due(source, state)
        else:
            await task_add_reminder_time(source, state)
        await cb.answer()
        return
    if action == "manual":
        await cb.message.edit_text("Send YYYY-MM-DD HH:MM in your timezone.", reply_markup=cancel_kb())
        await cb.answer()
        return
    if action == "date":
        try:
            chosen_day = datetime.strptime(rest[0], "%Y-%m-%d").date()
            if chosen_day < now.date() or chosen_day.year > now.year + 10:
                raise ValueError
        except (IndexError, ValueError):
            await cb.answer("This day is unavailable.", show_alert=True)
            return
        await state.update_data(picker_date=chosen_day.isoformat())
        await cb.message.edit_text(
            f"{chosen_day:%A %d %B %Y} in {tz.key}: choose a time or enter HH:MM.",
            reply_markup=time_choices_kb(f"task_pick:{mode}:time"),
        )
        await cb.answer()
        return
    if action == "time" and rest[0] == "manual":
        await cb.message.edit_text("Send the time as HH:MM for your chosen date.", reply_markup=cancel_kb())
        await cb.answer()
        return
    if action == "time":
        day = (await state.get_data()).get("picker_date")
        if not day:
            await cb.answer("Choose a date first.", show_alert=True)
            return
        raw = f"{day} {':'.join(rest)}"
    elif action == "relative":
        raw = (now + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    elif action == "tonight":
        tonight = now.replace(hour=20, minute=0, second=0, microsecond=0)
        raw = (tonight if tonight > now else tonight + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    elif action == "before" and mode == "add":
        tid = (await state.get_data()).get("task_id")
        async with AsyncSessionLocal() as db:
            task = (await db.execute(select(Task).where(
                Task.id == tid, Task.user_id == cb.from_user.id, Task.status == TaskStatus.OPEN,
            ))).scalar_one_or_none()
        if task is None or task.due_at is None:
            await cb.answer("This task has no deadline.", show_alert=True)
            return
        raw = (task.due_at.astimezone(tz) - timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    else:
        await cb.answer("Choose one of the listed options.")
        return
    selected = datetime.strptime(raw, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    if selected.astimezone(timezone.utc) <= utcnow():
        await cb.answer("Choose a future time.", show_alert=True)
        return
    await state.update_data(picker_pending=raw)
    await cb.message.edit_text(
        f"Confirm {('task deadline' if mode == 'due' else 'task reminder')}:\n"
        f"<b>{selected:%a %d %b %Y at %H:%M}</b> ({escape(tz.key)})",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Save", callback_data=f"task_pick:{mode}:confirm")],
            [InlineKeyboardButton(text="⬅️ Choose another date", callback_data=f"task_pick:{mode}:back")],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )
    await cb.answer()


@router.message(TaskCreateStates.due)
async def task_due(msg: Message, state: FSMContext):
    text = msg.text.strip().lower()
    selected_date = (await state.get_data()).get("picker_date")
    if len(text) == 5 and selected_date:
        text = f"{selected_date} {text}"
    tz = await get_user_tz(msg.from_user.id)
    now = datetime.now(tz)
    try:
        if text in ("skip", "no", "none", "-"):
            due = None
        elif " " in text:
            d_part, t_part = text.split(" ", 1)
            t = datetime.strptime(t_part, "%H:%M").time()
            if d_part == "today":
                d = now.date()
            elif d_part == "tomorrow":
                d = (now + timedelta(days=1)).date()
            else:
                d = datetime.strptime(d_part, "%Y-%m-%d").date()
            due = datetime.combine(d, t).replace(tzinfo=tz).astimezone(timezone.utc)
        else:
            raise ValueError
    except ValueError:
        await msg.answer("Couldn't parse. Try <code>2025-01-20 18:00</code> or 'skip'.",
                         parse_mode="HTML")
        return
    await _save_task(msg, state, due)


@router.callback_query(TaskCreateStates.due, F.data == "task_due:none")
async def task_due_none(cb: CallbackQuery, state: FSMContext):
    await _save_task(cb, state, None)


async def _save_task(source, state: FSMContext, due):
    data = await state.get_data()
    user_id = source.from_user.id
    async with AsyncSessionLocal() as db:
        task = Task(user_id=user_id, category_id=data.get("category_id"),
                    title=data["title"], description=data.get("forwarded_text"),
                    due_at=due, status=TaskStatus.OPEN)
        db.add(task)
        await db.commit()
        await db.refresh(task)
        tid = task.id

        if due is not None:
            fire = due - timedelta(hours=1)
            if fire > utcnow():
                rem = Reminder(user_id=user_id, task_id=tid, fire_at=fire, is_active=True)
                db.add(rem)
                await db.commit()
                await db.refresh(rem)
                schedule_task_reminder(rem.id, user_id, tid, fire)

    await state.clear()
    text = f"✅ Task <b>{escape(data['title'])}</b> saved."
    if due:
        text += f"\nDue: {due.astimezone(await get_user_tz(user_id)).strftime('%a %d %b %H:%M')}"

    if isinstance(source, CallbackQuery):
        await source.message.edit_text(text, parse_mode="HTML")
        await source.message.answer("Open the task to add more reminders.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗂 Open task", callback_data=f"task:open:{tid}")],
        ]))
        if WEBAPP_URL:
            await source.message.answer("Home button restored.", reply_markup=home_nav_kb())
        await source.answer()
    else:
        await source.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗂 Open task / add reminders", callback_data=f"task:open:{tid}")],
        ]))
        if WEBAPP_URL:
            await source.answer("Home button restored.", reply_markup=home_nav_kb())

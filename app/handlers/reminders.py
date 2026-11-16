"""Standalone recurring messages: no completion status or habit logs."""
import re
from types import SimpleNamespace
from datetime import time
from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

from app.bot import scheduler
from app.core.time import get_user_tz
from app.core.users import get_or_create_user
from app.services.scheduler import schedule_standalone_reminder
from app.ui.keyboards import cancel_kb, category_picker_kb, habit_kind_kb, home_nav_kb
from app.ui.time_choices import time_choices_kb
from app.ui.miniapp_keyboard import picker_keyboard
from app.config import WEBAPP_URL
from database import AsyncSessionLocal
from models import Reminder
from states import ForwardCaptureStates, HabitCreateStates, ReminderStates, TaskCreateStates

router = Router(name="reminders")
forward_router = Router(name="forward_reminders")
capture_router = Router(name="reminder_capture")
FREQUENCIES = {
    "daily": ("Every day", "0,1,2,3,4,5,6"),
    "weekdays": ("Weekdays (Mon–Fri)", "0,1,2,3,4"),
    "weekends": ("Weekends (Sat–Sun)", "5,6"),
}


def standalone_query(user_id: int):
    return select(Reminder).where(
        Reminder.user_id == user_id, Reminder.habit_id.is_(None),
        Reminder.task_id.is_(None),
        Reminder.time_of_day.is_not(None), Reminder.days_of_week.is_not(None),
    )


async def build_reminders_view(user_id: int):
    async with AsyncSessionLocal() as db:
        reminders = (await db.execute(
            standalone_query(user_id).order_by(Reminder.created_at, Reminder.id)
        )).scalars().all()
    tz = await get_user_tz(user_id)
    text = f"🔔 Your reminders\nTimes are in {tz.key}.\n\n"
    text += "Choose a reminder to view or edit." if reminders else "No reminders yet. Save a quote or anything you want to remember."
    text += "\nTip: send or forward a text message here to turn it into a reminder."
    rows = [[InlineKeyboardButton(text="➕ New reminder", callback_data="reminder:new")]]
    rows += [[InlineKeyboardButton(
        text=f"{'🔔' if rem.is_active else '⏸'} {rem.time_of_day:%H:%M} · {(rem.message or '')[:40]}",
        callback_data=f"reminder:open:{rem.id}",
    )] for rem in reminders]
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:root")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("reminders"))
async def reminders_command(msg: Message, state: FSMContext):
    await state.clear()
    await get_or_create_user(msg.from_user)
    text, kb = await build_reminders_view(msg.from_user.id)
    await msg.answer(text, reply_markup=kb)


@router.callback_query(F.data == "menu:reminders")
async def reminders_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await build_reminders_view(cb.from_user.id)
    await cb.message.edit_text(text, reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "reminder:new")
async def reminder_new(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await get_or_create_user(cb.from_user)
    await state.set_state(ReminderStates.text)
    await cb.message.answer("What would you like me to remind you of? Send or forward a quote or message (up to 3000 characters).", reply_markup=cancel_kb())
    await cb.answer()


@router.message(ReminderStates.text)
async def reminder_text(msg: Message, state: FSMContext):
    text = (msg.text or msg.caption or "").strip()
    if not text or len(text) > 3000:
        await msg.answer("Please send text between 1 and 3000 characters.", reply_markup=cancel_kb())
        return
    await state.update_data(message=text)
    await state.set_state(ReminderStates.frequency)
    await msg.answer("How often?", reply_markup=frequency_kb())


def frequency_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=label, callback_data=f"reminder_freq:{key}")]
            for key, (label, _) in FREQUENCIES.items()]
    rows.append([InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@forward_router.message(F.chat.type == "private", F.forward_origin)
async def forward_to_reminder(msg: Message, state: FSMContext):
    """Capture forwards before command and form handlers can consume them."""
    current = await state.get_state()
    if current == ReminderStates.text.state and (await state.get_data()).get("reminder_id"):
        await reminder_text(msg, state)
        return
    if current not in (None, ReminderStates.text.state):
        await msg.answer(
            "Please finish your current setup first, or tap Home to cancel it, "
            "then forward this message again."
        )
        return
    text = (msg.text or msg.caption or "").strip()
    if not text:
        await msg.answer(
            "I can save forwarded text or a media caption as a reminder. "
            "This message has no text; please send a written reminder instead."
        )
        return
    if len(text) > 3000:
        await msg.answer("This message is too long. Please send a shorter version (up to 3000 characters).")
        return
    await get_or_create_user(msg.from_user)
    await state.clear()
    await state.update_data(captured_text=text)
    await state.set_state(ForwardCaptureStates.choice)
    if msg.caption and not msg.text:
        await msg.answer("I'll use the caption. The attached media won't be included.")
    await msg.answer(
        f"How should I save this?\n\n{escape(text[:250])}{'…' if len(text) > 250 else ''}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗂 Task", callback_data="capture:task")],
            [InlineKeyboardButton(text="📋 Habit", callback_data="capture:habit")],
            [InlineKeyboardButton(text="🔔 Just a reminder", callback_data="capture:reminder")],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )


@forward_router.callback_query(ForwardCaptureStates.choice, F.data.startswith("capture:"))
async def choose_captured_type(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    text = data.get("captured_text")
    if not text:
        await state.clear()
        await cb.answer("This message expired. Please forward it again.", show_alert=True)
        return
    choice = cb.data.split(":", 1)[1]
    if choice == "reminder":
        await state.clear()
        await state.update_data(message=text)
        await state.set_state(ReminderStates.frequency)
        await cb.message.edit_text("How often?", reply_markup=frequency_kb())
    elif choice == "task":
        title = text.splitlines()[0][:200]
        await state.clear()
        await state.update_data(title=title, forwarded_text=text)
        await state.set_state(TaskCreateStates.category)
        kb = await category_picker_kb(cb.from_user.id, "task_cat")
        await cb.message.edit_text(
            f"Task: {escape(title)}\nChoose a category (or skip):",
            parse_mode="HTML", reply_markup=kb,
        )
    elif choice == "habit":
        name = text.splitlines()[0][:120]
        await state.clear()
        await state.update_data(name=name, forwarded_text=text)
        await state.set_state(HabitCreateStates.kind)
        await cb.message.edit_text(
            f"Habit: {escape(name)}\nDo you want to build or avoid it?",
            parse_mode="HTML", reply_markup=habit_kind_kb(),
        )
    else:
        await cb.answer("Choose one of the listed options.")
        return
    await cb.answer()


@capture_router.message(
    StateFilter(None), F.chat.type == "private", F.text | F.caption,
    ~F.text.startswith("/"), F.text != "🏠 Home",
)
async def capture_unmarked_message(msg: Message, state: FSMContext):
    """Accept Saved Messages/copies that arrive without forwarding metadata.

    Run after commands and form handlers; ordinary private messages are also
    a shortcut to creating a reminder when no setup is in progress.
    """
    await forward_to_reminder(msg, state)


@router.callback_query(ReminderStates.frequency, F.data.startswith("reminder_freq:"))
async def reminder_frequency(cb: CallbackQuery, state: FSMContext):
    key = cb.data.split(":", 1)[1]
    if key not in FREQUENCIES:
        await cb.answer("Choose one of the listed schedules.")
        return
    await state.update_data(days_of_week=FREQUENCIES[key][1])
    await state.set_state(ReminderStates.time)
    tz = await get_user_tz(cb.from_user.id)
    picker = picker_keyboard(tz.key, mode="time") if cb.message.chat.type == "private" else None
    if picker:
        await cb.message.edit_text(f"Choose a time in {tz.key}, or type HH:MM here.", reply_markup=cancel_kb())
        await cb.message.answer("Tap to open the time picker:", reply_markup=picker)
    else:
        await cb.message.edit_text(
            f"Choose a time in {tz.key}, or enter HH:MM:",
            reply_markup=time_choices_kb("reminder_time"),
        )
    await cb.answer()


@router.callback_query(ReminderStates.time, F.data.startswith("reminder_time:"))
async def reminder_time_choice(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split("reminder_time:", 1)[1]
    if choice == "manual":
        await cb.message.edit_text("Send a time in HH:MM format (for example 09:00).", reply_markup=cancel_kb())
        await cb.answer()
        return
    if choice == "back":
        await cb.message.edit_text("Choose a time or enter HH:MM:", reply_markup=time_choices_kb("reminder_time"))
        await cb.answer()
        return
    if choice == "confirm":
        choice = (await state.get_data()).get("selected_time")
        if not choice:
            await cb.answer("Choose a time first.", show_alert=True)
            return
        source = SimpleNamespace(text=choice, from_user=cb.from_user, answer=cb.message.answer)
        await reminder_time(source, state)
        await cb.answer()
        return
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", choice):
        await cb.answer("Choose a listed time.", show_alert=True)
        return
    await state.update_data(selected_time=choice)
    tz = await get_user_tz(cb.from_user.id)
    await cb.message.edit_text(
        f"Confirm reminder at {choice} ({tz.key})?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Save", callback_data="reminder_time:confirm")],
            [InlineKeyboardButton(text="⬅️ Choose another time", callback_data="reminder_time:back")],
        ]),
    )
    await cb.answer()
    return


@router.message(ReminderStates.time)
async def reminder_time(msg: Message, state: FSMContext):
    value = (msg.text or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        await msg.answer("Please send a valid 24-hour time, such as 09:00 or 21:30.", reply_markup=cancel_kb())
        return
    data = await state.get_data()
    hour, minute = map(int, value.split(":"))
    async with AsyncSessionLocal() as db:
        if data.get("reminder_id") is not None:
            rem = (await db.execute(standalone_query(msg.from_user.id).where(
                Reminder.id == data["reminder_id"]
            ))).scalar_one_or_none()
            if rem is None:
                await state.clear()
                await msg.answer("This reminder no longer exists. Open /reminders to create one.")
                return
        else:
            rem = Reminder(user_id=msg.from_user.id, is_active=True)
            db.add(rem)
        rem.message = data["message"]
        rem.days_of_week = data["days_of_week"]
        rem.time_of_day = time(hour, minute)
        await db.commit()
    if rem.is_active:
        await schedule_standalone_reminder(rem)
    await state.clear()
    text, kb = await build_reminders_view(msg.from_user.id)
    await msg.answer(f"✅ Reminder saved for {value}.\n\n{text}", reply_markup=kb)
    if WEBAPP_URL:
        await msg.answer("Home button restored.", reply_markup=home_nav_kb())


@router.callback_query(F.data.startswith("reminder:open:"))
async def reminder_open(cb: CallbackQuery):
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(standalone_query(cb.from_user.id).where(
            Reminder.id == int(cb.data.rsplit(":", 1)[1])
        ))).scalar_one_or_none()
    if rem is None:
        await cb.answer("Reminder not found.", show_alert=True)
        return
    label = next((label for label, days in FREQUENCIES.values() if days == rem.days_of_week), rem.days_of_week)
    tz = await get_user_tz(cb.from_user.id)
    rows = [
        [InlineKeyboardButton(text="⏸ Pause" if rem.is_active else "▶️ Resume", callback_data=f"reminder:toggle:{rem.id}")],
        [InlineKeyboardButton(text="✏️ Edit text and schedule", callback_data=f"reminder:edit:{rem.id}")],
        [InlineKeyboardButton(text="🗑 Delete", callback_data=f"reminder:delete:{rem.id}")],
        [InlineKeyboardButton(text="⬅️ Back", callback_data="menu:reminders")],
    ]
    await cb.message.edit_text(
        f"🔔 {escape(rem.message or '')}\n\n{escape(label)} at {rem.time_of_day:%H:%M} ({escape(tz.key)})\n"
        f"Status: {'Active' if rem.is_active else 'Paused'}",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("reminder:toggle:"))
async def reminder_toggle(cb: CallbackQuery):
    rid = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(standalone_query(cb.from_user.id).where(Reminder.id == rid))).scalar_one_or_none()
        if rem is None:
            await cb.answer("Reminder not found.", show_alert=True)
            return
        rem.is_active = not rem.is_active
        await db.commit()
    job_id = f"standalone_rem_{rid}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    if rem.is_active:
        await schedule_standalone_reminder(rem)
    await reminder_open(cb)


@router.callback_query(F.data.startswith("reminder:edit:"))
async def reminder_edit(cb: CallbackQuery, state: FSMContext):
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(standalone_query(cb.from_user.id).where(
            Reminder.id == int(cb.data.rsplit(":", 1)[1])
        ))).scalar_one_or_none()
    if rem is None:
        await cb.answer("Reminder not found.", show_alert=True)
        return
    await state.clear()
    await state.update_data(reminder_id=rem.id)
    await state.set_state(ReminderStates.text)
    await cb.message.answer("Send the reminder text, then choose its new schedule.", reply_markup=cancel_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("reminder:delete:"))
async def reminder_delete(cb: CallbackQuery, state: FSMContext):
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(standalone_query(cb.from_user.id).where(
            Reminder.id == int(cb.data.rsplit(":", 1)[1])
        ))).scalar_one_or_none()
        if rem is None:
            await cb.answer("Reminder not found.", show_alert=True)
            return
        await db.delete(rem)
        await db.commit()
    job_id = f"standalone_rem_{rem.id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)
    await reminders_menu(cb, state)

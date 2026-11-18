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
from app.i18n import set_language, tr
from database import AsyncSessionLocal
from models import Reminder
from states import BrowseStates, ForwardCaptureStates, HabitCreateStates, ReminderStates, TaskCreateStates
from app.handlers.reply_navigation import show_actions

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
    text = f"{tr('reminders.title')}\n{tr('reminders.timezone', timezone=tz.key)}\n\n"
    text += tr("reminders.choose") if reminders else tr("reminders.empty")
    for index, rem in enumerate(reminders, 1):
        preview = escape((rem.message or "").replace("\n", " ")[:90])
        text += f"\n{index}. {'🔔' if rem.is_active else '⏸'} {rem.time_of_day:%H:%M} · {preview}"
    text += "\n\n" + tr("reminders.tip")
    rows = [[InlineKeyboardButton(text=tr("reminders.new"), callback_data="reminder:new")]]
    rows += [[InlineKeyboardButton(
        text=f"{index}. {'🔔' if rem.is_active else '⏸'} {(rem.message or '').replace(chr(10), ' ')[:32]}",
        callback_data=f"reminder:open:{rem.id}",
    )] for index, rem in enumerate(reminders, 1)]
    rows.append([InlineKeyboardButton(text=tr("back"), callback_data="menu:root")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("reminders"))
async def reminders_command(msg: Message, state: FSMContext):
    await state.clear()
    user, _ = await get_or_create_user(msg.from_user)
    set_language(user.language)
    text, kb = await build_reminders_view(msg.from_user.id)
    await show_actions(msg, state, text, kb, parse_mode="HTML")


@router.callback_query(F.data == "menu:reminders")
async def reminders_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await build_reminders_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "reminder:new")
async def reminder_new(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    user, _ = await get_or_create_user(cb.from_user)
    set_language(user.language)
    await state.set_state(ReminderStates.text)
    await cb.message.answer(tr("reminders.ask_text"), reply_markup=cancel_kb())
    await cb.answer()


@router.message(ReminderStates.text)
async def reminder_text(msg: Message, state: FSMContext):
    text = (msg.text or msg.caption or "").strip()
    if not text or len(text) > 3000:
        await msg.answer(tr("reminders.invalid_text"), reply_markup=cancel_kb())
        return
    await state.update_data(message=text)
    await state.set_state(ReminderStates.frequency)
    await msg.answer(tr("reminders.how_often"), reply_markup=frequency_kb())


def frequency_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=tr(f"reminders.freq.{key}"), callback_data=f"reminder_freq:{key}")]
            for key, (label, _) in FREQUENCIES.items()]
    rows.append([InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@forward_router.message(F.chat.type == "private", F.forward_origin)
async def forward_to_reminder(msg: Message, state: FSMContext):
    """Capture forwards before command and form handlers can consume them."""
    current = await state.get_state()
    if current == ReminderStates.text.state and (await state.get_data()).get("reminder_id"):
        await reminder_text(msg, state)
        return
    if current not in (None, ReminderStates.text.state, BrowseStates.actions.state):
        await msg.answer(tr("forward.in_progress"))
        return
    text = (msg.text or msg.caption or "").strip()
    if not text:
        await msg.answer(tr("forward.no_text"))
        return
    if len(text) > 3000:
        await msg.answer(tr("forward.too_long"))
        return
    user, _ = await get_or_create_user(msg.from_user)
    set_language(user.language)
    await state.clear()
    await state.update_data(captured_text=text)
    await state.set_state(ForwardCaptureStates.choice)
    if msg.caption and not msg.text:
        await msg.answer(tr("forward.caption"))
    await msg.answer(
        f"{tr('forward.choose')}\n\n{escape(text[:250])}{'…' if len(text) > 250 else ''}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=tr("forward.task"), callback_data="capture:task")],
            [InlineKeyboardButton(text=tr("forward.habit"), callback_data="capture:habit")],
            [InlineKeyboardButton(text=tr("forward.reminder"), callback_data="capture:reminder")],
            [InlineKeyboardButton(text=tr("cancel"), callback_data="flow:cancel")],
        ]),
    )


@forward_router.callback_query(ForwardCaptureStates.choice, F.data.startswith("capture:"))
async def choose_captured_type(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    text = data.get("captured_text")
    if not text:
        await state.clear()
        await cb.answer(tr("forward.expired"), show_alert=True)
        return
    choice = cb.data.split(":", 1)[1]
    if choice == "reminder":
        await state.clear()
        await state.update_data(message=text)
        await state.set_state(ReminderStates.frequency)
        await cb.message.edit_text(tr("reminders.how_often"), reply_markup=frequency_kb())
    elif choice == "task":
        title = text.splitlines()[0][:200]
        await state.clear()
        await state.update_data(title=title, forwarded_text=text)
        await state.set_state(TaskCreateStates.category)
        kb = await category_picker_kb(cb.from_user.id, "task_cat")
        await cb.message.edit_text(
            tr("forward.task_prompt", title=escape(title)),
            parse_mode="HTML", reply_markup=kb,
        )
    elif choice == "habit":
        name = text.splitlines()[0][:120]
        await state.clear()
        await state.update_data(name=name, forwarded_text=text)
        await state.set_state(HabitCreateStates.kind)
        await cb.message.edit_text(
            tr("forward.habit_prompt", name=escape(name)),
            parse_mode="HTML", reply_markup=habit_kind_kb(),
        )
    else:
        await cb.answer("Choose one of the listed options.")
        return
    await cb.answer()


@capture_router.message(
    StateFilter(None, BrowseStates.actions), F.chat.type == "private", F.text | F.caption,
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
        await cb.message.edit_text(tr("reminders.choose_time", timezone=tz.key), reply_markup=cancel_kb())
        await cb.message.answer(tr("reminders.open_picker"), reply_markup=picker)
    else:
        await cb.message.edit_text(
            tr("reminders.choose_time", timezone=tz.key),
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
        tr("reminders.confirm_time", time=choice, timezone=tz.key),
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
    await msg.answer(tr("reminders.saved", time=value), reply_markup=home_nav_kb())
    await show_actions(msg, state, text, kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("reminder:open:"))
async def reminder_open(cb: CallbackQuery):
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(standalone_query(cb.from_user.id).where(
            Reminder.id == int(cb.data.rsplit(":", 1)[1])
        ))).scalar_one_or_none()
    if rem is None:
        await cb.answer("Reminder not found.", show_alert=True)
        return
    label = next((tr(f"reminders.freq.{key}") for key, (_, days) in FREQUENCIES.items() if days == rem.days_of_week), rem.days_of_week)
    tz = await get_user_tz(cb.from_user.id)
    rows = [
        [InlineKeyboardButton(text=tr("reminders.pause" if rem.is_active else "reminders.resume"), callback_data=f"reminder:toggle:{rem.id}")],
        [InlineKeyboardButton(text=tr("reminders.edit"), callback_data=f"reminder:edit:{rem.id}")],
        [InlineKeyboardButton(text=tr("delete"), callback_data=f"reminder:delete:{rem.id}")],
        [InlineKeyboardButton(text=tr("back"), callback_data="menu:reminders")],
    ]
    await cb.message.edit_text(
        f"🔔 {escape(rem.message or '')}\n\n{escape(label)} {tr('reminders.at')} {rem.time_of_day:%H:%M} ({escape(tz.key)})\n"
        f"{tr('reminders.status')}: {tr('reminders.active' if rem.is_active else 'reminders.paused')}",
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
    await cb.message.answer(tr("reminders.edit_prompt"), reply_markup=cancel_kb())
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

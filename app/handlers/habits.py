from datetime import date, datetime, time, timezone
from html import escape
import re
from types import SimpleNamespace

from aiogram import Router, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, CopyTextButton,
)
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, delete, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert

from database import AsyncSessionLocal
from models import (
    Habit, HabitLog, Category, Reminder,
    HabitKind, HabitFrequency, TrackingMode, LogStatus,
)
from states import HabitCreateStates, HabitReminderEditStates, HabitRenameStates
from app.core.time import get_user_tz, utcnow
from app.ui.keyboards import (
    cancel_kb, habit_kind_kb, home_nav_kb,
    habit_frequency_kb, category_picker_kb,
)
from app.ui.time_choices import time_choices_kb
from app.ui.miniapp_keyboard import picker_keyboard
from app.i18n import tr
from app.services.scheduler import (
    schedule_habit_reminder,
    habit_checkin_keyboard,
    defer_habit_until_2355,
    cancel_later_habit_reminder,
)
from app.bot import scheduler
from app.handlers._views import build_today_view, build_habits_view
from app.handlers.reply_navigation import show_actions

router = Router(name="habits")


# ============================================================
# List / Today — callbacks delegate to shared view builders
# ============================================================
@router.callback_query(F.data == "menu:habits")
async def habits_menu(cb: CallbackQuery):
    text, kb = await build_habits_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "menu:today")
async def today_view(cb: CallbackQuery):
    text, kb = await build_today_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("day:"))
async def day_view(cb: CallbackQuery):
    try:
        day = datetime.strptime(cb.data.split(":", 1)[1], "%Y%m%d").date()
    except (ValueError, AttributeError):
        await cb.answer("Invalid day.", show_alert=True)
        return
    tz = await get_user_tz(cb.from_user.id)
    if day > datetime.now(tz).date():
        await cb.answer("Future days cannot be logged.", show_alert=True)
        return
    text, kb = await build_today_view(cb.from_user.id, day=day)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


# ============================================================
# Open / Delete
# ============================================================
@router.callback_query(F.data.startswith("habit:open:"))
async def habit_open(cb: CallbackQuery):
    hid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        h = (await db.execute(
            select(Habit).where(Habit.id == hid, Habit.user_id == cb.from_user.id)
        )).scalar_one_or_none()
        rem = (await db.execute(
            select(Reminder).where(
                Reminder.habit_id == hid,
                Reminder.user_id == cb.from_user.id,
                Reminder.is_active.is_(True),
                Reminder.time_of_day.is_not(None),
            ).order_by(Reminder.id).limit(1)
        )).scalar_one_or_none()
    if not h:
        await cb.answer("Not found.", show_alert=True)
        return

    kind = "DO" if h.kind == HabitKind.DO else "DON'T"
    freq = ("daily" if h.frequency == HabitFrequency.DAILY
            else f"{h.target_per_period}× per week")
    reminder_label = rem.time_of_day.strftime("%H:%M") if rem else "Not set"
    tz = await get_user_tz(cb.from_user.id)
    text = (
        f"<b>{escape(h.name)}</b>\n"
        f"Kind: {kind}\n"
        f"Frequency: {freq}\n"
        f"🔔 Reminder: {reminder_label} ({tz.key})"
    )
    edit_label = "✏️ Edit reminder time" if rem else "🔔 Set reminder time"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✏️ Edit title", callback_data=f"habit:rename:{h.id}")],
        [InlineKeyboardButton(text=edit_label, callback_data=f"habit:edit_time:{h.id}")],
        [InlineKeyboardButton(text="🗑 Delete", callback_data=f"habit:delete:{h.id}")],
        [InlineKeyboardButton(text="⬅️ Back",   callback_data="menu:habits")],
    ])
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("habit:rename:"))
async def habit_rename_start(cb: CallbackQuery, state: FSMContext):
    hid = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(select(Habit).where(
            Habit.id == hid, Habit.user_id == cb.from_user.id
        ))).scalar_one_or_none()
    if habit is None:
        await cb.answer("Habit not found.", show_alert=True)
        return
    await state.clear()
    await state.update_data(habit_id=hid)
    await state.set_state(HabitRenameStates.title)
    await cb.message.edit_text(
        f"Current title:\n<code>{escape(habit.name)}</code>\n\n"
        "Tap Copy title, paste it into the chat box, edit it, then send it "
        "(1–120 characters).",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📋 Copy title", copy_text=CopyTextButton(text=habit.name))],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )
    await cb.answer()


@router.message(HabitRenameStates.title)
async def habit_rename_save(msg: Message, state: FSMContext):
    name = (msg.text or "").strip()
    if not 1 <= len(name) <= 120:
        await msg.answer("Send a habit title between 1 and 120 characters.", reply_markup=cancel_kb())
        return
    hid = (await state.get_data()).get("habit_id")
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(select(Habit).where(
            Habit.id == hid, Habit.user_id == msg.from_user.id
        ))).scalar_one_or_none()
        if habit is not None:
            habit.name = name
            await db.commit()
    await state.clear()
    if habit is None:
        await msg.answer("Habit not found. It may have been deleted.")
        return
    await show_actions(msg, state, f"✅ Habit renamed to <b>{escape(name)}</b>.",
                       InlineKeyboardMarkup(inline_keyboard=[
                           [InlineKeyboardButton(text="⬅️ Back to habit", callback_data=f"habit:open:{hid}")],
                       ]), parse_mode="HTML")


@router.callback_query(F.data.startswith("habit:delete:"))
async def habit_delete(cb: CallbackQuery):
    hid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Habit).where(
            Habit.id == hid, Habit.user_id == cb.from_user.id))
        await db.commit()

    await cb.answer("Deleted.")
    text, kb = await build_habits_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


# ============================================================
# Edit existing habit reminder time
# ============================================================
def _parse_hhmm(raw: str | None) -> time | None:
    """Accept exactly a 24-hour HH:MM time, or return None."""
    if not raw or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", raw.strip()):
        return None
    return datetime.strptime(raw.strip(), "%H:%M").time()


async def _set_habit_reminder_time(user_id: int, habit_id: int, new_time: time) -> bool:
    """Persist one active reminder per habit and immediately update its job.

    Returns False if the habit doesn't belong to the requesting Telegram user.
    """
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(
            select(Habit).where(Habit.id == habit_id, Habit.user_id == user_id)
        )).scalar_one_or_none()
        if habit is None:
            return False

        existing = (await db.execute(
            select(Reminder)
            .where(Reminder.habit_id == habit_id, Reminder.user_id == user_id)
            .where(Reminder.time_of_day.is_not(None))  # Don't reuse a 23:55 follow-up row.
            .order_by(Reminder.is_active.desc(), Reminder.id.asc())
        )).scalars().all()

        if existing:
            rem = existing[0]
            rem.time_of_day = new_time
            rem.days_of_week = "0,1,2,3,4,5,6"
            rem.is_active = True
        else:
            rem = Reminder(
                user_id=user_id,
                habit_id=habit_id,
                time_of_day=new_time,
                days_of_week="0,1,2,3,4,5,6",
                is_active=True,
            )
            db.add(rem)
            await db.flush()

        # Defensive cleanup if this habit had duplicate reminder rows.
        duplicate_ids = []
        for duplicate in existing[1:]:
            duplicate.is_active = False
            duplicate_ids.append(duplicate.id)

        rem_id = rem.id
        await db.commit()

    # Scheduler IDs are stable, so replace_existing=True moves the old job.
    for duplicate_id in duplicate_ids:
        job_id = f"habit_rem_{duplicate_id}"
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)
    await schedule_habit_reminder(rem_id, user_id, habit_id, new_time)
    return True


@router.callback_query(F.data.startswith("habit:edit_time:"))
async def habit_edit_reminder_time(cb: CallbackQuery, state: FSMContext):
    habit_id = int(cb.data.rsplit(":", 1)[1])
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(
            select(Habit).where(Habit.id == habit_id, Habit.user_id == cb.from_user.id)
        )).scalar_one_or_none()
    if habit is None:
        await cb.answer("Habit not found.", show_alert=True)
        return

    await state.clear()
    await state.update_data(reminder_edit_habit_id=habit_id)
    await state.set_state(HabitReminderEditStates.time)
    tz = await get_user_tz(cb.from_user.id)
    picker = picker_keyboard(tz.key, mode="time") if cb.message.chat.type == "private" else None
    instruction = "Tap Open time picker or send HH:MM." if picker else "Choose a time below or send HH:MM."
    await cb.message.answer(
        f"✏️ New reminder time for <b>{escape(habit.name)}</b>?\n\n"
        f"{instruction}\nTimezone: <code>{tz.key}</code>",
        parse_mode="HTML",
        reply_markup=picker or time_choices_kb("habit_time"),
    )
    await cb.answer()


@router.message(HabitReminderEditStates.time)
async def habit_edit_reminder_time_save(msg: Message, state: FSMContext):
    new_time = _parse_hhmm(msg.text)
    if new_time is None:
        await msg.answer("Invalid time. Please send HH:MM (e.g. 21:30), or tap Cancel.")
        return

    habit_id = (await state.get_data()).get("reminder_edit_habit_id")
    if habit_id is None:
        await state.clear()
        await msg.answer("Editing session expired. Open the habit and try again.")
        return

    if not await _set_habit_reminder_time(msg.from_user.id, habit_id, new_time):
        await state.clear()
        await msg.answer("Habit not found. It may have been deleted.")
        return

    await state.clear()
    tz = await get_user_tz(msg.from_user.id)
    await msg.answer(
        f"✅ Reminder time saved: <b>{new_time.strftime('%H:%M')}</b> "
        f"(<code>{tz.key}</code>).\n"
        "Your next notification will use this time.",
        parse_mode="HTML",
        reply_markup=home_nav_kb(),
    )


# ============================================================
# Create flow
# ============================================================
@router.callback_query(F.data == "habit:new")
async def habit_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(HabitCreateStates.name)
    await cb.message.answer(
        tr("habit.ask_name"),
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(HabitCreateStates.name)
async def habit_name(msg: Message, state: FSMContext):
    await state.update_data(name=msg.text.strip()[:120])
    await state.set_state(HabitCreateStates.kind)
    await msg.answer(
        tr("habit.ask_kind"),
        parse_mode="HTML",
        reply_markup=habit_kind_kb(),
    )


@router.callback_query(HabitCreateStates.kind, F.data.startswith("habit_kind:"))
async def habit_kind(cb: CallbackQuery, state: FSMContext):
    kind = HabitKind(cb.data.split(":")[1])
    await state.update_data(kind=kind.value)

    if kind == HabitKind.DONT:
        await state.update_data(
            frequency=HabitFrequency.DAILY.value,
            target_per_period=1,
        )
        await _ask_category(cb, state)
        return

    await state.set_state(HabitCreateStates.frequency)
    await cb.message.edit_text(tr("reminders.how_often"), reply_markup=habit_frequency_kb())
    await cb.answer()


@router.callback_query(HabitCreateStates.frequency, F.data.startswith("habit_freq:"))
async def habit_freq(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":")[1]
    if choice == "daily":
        await state.update_data(
            frequency=HabitFrequency.DAILY.value,
            target_per_period=1,
        )
        await _ask_category(cb, state)
        return

    await state.update_data(frequency=HabitFrequency.WEEKLY_QUOTA.value)
    await state.set_state(HabitCreateStates.quota)
    await cb.message.edit_text(
        tr("habit.ask_quota"),
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(HabitCreateStates.quota)
async def habit_quota(msg: Message, state: FSMContext):
    try:
        n = int(msg.text.strip())
        assert 1 <= n <= 7
    except (ValueError, AssertionError):
        await msg.answer(tr("habit.invalid_quota"))
        return

    await state.update_data(target_per_period=n)
    await state.set_state(HabitCreateStates.category)
    kb = await category_picker_kb(msg.from_user.id, "habit_cat")
    await msg.answer(tr("category.pick"), reply_markup=kb)


async def _ask_category(cb: CallbackQuery, state: FSMContext):
    await state.set_state(HabitCreateStates.category)
    kb = await category_picker_kb(cb.from_user.id, "habit_cat")
    await cb.message.edit_text(tr("category.pick"), reply_markup=kb)
    await cb.answer()


@router.callback_query(HabitCreateStates.category, F.data.startswith("habit_cat:"))
async def habit_category(cb: CallbackQuery, state: FSMContext):
    raw = cb.data.split(":")[1]
    await state.update_data(category_id=None if raw == "none" else int(raw))
    await _save(cb, state)


async def _save(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()

    async with AsyncSessionLocal() as db:
        h = Habit(
            user_id=cb.from_user.id,
            category_id=data.get("category_id"),
            name=data["name"],
            description=data.get("forwarded_text"),
            kind=HabitKind(data["kind"]),
            frequency=HabitFrequency(data["frequency"]),
            target_per_period=data.get("target_per_period", 1),
            tracking=TrackingMode.BINARY,
        )
        db.add(h)
        await db.commit()
        await db.refresh(h)
        hid = h.id

    await cb.message.edit_text(
        tr("habit.created", name=escape(data['name'])),
        parse_mode="HTML",
    )
    await cb.message.answer(
        tr("habit.ask_reminder"),
        reply_markup=(picker_keyboard((await get_user_tz(cb.from_user.id)).key, mode="time")
                      if cb.message.chat.type == "private" else None)
        or time_choices_kb("habit_time"),
    )

    # Keep only the pending id; drop the rest of the form data.
    await state.clear()
    await state.update_data(pending_reminder_habit_id=hid)
    await state.set_state(HabitCreateStates.reminder_time)
    await cb.answer()


@router.message(HabitCreateStates.reminder_time)
async def habit_reminder_time(msg: Message, state: FSMContext):
    t = _parse_hhmm(msg.text)
    if t is None:
        await msg.answer("Invalid. Send HH:MM (e.g. 21:30), or tap Cancel.")
        return

    data = await state.get_data()
    hid = data.get("pending_reminder_habit_id")
    if not hid:
        await state.clear()
        await msg.answer("Lost state. Try /menu.")
        return

    if not await _set_habit_reminder_time(msg.from_user.id, hid, t):
        await state.clear()
        await msg.answer("Habit not found. Please try creating it again.")
        return
    await state.clear()
    await msg.answer(
        tr("habit.reminder_saved", time=t.strftime('%H:%M')),
        parse_mode="HTML",
        reply_markup=home_nav_kb(),
    )


@router.callback_query(F.data.startswith("habit_time:"))
async def habit_time_choice(cb: CallbackQuery, state: FSMContext):
    current = await state.get_state()
    if current not in (HabitCreateStates.reminder_time.state, HabitReminderEditStates.time.state):
        await cb.answer("This time picker expired.", show_alert=True)
        return
    choice = cb.data.split("habit_time:", 1)[1]
    if choice == "manual":
        await cb.message.edit_text("Send a 24-hour time, such as 09:00.", reply_markup=cancel_kb())
        await cb.answer()
        return
    if choice == "back":
        await cb.message.edit_text("Choose a time or enter HH:MM:", reply_markup=time_choices_kb("habit_time"))
        await cb.answer()
        return
    if choice == "confirm":
        choice = (await state.get_data()).get("selected_time")
        if not choice:
            await cb.answer("Choose a time first.", show_alert=True)
            return
        source = SimpleNamespace(text=choice, from_user=cb.from_user, answer=cb.message.answer)
        if current == HabitCreateStates.reminder_time.state:
            await habit_reminder_time(source, state)
        else:
            await habit_edit_reminder_time_save(source, state)
        await cb.answer()
        return
    if _parse_hhmm(choice) is None:
        await cb.answer("Choose a listed time.", show_alert=True)
        return
    await state.update_data(selected_time=choice)
    tz = await get_user_tz(cb.from_user.id)
    await cb.message.edit_text(
        f"Confirm habit reminder at {choice} ({tz.key})?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Save", callback_data="habit_time:confirm")],
            [InlineKeyboardButton(text="⬅️ Choose another time", callback_data="habit_time:back")],
        ]),
    )
    await cb.answer()
    return


# ============================================================
# Check-ins from Today and from inline notification buttons.
# ============================================================
async def _save_checkin(user_id: int, habit_id: int, day: date, status: LogStatus) -> bool:
    """Validate habit ownership, upsert this day's log, and cancel any follow-up."""
    tz = await get_user_tz(user_id)
    today = datetime.now(tz).date()
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(select(Habit).where(
            Habit.id == habit_id,
            Habit.user_id == user_id,
            Habit.is_active.is_(True),
        ))).scalar_one_or_none()
        if habit is None:
            return False
        created = habit.created_at
        if created is not None:
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            if day < created.astimezone(tz).date():
                return False
        if day > today:
            return False
        statement = pg_insert(HabitLog).values(
            habit_id=habit_id, user_id=user_id, log_date=day,
            status=status, logged_at=utcnow(),
        )
        await db.execute(statement.on_conflict_do_update(
            index_elements=[HabitLog.habit_id, HabitLog.log_date],
            set_={"status": status, "logged_at": utcnow()},
        ))
        await db.commit()

    await cancel_later_habit_reminder(user_id, habit_id, day)
    return True


@router.callback_query(F.data.startswith("habit_ping:"))
async def habit_ping_action(cb: CallbackQuery):
    """Respond to Done/Missed/Later on a specific day's reminder."""
    try:
        prefix, habit_str, day_str, action = cb.data.split(":")
        if prefix != "habit_ping" or action not in ("done", "missed", "later"):
            raise ValueError
        habit_id = int(habit_str)
        day = datetime.strptime(day_str, "%Y%m%d").date()
    except (ValueError, AttributeError):
        await cb.answer("Invalid or expired button.", show_alert=True)
        return

    user_id = cb.from_user.id
    async with AsyncSessionLocal() as db:
        habit = (await db.execute(select(Habit).where(
            Habit.id == habit_id,
            Habit.user_id == user_id,
            Habit.is_active.is_(True),
        ))).scalar_one_or_none()
    if habit is None:
        await cb.answer("This habit was deleted or is unavailable.", show_alert=True)
        return

    if action == "later":
        outcome = await defer_habit_until_2355(user_id, habit_id, day)
        if outcome == "expired":
            await cb.answer("23:55 has passed for this day. Please check in now.", show_alert=True)
            return
        if outcome == "logged":
            await cb.answer("Already checked in for this day.", show_alert=True)
            return
        if outcome == "missing":
            await cb.answer("Habit not found.", show_alert=True)
            return
        tz = await get_user_tz(user_id)
        await cb.message.edit_text(
            f"🕒 <b>{escape(habit.name)}</b>\n"
            f"I'll remind you again at <b>23:55</b> ({escape(tz.key)}).\n"
            "You can still mark it done or missed now.",
            parse_mode="HTML",
            reply_markup=habit_checkin_keyboard(habit_id, habit.kind, day, allow_later=False),
        )
        await cb.answer("Reminder scheduled for 23:55.")
        return

    status = LogStatus.DONE if action == "done" else LogStatus.MISSED
    if not await _save_checkin(user_id, habit_id, day, status):
        await cb.answer("Habit not found.", show_alert=True)
        return
    label = ("🟢 Clean" if status == LogStatus.DONE else "🔴 Failed") if (
        habit.kind == HabitKind.DONT
    ) else ("✅ Done" if status == LogStatus.DONE else "❌ Missed")
    await cb.message.edit_text(
        f"<b>{escape(habit.name)}</b>\n{label} recorded for {day:%d %b %Y}.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Home", callback_data="menu:root")],
        ]),
    )
    await cb.answer("Saved!")


@router.callback_query(F.data.startswith("log:"))
async def log_habit(cb: CallbackQuery):
    try:
        parts = cb.data.split(":")
        if len(parts) == 3:
            _, hid_str, status_str = parts
            day_str = None
        elif len(parts) == 4:
            _, hid_str, day_str, status_str = parts
        else:
            raise ValueError
        hid, status = int(hid_str), LogStatus(status_str)
    except (ValueError, AttributeError):
        await cb.answer("Invalid check-in.", show_alert=True)
        return
    tz = await get_user_tz(cb.from_user.id)
    try:
        day = datetime.strptime(day_str, "%Y%m%d").date() if day_str else datetime.now(tz).date()
    except ValueError:
        await cb.answer("Invalid day.", show_alert=True)
        return
    if not await _save_checkin(cb.from_user.id, hid, day, status):
        await cb.answer("Habit or day unavailable.", show_alert=True)
        return

    await cb.answer("Logged.")
    text, kb = await build_today_view(cb.from_user.id, day=day)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)

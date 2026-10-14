from datetime import datetime

from aiogram import Router, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
)
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, delete, or_

from database import AsyncSessionLocal
from models import (
    Habit, HabitLog, Category, Reminder,
    HabitKind, HabitFrequency, TrackingMode, LogStatus,
)
from states import HabitCreateStates
from app.core.time import get_user_tz, utcnow
from app.ui.keyboards import (
    main_menu_kb, cancel_kb, habit_kind_kb,
    habit_frequency_kb, category_picker_kb,
)
from app.services.scheduler import schedule_habit_reminder
from app.handlers._views import build_today_view, build_habits_view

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
    if not h:
        await cb.answer("Not found.", show_alert=True)
        return

    kind = "DO" if h.kind == HabitKind.DO else "DON'T"
    freq = ("daily" if h.frequency == HabitFrequency.DAILY
            else f"{h.target_per_period}× per week")
    text = f"<b>{h.name}</b>\nKind: {kind}\nFrequency: {freq}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Delete", callback_data=f"habit:delete:{h.id}")],
        [InlineKeyboardButton(text="⬅️ Back",   callback_data="menu:habits")],
    ])
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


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
# Create flow
# ============================================================
@router.callback_query(F.data == "habit:new")
async def habit_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(HabitCreateStates.name)
    await cb.message.answer(
        "What's the habit? (e.g. 'Read 10 pages', 'No porn')",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(HabitCreateStates.name)
async def habit_name(msg: Message, state: FSMContext):
    await state.update_data(name=msg.text.strip()[:120])
    await state.set_state(HabitCreateStates.kind)
    await msg.answer(
        "Habit to <b>build</b> or vice to <b>avoid</b>?",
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
    await cb.message.edit_text("How often?", reply_markup=habit_frequency_kb())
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
        "How many times per week? (1–7)",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(HabitCreateStates.quota)
async def habit_quota(msg: Message, state: FSMContext):
    try:
        n = int(msg.text.strip())
        assert 1 <= n <= 7
    except (ValueError, AssertionError):
        await msg.answer("Send a number between 1 and 7.")
        return

    await state.update_data(target_per_period=n)
    await state.set_state(HabitCreateStates.category)
    kb = await category_picker_kb(msg.from_user.id, "habit_cat")
    await msg.answer("Pick a category (or skip):", reply_markup=kb)


async def _ask_category(cb: CallbackQuery, state: FSMContext):
    await state.set_state(HabitCreateStates.category)
    kb = await category_picker_kb(cb.from_user.id, "habit_cat")
    await cb.message.edit_text("Pick a category (or skip):", reply_markup=kb)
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
        f"✅ Habit <b>{data['name']}</b> created.",
        parse_mode="HTML",
    )
    await cb.message.answer(
        "Set a reminder time? Send HH:MM, or /cancel to skip.",
        reply_markup=cancel_kb(),
    )

    # Keep only the pending id; drop the rest of the form data.
    await state.clear()
    await state.update_data(pending_reminder_habit_id=hid)
    await state.set_state(HabitCreateStates.reminder_time)
    await cb.answer()


@router.message(HabitCreateStates.reminder_time)
async def habit_reminder_time(msg: Message, state: FSMContext):
    try:
        t = datetime.strptime(msg.text.strip(), "%H:%M").time()
    except ValueError:
        await msg.answer("Invalid. Send HH:MM or /cancel.")
        return

    data = await state.get_data()
    hid = data.get("pending_reminder_habit_id")
    if not hid:
        await state.clear()
        await msg.answer("Lost state. Try /menu.")
        return

    async with AsyncSessionLocal() as db:
        rem = Reminder(
            user_id=msg.from_user.id,
            habit_id=hid,
            time_of_day=t,
            days_of_week="0,1,2,3,4,5,6",
            is_active=True,
        )
        db.add(rem)
        await db.commit()
        await db.refresh(rem)
        rid = rem.id

    await schedule_habit_reminder(rid, msg.from_user.id, hid, t)
    await state.clear()
    await msg.answer(
        f"🔔 Reminder set for <b>{t.strftime('%H:%M')}</b>.",
        parse_mode="HTML",
        reply_markup=main_menu_kb(),
    )


# ============================================================
# Logging
# ============================================================
@router.callback_query(F.data.startswith("log:"))
async def log_habit(cb: CallbackQuery):
    _, hid_str, status_str = cb.data.split(":")
    hid, status = int(hid_str), LogStatus(status_str)
    tz = await get_user_tz(cb.from_user.id)
    today = datetime.now(tz).date()

    async with AsyncSessionLocal() as db:
        log = (await db.execute(
            select(HabitLog).where(
                HabitLog.habit_id == hid,
                HabitLog.log_date == today,
            )
        )).scalar_one_or_none()
        if log is None:
            db.add(HabitLog(
                habit_id=hid,
                user_id=cb.from_user.id,
                log_date=today,
                status=status,
            ))
        else:
            log.status = status
            log.logged_at = utcnow()
        await db.commit()

    await cb.answer("Logged.")
    text, kb = await build_today_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
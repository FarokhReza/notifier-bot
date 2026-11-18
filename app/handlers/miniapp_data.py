"""Receive Mini App selections before text-only FSM handlers."""
import json
import re
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.core.time import get_user_tz
from app.ui.keyboards import home_nav_kb
from states import HabitCreateStates, HabitReminderEditStates, ReminderStates, SettingsStates

from . import settings, tasks
from app.i18n import tr

router = Router(name="miniapp_data")


@router.message(F.chat.type == "private", F.web_app_data)
async def receive_miniapp_data(msg: Message, state: FSMContext):
    try:
        payload = json.loads(msg.web_app_data.data)
        kind = payload.get("type")
    except (ValueError, TypeError, AttributeError):
        kind = None
        payload = {}
    if kind == "task_datetime":
        await tasks.task_miniapp_result(msg, state)
        return
    if kind == "timezone":
        value = payload.get("value")
        try:
            if not isinstance(value, str) or not 1 <= len(value) <= 64:
                raise ValueError
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            await msg.answer(tr("settings.invalid_timezone"), reply_markup=home_nav_kb())
            return
        await state.clear()
        await settings.save_timezone_from_miniapp(msg, value)
        await state.set_state(SettingsStates.menu)
        return

    current = await state.get_state()
    if kind != "local_time" or current not in (
        ReminderStates.time.state, HabitCreateStates.reminder_time.state,
        HabitReminderEditStates.time.state,
    ):
        await msg.answer("This picker has expired. Open the reminder again.", reply_markup=home_nav_kb())
        return
    value = payload.get("value")
    try:
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError
        datetime.strptime(value, "%H:%M")
    except ValueError:
        await msg.answer("Please choose a valid time in the picker.", reply_markup=home_nav_kb())
        return

    tz = await get_user_tz(msg.from_user.id)
    await state.update_data(selected_time=value)
    callback = "reminder_time:confirm" if current == ReminderStates.time.state else "habit_time:confirm"
    await msg.answer("Time received. Confirm it below:", reply_markup=home_nav_kb())
    await msg.answer(
        f"Confirm reminder at <b>{value}</b> ({escape(tz.key)})?",
        parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Save", callback_data=callback)],
            [InlineKeyboardButton(text="❌ Cancel", callback_data="flow:cancel")],
        ]),
    )

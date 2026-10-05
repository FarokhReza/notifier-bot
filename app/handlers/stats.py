from datetime import datetime, timedelta
from aiogram import Router, F
from aiogram.types import CallbackQuery
from sqlalchemy import select, func

from database import AsyncSessionLocal
from models import Habit, HabitLog, Task, LogStatus, TaskStatus
from app.core.time import get_user_tz
from app.ui.keyboards import back_kb

router = Router(name="stats")


@router.callback_query(F.data == "menu:stats")
async def stats_menu(cb: CallbackQuery):
    tz = await get_user_tz(cb.from_user.id)
    today = datetime.now(tz).date()

    async with AsyncSessionLocal() as db:
        hcount = (await db.execute(select(func.count()).select_from(Habit).where(
            Habit.user_id == cb.from_user.id, Habit.is_active == True))).scalar() or 0
        today_done = (await db.execute(select(func.count()).select_from(HabitLog).where(
            HabitLog.user_id == cb.from_user.id,
            HabitLog.log_date == today,
            HabitLog.status == LogStatus.DONE))).scalar() or 0
        open_tasks = (await db.execute(select(func.count()).select_from(Task).where(
            Task.user_id == cb.from_user.id, Task.status == TaskStatus.OPEN))).scalar() or 0

    text = (f"<b>Stats</b>\n"
            f"Active habits: {hcount}\n"
            f"Habits done today: {today_done}/{hcount}\n"
            f"Open tasks: {open_tasks}")
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_kb())
    await cb.answer()


@router.callback_query(F.data == "menu:settings")
async def settings_menu(cb: CallbackQuery):
    tz = await get_user_tz(cb.from_user.id)
    await cb.message.edit_text(
        f"<b>Settings</b>\nTimezone: <code>{tz.zone}</code>",
        parse_mode="HTML", reply_markup=back_kb())
    await cb.answer()
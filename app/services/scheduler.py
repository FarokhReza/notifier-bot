import logging

from sqlalchemy import select
from database import AsyncSessionLocal
from models import Habit, Task, Reminder, HabitKind, TaskStatus

from app.bot import bot, scheduler

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from datetime import datetime, time, timezone

log = logging.getLogger("scheduler")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------- fire functions ----------
async def fire_habit_reminder(user_id: int, habit_id: int) -> None:
    async with AsyncSessionLocal() as db:
        h = (await db.execute(select(Habit).where(Habit.id == habit_id))).scalar_one_or_none()
    if not h or not h.is_active:
        return
    tag = "🚫" if h.kind == HabitKind.DONT else "✅"
    try:
        await bot.send_message(
            user_id,
            f"⏰ <b>{tag} {h.name}</b>\nTime for your check-in.",
            parse_mode="HTML",
        )
    except Exception as e:
        log.warning("habit reminder failed for %s: %s", user_id, e)


async def fire_task_reminder(user_id: int, task_id: int) -> None:
    async with AsyncSessionLocal() as db:
        t = (await db.execute(select(Task).where(Task.id == task_id))).scalar_one_or_none()
    if not t or t.status != TaskStatus.OPEN:
        return
    try:
        await bot.send_message(
            user_id,
            f"⏳ <b>Task due soon:</b> {t.title}",
            parse_mode="HTML",
        )
    except Exception as e:
        log.warning("task reminder failed for %s: %s", user_id, e)


# ---------- scheduling helpers ----------
def schedule_habit_reminder(rem_id: int, user_id: int, habit_id: int, t: time) -> None:
    scheduler.add_job(
        fire_habit_reminder,
        trigger=CronTrigger(hour=t.hour, minute=t.minute, timezone="UTC"),
        args=[user_id, habit_id],
        id=f"habit_rem_{rem_id}",
        replace_existing=True,
    )


def schedule_task_reminder(rem_id: int, user_id: int, task_id: int, fire_at: datetime) -> None:
    scheduler.add_job(
        fire_task_reminder,
        trigger=DateTrigger(run_date=fire_at),
        args=[user_id, task_id],
        id=f"task_rem_{rem_id}",
        replace_existing=True,
    )


async def restore_schedules() -> None:
    async with AsyncSessionLocal() as db:
        r = await db.execute(select(Reminder).where(Reminder.is_active == True))
        for rem in r.scalars().all():
            if rem.habit_id and rem.time_of_day:
                schedule_habit_reminder(rem.id, rem.user_id, rem.habit_id, rem.time_of_day)
            elif rem.task_id and rem.fire_at and rem.fire_at > utcnow():
                schedule_task_reminder(rem.id, rem.user_id, rem.task_id, rem.fire_at)
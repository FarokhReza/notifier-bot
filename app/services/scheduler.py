import logging
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from database import AsyncSessionLocal
from models import Habit, Task, Reminder, User, HabitKind, TaskStatus
from app.bot import bot, scheduler

from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger


log = logging.getLogger("scheduler")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------
# Fire functions
# ----------------------------------------------------------------
async def fire_habit_reminder(user_id: int, habit_id: int) -> None:
    async with AsyncSessionLocal() as db:
        h = (await db.execute(
            select(Habit).where(Habit.id == habit_id)
        )).scalar_one_or_none()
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
        t = (await db.execute(
            select(Task).where(Task.id == task_id)
        )).scalar_one_or_none()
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


# ----------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------
async def _user_tz_name(user_id: int) -> str:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_id)
        )).scalar_one_or_none()
    return user.timezone if user and user.timezone else "UTC"


def _safe_zone(tz_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("UTC")


# ----------------------------------------------------------------
# Schedule helpers
# ----------------------------------------------------------------
async def schedule_habit_reminder(rem_id: int, user_id: int, habit_id: int, t: time) -> None:
    tz_name = await _user_tz_name(user_id)
    tz = _safe_zone(tz_name)

    scheduler.add_job(
        fire_habit_reminder,
        trigger=CronTrigger(hour=t.hour, minute=t.minute, timezone=tz),
        args=[user_id, habit_id],
        id=f"habit_rem_{rem_id}",
        replace_existing=True,
    )
    log.info("scheduled habit_rem_%s at %s (%s)", rem_id, t, tz_name)


def schedule_task_reminder(rem_id: int, user_id: int, task_id: int, fire_at: datetime) -> None:
    scheduler.add_job(
        fire_task_reminder,
        trigger=DateTrigger(run_date=fire_at),
        args=[user_id, task_id],
        id=f"task_rem_{rem_id}",
        replace_existing=True,
    )
    log.info("scheduled task_rem_%s at %s", rem_id, fire_at)


# ----------------------------------------------------------------
# Bulk operations
# ----------------------------------------------------------------
async def restore_schedules() -> None:
    async with AsyncSessionLocal() as db:
        rems = (await db.execute(
            select(Reminder).where(Reminder.is_active == True)
        )).scalars().all()

    for rem in rems:
        if rem.habit_id and rem.time_of_day:
            await schedule_habit_reminder(
                rem.id, rem.user_id, rem.habit_id, rem.time_of_day
            )
        elif rem.task_id and rem.fire_at and rem.fire_at > utcnow():
            schedule_task_reminder(
                rem.id, rem.user_id, rem.task_id, rem.fire_at
            )


async def reschedule_user_reminders(user_id: int) -> None:
    """Remove and re-add every active reminder for this user.
    Called after the user's timezone changes.
    """
    async with AsyncSessionLocal() as db:
        rems = (await db.execute(
            select(Reminder).where(
                Reminder.user_id == user_id,
                Reminder.is_active == True,
            )
        )).scalars().all()

    for rem in rems:
        try:
            scheduler.remove_job(f"habit_rem_{rem.id}")
        except Exception:
            pass
        try:
            scheduler.remove_job(f"task_rem_{rem.id}")
        except Exception:
            pass

        if rem.habit_id and rem.time_of_day:
            await schedule_habit_reminder(
                rem.id, rem.user_id, rem.habit_id, rem.time_of_day
            )
        elif rem.task_id and rem.fire_at:
            schedule_task_reminder(
                rem.id, rem.user_id, rem.task_id, rem.fire_at
            )
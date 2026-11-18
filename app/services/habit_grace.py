"""Fill unanswered habit days after 48 hours from their local midnight."""
import logging
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from database import AsyncSessionLocal
from models import Habit, HabitLog, LogStatus, User

log = logging.getLogger(__name__)
GRACE_PERIOD = timedelta(hours=48)


def missed_deadline(day: date, tz: ZoneInfo) -> datetime:
    """UTC instant 48 elapsed hours after the day ends in the user's timezone."""
    next_midnight = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    return next_midnight.astimezone(timezone.utc) + GRACE_PERIOD


def _timezone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


async def mark_unanswered_days_missed(*, catch_up: bool = False, now_utc: datetime | None = None) -> int:
    """Mark eligible active habit days without changing any existing check-ins.

    Startup catches up since each habit was created. Regular sweeps revisit
    recent dates only, so the work stays bounded as the database grows.
    """
    now = now_utc or datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        habits = (await db.execute(
            select(Habit, User.timezone).join(User, Habit.user_id == User.telegram_id)
            .where(Habit.is_active.is_(True))
        )).all()

        pending = []
        count = 0
        for habit, tz_name in habits:
            tz = _timezone(tz_name)
            created = habit.created_at or now
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            first_day = created.astimezone(tz).date()
            today = now.astimezone(tz).date()
            start = first_day if catch_up else max(first_day, today - timedelta(days=5))
            day = start
            while day <= today - timedelta(days=3):
                if missed_deadline(day, tz) <= now:
                    pending.append({
                        "habit_id": habit.id, "user_id": habit.user_id,
                        "log_date": day, "status": LogStatus.MISSED, "logged_at": now,
                    })
                day += timedelta(days=1)
                if len(pending) >= 500:
                    await db.execute(pg_insert(HabitLog).values(pending).on_conflict_do_nothing(
                        index_elements=[HabitLog.habit_id, HabitLog.log_date]))
                    count += len(pending)
                    pending.clear()
        if pending:
            await db.execute(pg_insert(HabitLog).values(pending).on_conflict_do_nothing(
                index_elements=[HabitLog.habit_id, HabitLog.log_date]))
            count += len(pending)
        await db.commit()
    if count:
        log.info("checked %s overdue habit days for missing status", count)
    return count

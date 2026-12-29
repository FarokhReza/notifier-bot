"""Daily reminders, interactive habit check-ins, and one-time 23:55 follow-ups."""

import logging
from datetime import date, datetime, time, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from sqlalchemy import select

from database import AsyncSessionLocal
from models import Habit, HabitKind, HabitLog, Reminder, Task, TaskStatus, User
from app.bot import bot, scheduler
from app.ui.keyboards import home_nav_kb
from app.i18n import normalize_language, tr

log = logging.getLogger("scheduler")
LATER_PREFIX = "habit_later:"
LATER_TIME = time(23, 55)
LATER_RETRY_DELAY = timedelta(seconds=30)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _later_message(day: date) -> str:
    return f"{LATER_PREFIX}{day.isoformat()}"


def _later_day(message: str | None) -> date | None:
    if not message or not message.startswith(LATER_PREFIX):
        return None
    try:
        return date.fromisoformat(message[len(LATER_PREFIX):])
    except ValueError:
        return None


def _later_job_id(habit_id: int, day: date) -> str:
    # One scheduler job per habit and local calendar day, even after repeated taps.
    return f"habit_later_{habit_id}_{day:%Y%m%d}"


def _later_run_at(day: date, tz: ZoneInfo) -> datetime:
    """23:55 on the given calendar day in this user's timezone, expressed as UTC."""
    return datetime.combine(day, LATER_TIME, tzinfo=tz).astimezone(timezone.utc)


def habit_checkin_keyboard(
    habit_id: int, kind: HabitKind, day: date, *, allow_later: bool, lang: str | None = None
) -> InlineKeyboardMarkup:
    token = f"habit_ping:{habit_id}:{day:%Y%m%d}"
    if kind == HabitKind.DONT:
        yes_label, no_label = tr("today.clean_button", lang=lang), tr("today.failed_button", lang=lang)
    else:
        yes_label, no_label = tr("today.done_button", lang=lang), tr("today.missed_button", lang=lang)

    rows = [[
        InlineKeyboardButton(text=yes_label, callback_data=f"{token}:done"),
        InlineKeyboardButton(text=no_label, callback_data=f"{token}:missed"),
    ]]
    if allow_later:
        rows.append([InlineKeyboardButton(
            text=tr("habit.later", lang=lang), callback_data=f"{token}:later"
        )])
    rows.append([InlineKeyboardButton(text=tr("nav.home", lang=lang), callback_data="menu:root")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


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


def _recurring_due_today(rem: Reminder, local_now: datetime) -> bool:
    """Whether this reminder's scheduled local time has passed today."""
    day = local_now.date()
    if not rem.time_of_day or rem.last_sent_on == day:
        return False
    if local_now.time() < rem.time_of_day:
        return False
    if rem.habit_id is None and str(local_now.weekday()) not in (rem.days_of_week or "").split(","):
        return False
    # A reminder first created after today's scheduled time starts tomorrow.
    created_at = getattr(rem, "created_at", None)
    if created_at is not None:
        created_local = created_at.astimezone(local_now.tzinfo)
        if created_local.date() == day and created_local.time() > rem.time_of_day:
            return False
    return True


def _schedule_recurring_retry(reminder_id: int, kind: str, args: list[int]) -> None:
    scheduler.add_job(
        fire_habit_reminder if kind == "habit" else fire_standalone_reminder,
        trigger=DateTrigger(run_date=utcnow() + timedelta(minutes=5)),
        args=args, id=f"{kind}_retry_{reminder_id}", replace_existing=True,
    )


async def fire_habit_reminder(reminder_id: int, user_id: int, habit_id: int) -> None:
    """Send a due daily check-in once, unless the habit is logged today."""
    tz = _safe_zone(await _user_tz_name(user_id))
    retry = False
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(select(Reminder).where(
            Reminder.id == reminder_id, Reminder.user_id == user_id,
            Reminder.habit_id == habit_id, Reminder.is_active.is_(True),
            Reminder.time_of_day.is_not(None), Reminder.fire_at.is_(None),
        ).with_for_update())).scalar_one_or_none()
        local_now = utcnow().astimezone(tz)
        if rem is None or not _recurring_due_today(rem, local_now):
            return
        day = local_now.date()
        lang = normalize_language((await db.execute(select(User.language).where(
            User.telegram_id == user_id
        ))).scalar_one_or_none())
        habit = (await db.execute(select(Habit).where(
            Habit.id == habit_id, Habit.user_id == user_id, Habit.is_active.is_(True)
        ))).scalar_one_or_none()
        logged = (await db.execute(select(HabitLog.id).where(
            HabitLog.habit_id == habit_id,
            HabitLog.user_id == user_id,
            HabitLog.log_date == day,
        ))).scalar_one_or_none() if habit else None
        if not habit or logged is not None:
            return

        tag = "🚫" if habit.kind == HabitKind.DONT else "✅"
        can_defer = local_now.time() < LATER_TIME
        try:
            await bot.send_message(
                user_id,
                tr("habit.prompt", lang=lang, tag=tag, name=escape(habit.name)),
                parse_mode="HTML",
                reply_markup=habit_checkin_keyboard(habit_id, habit.kind, day, allow_later=can_defer, lang=lang),
            )
        except Exception as exc:
            log.warning("habit reminder %s failed for %s: %s", reminder_id, user_id, exc)
            retry = True
        else:
            rem.last_sent_on = day
            await db.commit()
    if retry:
        _schedule_recurring_retry(reminder_id, "habit", [reminder_id, user_id, habit_id])


async def fire_task_reminder(reminder_id: int) -> None:
    retry_at = None
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(select(Reminder).where(
            Reminder.id == reminder_id, Reminder.is_active.is_(True),
            Reminder.task_id.is_not(None), Reminder.delivered_at.is_(None),
        ).with_for_update())).scalar_one_or_none()
        if rem is None:
            return
        task = (await db.execute(select(Task).where(
            Task.id == rem.task_id, Task.user_id == rem.user_id
        ))).scalar_one_or_none()
        if not task or task.status != TaskStatus.OPEN:
            rem.is_active = False
            await db.commit()
            return
        lang = normalize_language((await db.execute(select(User.language).where(
            User.telegram_id == rem.user_id
        ))).scalar_one_or_none())
        label = tr("task.delayed_reminder" if rem.fire_at and utcnow() - rem.fire_at > timedelta(minutes=5) else "task.reminder", lang=lang)
        try:
            await bot.send_message(
                rem.user_id,
                f"⏳ <b>{label}:</b> {escape(task.title)}",
                parse_mode="HTML",
                reply_markup=home_nav_kb(lang),
            )
        except Exception as exc:
            log.warning("task reminder %s failed for %s: %s", reminder_id, rem.user_id, exc)
            retry_at = utcnow() + timedelta(minutes=5)
        else:
            rem.delivered_at = utcnow()
            rem.is_active = False
            await db.commit()
    if retry_at is not None:
        schedule_task_reminder(reminder_id, rem.user_id, rem.task_id, retry_at)


def _schedule_later_job(reminder_id: int, habit_id: int, day: date, run_at: datetime) -> None:
    scheduler.add_job(
        fire_later_habit_reminder,
        trigger=DateTrigger(run_date=run_at),
        args=[reminder_id],
        id=_later_job_id(habit_id, day),
        replace_existing=True,
    )


async def defer_habit_until_2355(user_id: int, habit_id: int, day: date) -> str:
    """Return 'scheduled', 'logged', 'expired', or 'missing'.

    A separate one-shot Reminder row stores the follow-up. Its message contains
    the local calendar day. This survives restarts without a schema migration.
    """
    tz = _safe_zone(await _user_tz_name(user_id))
    now = utcnow()
    fire_at = _later_run_at(day, tz)
    if day != now.astimezone(tz).date() or fire_at <= now:
        return "expired"

    async with AsyncSessionLocal() as db:
        # Serialize concurrent 'Later' taps for the same habit (Postgres row lock).
        habit = (await db.execute(select(Habit).where(
            Habit.id == habit_id, Habit.user_id == user_id,
            Habit.is_active.is_(True)
        ).with_for_update())).scalar_one_or_none()
        if habit is None:
            return "missing"
        logged = (await db.execute(select(HabitLog.id).where(
            HabitLog.habit_id == habit_id, HabitLog.user_id == user_id,
            HabitLog.log_date == day,
        ))).scalar_one_or_none()
        if logged is not None:
            return "logged"

        existing = (await db.execute(select(Reminder).where(
            Reminder.habit_id == habit_id,
            Reminder.user_id == user_id,
            Reminder.message == _later_message(day),
            Reminder.is_active.is_(True),
        ).order_by(Reminder.id).limit(1))).scalar_one_or_none()
        if existing is None:
            existing = Reminder(
                user_id=user_id, habit_id=habit_id,
                message=_later_message(day), fire_at=fire_at,
                is_active=True,
            )
            db.add(existing)
            await db.flush()
        else:
            existing.fire_at = fire_at
        reminder_id = existing.id
        await db.commit()

    _schedule_later_job(reminder_id, habit_id, day, fire_at)
    return "scheduled"


async def cancel_later_habit_reminder(user_id: int, habit_id: int, day: date) -> None:
    """Stop a deferred notification when user checks in from any screen."""
    async with AsyncSessionLocal() as db:
        rems = (await db.execute(select(Reminder).where(
            Reminder.user_id == user_id,
            Reminder.habit_id == habit_id,
            Reminder.message == _later_message(day),
            Reminder.is_active.is_(True),
        ))).scalars().all()
        for rem in rems:
            rem.is_active = False
        if rems:
            await db.commit()
    job_id = _later_job_id(habit_id, day)
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)


async def fire_later_habit_reminder(reminder_id: int) -> None:
    """Deliver a pending follow-up while its local check-in day is still open."""
    retry_at = None
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(select(Reminder).where(
            Reminder.id == reminder_id,
            Reminder.is_active.is_(True),
            Reminder.fire_at.is_not(None),
            Reminder.delivered_at.is_(None),
        ).with_for_update())).scalar_one_or_none()
        if rem is None:
            return
        day = _later_day(rem.message)
        if day is None or rem.habit_id is None:
            return
        user = await db.get(User, rem.user_id)
        if user is None:
            return
        tz = _safe_zone(user.timezone or "UTC")
        now = utcnow()
        if now.astimezone(tz).date() != day:
            rem.is_active = False
            await db.commit()
            return
        if rem.fire_at > now:
            return

        habit = (await db.execute(select(Habit).where(
            Habit.id == rem.habit_id, Habit.user_id == rem.user_id,
            Habit.is_active.is_(True)
        ))).scalar_one_or_none()
        logged = (await db.execute(select(HabitLog.id).where(
            HabitLog.habit_id == rem.habit_id,
            HabitLog.user_id == rem.user_id,
            HabitLog.log_date == day,
        ))).scalar_one_or_none()
        if habit is None or logged is not None:
            rem.is_active = False
            await db.commit()
            return

        lang = normalize_language(user.language)
        try:
            await bot.send_message(
                rem.user_id,
                tr("habit.followup", lang=lang, day=day.isoformat(), name=escape(habit.name)),
                parse_mode="HTML",
                reply_markup=habit_checkin_keyboard(habit.id, habit.kind, day, allow_later=False, lang=lang),
            )
        except (TelegramNetworkError, TelegramServerError, TelegramRetryAfter, TimeoutError) as exc:
            log.warning("Follow-up %s failed temporarily: %s", reminder_id, exc)
            delay = timedelta(seconds=exc.retry_after) if isinstance(exc, TelegramRetryAfter) else LATER_RETRY_DELAY
            next_attempt = utcnow() + delay
            if next_attempt.astimezone(tz).date() == day:
                rem.fire_at = retry_at = next_attempt
            else:
                rem.is_active = False
        except TelegramAPIError as exc:
            log.warning("Follow-up %s could not be delivered: %s", reminder_id, exc)
            rem.is_active = False
        else:
            rem.delivered_at = utcnow()
            rem.is_active = False
        await db.commit()

    if retry_at is not None:
        _schedule_later_job(reminder_id, rem.habit_id, day, retry_at)


async def schedule_habit_reminder(rem_id: int, user_id: int, habit_id: int, t: time) -> None:
    tz_name = await _user_tz_name(user_id)
    tz = _safe_zone(tz_name)
    scheduler.add_job(
        fire_habit_reminder,
        trigger=CronTrigger(hour=t.hour, minute=t.minute, timezone=tz),
        args=[rem_id, user_id, habit_id],
        id=f"habit_rem_{rem_id}",
        replace_existing=True,
    )
    log.info("scheduled habit_rem_%s at %s (%s)", rem_id, t, tz_name)


async def fire_standalone_reminder(reminder_id: int) -> None:
    """Send saved text without check-ins or habit/task tracking."""
    retry = False
    async with AsyncSessionLocal() as db:
        rem = (await db.execute(select(Reminder).where(
            Reminder.id == reminder_id, Reminder.is_active.is_(True),
            Reminder.habit_id.is_(None), Reminder.task_id.is_(None),
            Reminder.time_of_day.is_not(None), Reminder.fire_at.is_(None),
        ).with_for_update())).scalar_one_or_none()
        if rem is None or not rem.message:
            return
        tz_name = (await db.execute(select(User.timezone).where(
            User.telegram_id == rem.user_id
        ))).scalar_one_or_none() or "UTC"
        lang = normalize_language((await db.execute(select(User.language).where(
            User.telegram_id == rem.user_id
        ))).scalar_one_or_none())
        tz = _safe_zone(tz_name)
        local_now = utcnow().astimezone(tz)
        if not _recurring_due_today(rem, local_now):
            return
        try:
            await bot.send_message(
                rem.user_id, f"🔔 {rem.message}", parse_mode=None,
                reply_markup=home_nav_kb(lang),
            )
        except Exception as exc:
            log.warning("standalone reminder %s failed: %s", reminder_id, exc)
            retry = True
        else:
            rem.last_sent_on = local_now.date()
            await db.commit()
    if retry:
        _schedule_recurring_retry(reminder_id, "standalone", [reminder_id])


async def schedule_standalone_reminder(rem: Reminder) -> None:
    tz = _safe_zone(await _user_tz_name(rem.user_id))
    scheduler.add_job(
        fire_standalone_reminder,
        trigger=CronTrigger(
            day_of_week=rem.days_of_week,
            hour=rem.time_of_day.hour, minute=rem.time_of_day.minute, timezone=tz,
        ),
        args=[rem.id], id=f"standalone_rem_{rem.id}", replace_existing=True,
    )


def schedule_task_reminder(rem_id: int, user_id: int, task_id: int, fire_at: datetime) -> None:
    scheduler.add_job(
        fire_task_reminder,
        trigger=DateTrigger(run_date=fire_at),
        args=[rem_id],
        id=f"task_rem_{rem_id}",
        replace_existing=True,
    )
    log.info("scheduled task_rem_%s at %s", rem_id, fire_at)


async def _schedule_today_catchup(rem: Reminder, delay_seconds: int) -> bool:
    tz = _safe_zone(await _user_tz_name(rem.user_id))
    if not _recurring_due_today(rem, utcnow().astimezone(tz)):
        return False
    habit = rem.habit_id is not None
    scheduler.add_job(
        fire_habit_reminder if habit else fire_standalone_reminder,
        trigger=DateTrigger(run_date=utcnow() + timedelta(seconds=delay_seconds)),
        args=[rem.id, rem.user_id, rem.habit_id] if habit else [rem.id],
        id=f"{'habit' if habit else 'standalone'}_catchup_{rem.id}",
        replace_existing=True,
    )
    return True


def _reminder_job_id(rem: Reminder, later_day: date | None) -> str:
    if rem.habit_id is not None:
        return _later_job_id(rem.habit_id, later_day) if later_day else f"habit_rem_{rem.id}"
    if rem.task_id is not None:
        return f"task_rem_{rem.id}"
    return f"standalone_rem_{rem.id}"


async def restore_schedules(*, missing_only: bool = False) -> None:
    """Restore persisted reminders, leaving registered jobs in place during reconciliation."""
    async with AsyncSessionLocal() as db:
        rems = (await db.execute(select(Reminder).where(
            Reminder.is_active.is_(True)
        ))).scalars().all()

    overdue_task_count = 0
    catchup_count = 0
    for rem in rems:
        day = _later_day(rem.message)
        if missing_only and scheduler.get_job(_reminder_job_id(rem, day)) is not None:
            continue
        if rem.habit_id and day is not None and rem.fire_at:
            run_at = rem.fire_at
            if run_at <= utcnow():
                # Restart during 23:55-23:59: deliver the pending follow-up late.
                tz = _safe_zone(await _user_tz_name(rem.user_id))
                if utcnow().astimezone(tz).date() != day:
                    # A follow-up from yesterday should not stay active forever.
                    await cancel_later_habit_reminder(rem.user_id, rem.habit_id, day)
                    continue
                run_at = utcnow() + timedelta(seconds=2)
            if missing_only and scheduler.get_job(_reminder_job_id(rem, day)) is not None:
                continue
            _schedule_later_job(rem.id, rem.habit_id, day, run_at)
        elif rem.habit_id and rem.time_of_day:
            await schedule_habit_reminder(rem.id, rem.user_id, rem.habit_id, rem.time_of_day)
            if await _schedule_today_catchup(rem, 2 * (catchup_count + 1)):
                catchup_count += 1
        elif rem.task_id and rem.fire_at and rem.delivered_at is None:
            if rem.fire_at > utcnow():
                run_at = rem.fire_at
            else:
                # A one-shot job vanished while the bot was offline. Spread
                # catch-up deliveries to avoid a burst after a long outage.
                overdue_task_count += 1
                run_at = utcnow() + timedelta(seconds=2 * overdue_task_count)
            schedule_task_reminder(rem.id, rem.user_id, rem.task_id, run_at)
        elif rem.habit_id is None and rem.task_id is None and rem.time_of_day and rem.days_of_week:
            await schedule_standalone_reminder(rem)
            if await _schedule_today_catchup(rem, 2 * (catchup_count + 1)):
                catchup_count += 1


async def reschedule_user_reminders(user_id: int) -> None:
    """Rebuild reminders after timezone edit, including today's due pings."""
    tz = _safe_zone(await _user_tz_name(user_id))
    async with AsyncSessionLocal() as db:
        rems = (await db.execute(select(Reminder).where(
            Reminder.user_id == user_id,
            Reminder.is_active.is_(True),
        ))).scalars().all()

        deferred_jobs = []
        now = utcnow()
        for rem in rems:
            day = _later_day(rem.message)
            if rem.habit_id and day is not None and rem.fire_at:
                target = _later_run_at(day, tz)
                if day == now.astimezone(tz).date():
                    if target <= now:
                        target = max(rem.fire_at, now + timedelta(seconds=2))
                        if target.astimezone(tz).date() != day:
                            rem.is_active = False
                            continue
                    rem.fire_at = target
                    deferred_jobs.append((rem.id, rem.habit_id, day, target))
                else:
                    rem.is_active = False
        await db.commit()

    overdue_task_count = 0
    catchup_count = 0
    for rem in rems:
        day = _later_day(rem.message)
        job_id = _reminder_job_id(rem, day)
        if scheduler.get_job(job_id):
            scheduler.remove_job(job_id)
        if rem.habit_id and day is None:
            catchup_id = f"habit_catchup_{rem.id}"
        elif rem.habit_id is None and rem.task_id is None:
            catchup_id = f"standalone_catchup_{rem.id}"
        else:
            catchup_id = None
        if catchup_id and scheduler.get_job(catchup_id):
            scheduler.remove_job(catchup_id)
        if rem.habit_id and day is not None:
            continue
        if rem.habit_id and rem.time_of_day:
            await schedule_habit_reminder(rem.id, rem.user_id, rem.habit_id, rem.time_of_day)
            if await _schedule_today_catchup(rem, 2 * (catchup_count + 1)):
                catchup_count += 1
        elif rem.task_id and rem.fire_at and rem.delivered_at is None:
            if rem.fire_at > utcnow():
                run_at = rem.fire_at
            else:
                overdue_task_count += 1
                run_at = utcnow() + timedelta(seconds=2 * overdue_task_count)
            schedule_task_reminder(rem.id, rem.user_id, rem.task_id, run_at)
        elif rem.habit_id is None and rem.task_id is None and rem.time_of_day and rem.days_of_week:
            await schedule_standalone_reminder(rem)
            if await _schedule_today_catchup(rem, 2 * (catchup_count + 1)):
                catchup_count += 1

    for rem_id, habit_id, day, run_at in deferred_jobs:
        _schedule_later_job(rem_id, habit_id, day, run_at)

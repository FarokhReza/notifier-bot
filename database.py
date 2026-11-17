import os
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv
from sqlalchemy import text

from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
    AsyncSession,
)
from models import Base

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL missing in .env")

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,
    pool_recycle=1800,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def init_db() -> None:
    """Create tables if they don't exist. Safe to run repeatedly."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        has_language_column = await conn.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'users' "
            "AND column_name = 'language')"
        ))
        if not has_language_column:
            await conn.execute(text(
                "ALTER TABLE users ADD COLUMN language VARCHAR(8) NOT NULL DEFAULT 'en'"
            ))
        # create_all does not add columns to an existing table. On upgrade,
        # retire already-due legacy task reminders: older code never recorded
        # successful sends, so replaying them could produce duplicates.
        has_delivery_column = await conn.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'reminders' "
            "AND column_name = 'delivered_at')"
        ))
        if not has_delivery_column:
            await conn.execute(text(
                "ALTER TABLE reminders ADD COLUMN delivered_at TIMESTAMPTZ"
            ))
            await conn.execute(text(
                "UPDATE reminders SET delivered_at = fire_at, is_active = false "
                "WHERE task_id IS NOT NULL AND fire_at IS NOT NULL "
                "AND fire_at <= now() AND is_active = true"
            ))

        has_last_sent_column = await conn.scalar(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'reminders' "
            "AND column_name = 'last_sent_on')"
        ))
        if not has_last_sent_column:
            await conn.execute(text("ALTER TABLE reminders ADD COLUMN last_sent_on DATE"))
            # Older versions did not record recurring sends. Suppress catch-up
            # for already-due reminders on this first startup to avoid a
            # duplicate if today's scheduled message was sent before upgrade.
            rows = (await conn.execute(text(
                "SELECT r.id, r.time_of_day, r.days_of_week, r.habit_id, "
                "u.timezone FROM reminders AS r JOIN users AS u "
                "ON u.telegram_id = r.user_id WHERE r.is_active = true "
                "AND r.time_of_day IS NOT NULL AND r.fire_at IS NULL "
                "AND r.task_id IS NULL"
            ))).all()
            already_due = []
            for row in rows:
                try:
                    tz = ZoneInfo(row.timezone or "UTC")
                except (ZoneInfoNotFoundError, ValueError):
                    tz = ZoneInfo("UTC")
                now_local = datetime.now(tz)
                if now_local.time() < row.time_of_day:
                    continue
                if row.habit_id is None and str(now_local.weekday()) not in (row.days_of_week or "").split(","):
                    continue
                already_due.append({"id": row.id, "day": now_local.date()})
            if already_due:
                await conn.execute(text(
                    "UPDATE reminders SET last_sent_on = :day WHERE id = :id"
                ), already_due)

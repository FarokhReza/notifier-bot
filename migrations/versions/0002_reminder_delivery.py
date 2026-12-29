"""Adopt or add user language and reminder delivery tracking."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from alembic import op
from sqlalchemy import Column, Date, DateTime, String, inspect, text


revision = "0002_reminder_delivery"
down_revision = "0001_initial"


def upgrade() -> None:
    conn = op.get_bind()
    inspector = inspect(conn)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "language" not in user_columns:
        op.add_column("users", Column("language", String(8), nullable=False, server_default="en"))

    reminder_columns = {column["name"] for column in inspector.get_columns("reminders")}
    if "delivered_at" not in reminder_columns:
        op.add_column("reminders", Column("delivered_at", DateTime(timezone=True)))
        # Older versions never recorded sends. Avoid replaying past task alerts.
        op.execute(
            "UPDATE reminders SET delivered_at = fire_at, is_active = false "
            "WHERE task_id IS NOT NULL AND fire_at <= now() AND is_active = true"
        )

    if "last_sent_on" not in reminder_columns:
        op.add_column("reminders", Column("last_sent_on", Date))
        _backfill_recurring_reminders(conn)


def _backfill_recurring_reminders(conn) -> None:
    # Suppress catch-up for today's legacy reminders that might already have been sent.
    rows = conn.execute(text(
        "SELECT r.id, r.time_of_day, r.days_of_week, r.habit_id, u.timezone "
        "FROM reminders AS r JOIN users AS u ON u.telegram_id = r.user_id "
        "WHERE r.is_active = true AND r.time_of_day IS NOT NULL "
        "AND r.fire_at IS NULL AND r.task_id IS NULL"
    ))
    now = datetime.now(timezone.utc)
    already_due = []
    for row in rows:
        try:
            tz = ZoneInfo(row.timezone or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            tz = ZoneInfo("UTC")
        local_now = now.astimezone(tz)
        if local_now.time() < row.time_of_day:
            continue
        if row.habit_id is None and str(local_now.weekday()) not in (row.days_of_week or "").split(","):
            continue
        already_due.append({"id": row.id, "day": local_now.date()})
    if already_due:
        conn.execute(text("UPDATE reminders SET last_sent_on = :day WHERE id = :id"), already_due)


def downgrade() -> None:
    raise NotImplementedError("Adopted delivery state cannot be safely downgraded.")

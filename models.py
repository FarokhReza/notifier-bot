import enum
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, Column, Date, DateTime, Enum, ForeignKey,
    Integer, String, Text, Time, UniqueConstraint, Index, CheckConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, relationship


def utcnow() -> datetime:
    """Timezone-aware UTC now. Used as a column default everywhere."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# ==================================================================
# Enums
# ==================================================================
class HabitKind(str, enum.Enum):
    DO   = "do"      # build a habit ("read 10 pages")
    DONT = "dont"    # avoid a vice ("no porn")


class TrackingMode(str, enum.Enum):
    """How a habit is measured. Only BINARY used today.
    COUNTER / DURATION / CHECKLIST reserved for future."""
    BINARY    = "binary"
    COUNTER   = "counter"
    DURATION  = "duration"
    CHECKLIST = "checklist"


class HabitFrequency(str, enum.Enum):
    DAILY        = "daily"
    WEEKLY_QUOTA = "weekly_quota"


class LogStatus(str, enum.Enum):
    DONE    = "done"
    MISSED  = "missed"
    SKIPPED = "skipped"


class TaskStatus(str, enum.Enum):
    OPEN      = "open"
    DONE      = "done"
    CANCELLED = "cancelled"


# ==================================================================
# User
# ==================================================================
class User(Base):
    __tablename__ = "users"

    telegram_id = Column(BigInteger, primary_key=True)
    username    = Column(String(128), nullable=True)
    timezone    = Column(String(64), nullable=False, default="UTC")
    language    = Column(String(8), nullable=False, default="en")
    created_at  = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    categories = relationship("Category", back_populates="user", cascade="all, delete-orphan")
    habits     = relationship("Habit",    back_populates="user", cascade="all, delete-orphan")
    logs       = relationship("HabitLog", back_populates="user", cascade="all, delete-orphan")
    tasks      = relationship("Task",     back_populates="user", cascade="all, delete-orphan")
    reminders  = relationship("Reminder", back_populates="user", cascade="all, delete-orphan")


# ==================================================================
# Category — shared global seeds + user-private custom categories
# ==================================================================
class Category(Base):
    __tablename__ = "categories"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    user_id    = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"),
                        nullable=True, index=True)          # NULL = global
    name       = Column(String(64), nullable=False)
    emoji      = Column(String(8),  nullable=True)
    is_global  = Column(Boolean, nullable=False, default=False)
    sort_order = Column(Integer, nullable=False, default=100)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user   = relationship("User", back_populates="categories")
    habits = relationship("Habit", back_populates="category")
    tasks  = relationship("Task",  back_populates="category")

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_category_user_name"),
        CheckConstraint(
            "(is_global = true AND user_id IS NULL) "
            "OR (is_global = false AND user_id IS NOT NULL)",
            name="ck_category_scope",
        ),
    )


# ==================================================================
# Habit — recurring, tracked daily or N/week. Binary today.
# ==================================================================
class Habit(Base):
    __tablename__ = "habits"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    user_id     = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"),
                         nullable=False, index=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"),
                         nullable=True)

    name        = Column(String(128), nullable=False)
    description = Column(Text, nullable=True)

    kind        = Column(Enum(HabitKind), nullable=False)
    tracking    = Column(Enum(TrackingMode), nullable=False, default=TrackingMode.BINARY)
    frequency   = Column(Enum(HabitFrequency), nullable=False, default=HabitFrequency.DAILY)

    # Only used when frequency = WEEKLY_QUOTA (e.g. gym → 3)
    target_per_period = Column(Integer, nullable=False, default=1)

    # Reserved for COUNTER/DURATION modes — unused when tracking=BINARY
    target_value = Column(Integer, nullable=True)      # e.g. 8 (glasses), 30 (minutes)
    unit         = Column(String(16), nullable=True)   # e.g. "glasses", "min"

    # Reserved for CHECKLIST mode — list of sub-item strings
    checklist    = Column(JSONB, nullable=True)

    is_active   = Column(Boolean, nullable=False, default=True)
    created_at  = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user      = relationship("User", back_populates="habits")
    category  = relationship("Category", back_populates="habits")
    logs      = relationship("HabitLog", back_populates="habit", cascade="all, delete-orphan")
    reminders = relationship("Reminder", back_populates="habit")

    __table_args__ = (
        Index("ix_habits_user_active", "user_id", "is_active"),
        CheckConstraint("target_per_period >= 1", name="ck_habit_target_positive"),
    )


# ==================================================================
# HabitLog — one row per habit per day
# ==================================================================
class HabitLog(Base):
    __tablename__ = "habit_logs"

    id         = Column(Integer, primary_key=True, autoincrement=True)
    habit_id   = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    user_id    = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"),
                        nullable=False, index=True)

    log_date   = Column(Date, nullable=False, index=True)
    status     = Column(Enum(LogStatus), nullable=False)

    # Reserved for COUNTER / DURATION modes. NULL for binary habits.
    value      = Column(Integer, nullable=True)

    # Free-form extras (checklist results, mood, etc.) — future-proof
    meta       = Column(JSONB, nullable=True)

    note       = Column(Text, nullable=True)
    logged_at  = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    habit = relationship("Habit", back_populates="logs")
    user  = relationship("User",  back_populates="logs")

    __table_args__ = (
        UniqueConstraint("habit_id", "log_date", name="uq_habit_log_day"),
    )


# ==================================================================
# Task — one-off, has a deadline, lives in a category
# ==================================================================
class Task(Base):
    __tablename__ = "tasks"

    id          = Column(Integer, primary_key=True, autoincrement=True)
    user_id     = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"),
                         nullable=False, index=True)
    category_id = Column(Integer, ForeignKey("categories.id", ondelete="SET NULL"),
                         nullable=True)

    title       = Column(String(256), nullable=False)
    description = Column(Text, nullable=True)

    status      = Column(Enum(TaskStatus), nullable=False, default=TaskStatus.OPEN)

    due_at       = Column(DateTime(timezone=True), nullable=True, index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at   = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    # Reserved for later — priority, subtasks, tags. Not used now.
    priority = Column(Integer, nullable=True)
    tags     = Column(JSONB, nullable=True)

    user      = relationship("User", back_populates="tasks")
    category  = relationship("Category", back_populates="tasks")
    reminders = relationship("Reminder", back_populates="task")

    __table_args__ = (
        Index("ix_tasks_user_status_due", "user_id", "status", "due_at"),
    )


# ==================================================================
# Reminder — can be attached to a habit, a task, or stand alone
# ==================================================================
class Reminder(Base):
    __tablename__ = "reminders"

    id      = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"),
                     nullable=False, index=True)

    # Exactly one of these should be set (or none for a general ping):
    habit_id = Column(Integer, ForeignKey("habits.id", ondelete="CASCADE"), nullable=True)
    task_id  = Column(Integer, ForeignKey("tasks.id",  ondelete="CASCADE"), nullable=True)

    # For habits: HH:MM in user's timezone, repeated on selected weekdays.
    # For tasks: leave time_of_day NULL and use fire_at instead (one-shot).
    time_of_day  = Column(Time, nullable=True)
    days_of_week = Column(String(20), nullable=True)     # "0,1,2,3,4,5,6" Mon=0
    fire_at      = Column(DateTime(timezone=True), nullable=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    last_sent_on = Column(Date, nullable=True)  # local day of the last recurring delivery

    message    = Column(Text, nullable=True)
    is_active  = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user  = relationship("User",  back_populates="reminders")
    habit = relationship("Habit", back_populates="reminders")
    task  = relationship("Task",  back_populates="reminders")

    __table_args__ = (
        CheckConstraint(
            "habit_id IS NOT NULL OR task_id IS NOT NULL "
            "OR (time_of_day IS NOT NULL AND days_of_week IS NOT NULL) "
            "OR fire_at IS NOT NULL",
            name="ck_reminder_has_target",
        ),
    )

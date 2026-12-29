"""Create the original Notifier schema and adopt existing tables."""

from alembic import op
from sqlalchemy import inspect


revision = "0001_initial"
down_revision = None

# This snapshot must stay independent of the application models.
ENUMS = {
    "habitkind": "CREATE TYPE habitkind AS ENUM ('DO', 'DONT')",
    "trackingmode": "CREATE TYPE trackingmode AS ENUM ('BINARY', 'COUNTER', 'DURATION', 'CHECKLIST')",
    "habitfrequency": "CREATE TYPE habitfrequency AS ENUM ('DAILY', 'WEEKLY_QUOTA')",
    "taskstatus": "CREATE TYPE taskstatus AS ENUM ('OPEN', 'DONE', 'CANCELLED')",
    "logstatus": "CREATE TYPE logstatus AS ENUM ('DONE', 'MISSED', 'SKIPPED')",
}

SCHEMA = {
    "users": (
        """
CREATE TABLE IF NOT EXISTS users (
    telegram_id BIGSERIAL NOT NULL,
    username VARCHAR(128),
    timezone VARCHAR(64) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (telegram_id)
)
        """,
    ),
    "categories": (
        """
CREATE TABLE IF NOT EXISTS categories (
    id SERIAL NOT NULL,
    user_id BIGINT,
    name VARCHAR(64) NOT NULL,
    emoji VARCHAR(8),
    is_global BOOLEAN NOT NULL,
    sort_order INTEGER NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_category_user_name UNIQUE (user_id, name),
    CONSTRAINT ck_category_scope CHECK (
        (is_global = true AND user_id IS NULL) OR (is_global = false AND user_id IS NOT NULL)
    ),
    FOREIGN KEY(user_id) REFERENCES users (telegram_id) ON DELETE CASCADE
)
        """,
        "CREATE INDEX IF NOT EXISTS ix_categories_user_id ON categories (user_id)",
    ),
    "habits": (
        """
CREATE TABLE IF NOT EXISTS habits (
    id SERIAL NOT NULL,
    user_id BIGINT NOT NULL,
    category_id INTEGER,
    name VARCHAR(128) NOT NULL,
    description TEXT,
    kind habitkind NOT NULL,
    tracking trackingmode NOT NULL,
    frequency habitfrequency NOT NULL,
    target_per_period INTEGER NOT NULL,
    target_value INTEGER,
    unit VARCHAR(16),
    checklist JSONB,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_habit_target_positive CHECK (target_per_period >= 1),
    FOREIGN KEY(user_id) REFERENCES users (telegram_id) ON DELETE CASCADE,
    FOREIGN KEY(category_id) REFERENCES categories (id) ON DELETE SET NULL
)
        """,
        "CREATE INDEX IF NOT EXISTS ix_habits_user_active ON habits (user_id, is_active)",
        "CREATE INDEX IF NOT EXISTS ix_habits_user_id ON habits (user_id)",
    ),
    "tasks": (
        """
CREATE TABLE IF NOT EXISTS tasks (
    id SERIAL NOT NULL,
    user_id BIGINT NOT NULL,
    category_id INTEGER,
    title VARCHAR(256) NOT NULL,
    description TEXT,
    status taskstatus NOT NULL,
    due_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    priority INTEGER,
    tags JSONB,
    PRIMARY KEY (id),
    FOREIGN KEY(user_id) REFERENCES users (telegram_id) ON DELETE CASCADE,
    FOREIGN KEY(category_id) REFERENCES categories (id) ON DELETE SET NULL
)
        """,
        "CREATE INDEX IF NOT EXISTS ix_tasks_due_at ON tasks (due_at)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_user_id ON tasks (user_id)",
        "CREATE INDEX IF NOT EXISTS ix_tasks_user_status_due ON tasks (user_id, status, due_at)",
    ),
    "habit_logs": (
        """
CREATE TABLE IF NOT EXISTS habit_logs (
    id SERIAL NOT NULL,
    habit_id INTEGER NOT NULL,
    user_id BIGINT NOT NULL,
    log_date DATE NOT NULL,
    status logstatus NOT NULL,
    value INTEGER,
    meta JSONB,
    note TEXT,
    logged_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT uq_habit_log_day UNIQUE (habit_id, log_date),
    FOREIGN KEY(habit_id) REFERENCES habits (id) ON DELETE CASCADE,
    FOREIGN KEY(user_id) REFERENCES users (telegram_id) ON DELETE CASCADE
)
        """,
        "CREATE INDEX IF NOT EXISTS ix_habit_logs_habit_id ON habit_logs (habit_id)",
        "CREATE INDEX IF NOT EXISTS ix_habit_logs_log_date ON habit_logs (log_date)",
        "CREATE INDEX IF NOT EXISTS ix_habit_logs_user_id ON habit_logs (user_id)",
    ),
    "reminders": (
        """
CREATE TABLE IF NOT EXISTS reminders (
    id SERIAL NOT NULL,
    user_id BIGINT NOT NULL,
    habit_id INTEGER,
    task_id INTEGER,
    time_of_day TIME WITHOUT TIME ZONE,
    days_of_week VARCHAR(20),
    fire_at TIMESTAMP WITH TIME ZONE,
    message TEXT,
    is_active BOOLEAN NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT ck_reminder_has_target CHECK (
        habit_id IS NOT NULL OR task_id IS NOT NULL OR fire_at IS NOT NULL
        OR (time_of_day IS NOT NULL AND days_of_week IS NOT NULL)
    ),
    FOREIGN KEY(user_id) REFERENCES users (telegram_id) ON DELETE CASCADE,
    FOREIGN KEY(habit_id) REFERENCES habits (id) ON DELETE CASCADE,
    FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
)
        """,
        "CREATE INDEX IF NOT EXISTS ix_reminders_user_id ON reminders (user_id)",
    ),
}


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    for name, ddl in ENUMS.items():
        if not inspector.has_type(name):
            op.execute(ddl)
    for table, statements in SCHEMA.items():
        if not inspector.has_table(table):
            for ddl in statements:
                op.execute(ddl)


def downgrade() -> None:
    raise NotImplementedError("The baseline can adopt existing tables and cannot be downgraded.")

import os
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

import database
from models import Base


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def create_unversioned_legacy_schema(connection):
    config = Config()
    config.set_main_option("script_location", str(Path(database.__file__).parent / "migrations"))
    config.attributes["connection"] = connection
    command.upgrade(config, "0001_initial")
    connection.execute(text("DROP TABLE alembic_version"))


@unittest.skipUnless(TEST_DATABASE_URL, "Set TEST_DATABASE_URL to run PostgreSQL migration tests")
class DeliveryMigrationTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def isolated_schema(self):
        engine = create_async_engine(TEST_DATABASE_URL)
        schema = f"notifier_test_{uuid4().hex}"
        try:
            async with engine.connect() as conn:
                transaction = await conn.begin()
                try:
                    await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
                    await conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
                    yield conn
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    async def test_upgrade_from_legacy_schema_preserves_data_and_backfills_delivery(self):
        async with self.isolated_schema() as conn:
            await conn.run_sync(create_unversioned_legacy_schema)
            await conn.execute(text(
                "INSERT INTO users (telegram_id, timezone, created_at) VALUES (42, 'UTC', now())"
            ))
            await conn.execute(text(
                "INSERT INTO tasks (id, user_id, title, status, created_at) "
                "VALUES (7, 42, 'Read', 'OPEN', now())"
            ))
            await conn.execute(text("""
                INSERT INTO reminders (id, user_id, task_id, fire_at, is_active, created_at)
                VALUES (1, 42, 7, now() - interval '1 hour', true, now()),
                       (2, 42, 7, now() + interval '1 hour', true, now())
            """))
            await conn.execute(text("""
                INSERT INTO reminders (id, user_id, time_of_day, days_of_week, is_active, created_at)
                VALUES (3, 42, '00:00', '0,1,2,3,4,5,6', true, now()),
                       (4, 42, '00:00', '', true, now())
            """))

            await conn.run_sync(database._upgrade_schema)

            self.assertEqual(await conn.scalar(text("SELECT language FROM users")), "en")
            reminders = (await conn.execute(text(
                "SELECT id, is_active, delivered_at, fire_at, last_sent_on FROM reminders ORDER BY id"
            ))).all()
            self.assertFalse(reminders[0].is_active)
            self.assertEqual(reminders[0].delivered_at, reminders[0].fire_at)
            self.assertTrue(reminders[1].is_active)
            self.assertIsNone(reminders[1].delivered_at)
            self.assertEqual(reminders[2].last_sent_on, datetime.now(timezone.utc).date())
            self.assertIsNone(reminders[3].last_sent_on)

    async def test_adopting_current_schema_preserves_pending_reminders(self):
        async with self.isolated_schema() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(text(
                "INSERT INTO users (telegram_id, timezone, language, created_at) "
                "VALUES (42, 'UTC', 'fa', now())"
            ))
            await conn.execute(text(
                "INSERT INTO tasks (id, user_id, title, status, created_at) "
                "VALUES (7, 42, 'Read', 'OPEN', now())"
            ))
            await conn.execute(text(
                "INSERT INTO reminders (user_id, task_id, fire_at, is_active, created_at) "
                "VALUES (42, 7, now() - interval '1 hour', true, now())"
            ))

            await conn.run_sync(database._upgrade_schema)
            await conn.run_sync(database._upgrade_schema)

            self.assertEqual(await conn.scalar(text("SELECT language FROM users")), "fa")
            active, delivered = (await conn.execute(text(
                "SELECT is_active, delivered_at FROM reminders"
            ))).one()
            self.assertTrue(active)
            self.assertIsNone(delivered)

    async def test_fresh_schema_creates_all_tables_and_records_revision(self):
        async with self.isolated_schema() as conn:
            await conn.run_sync(database._upgrade_schema)
            tables = await conn.run_sync(lambda connection: inspect(connection).get_table_names(
                schema=connection.scalar(text("SELECT current_schema()"))
            ))
            self.assertEqual(set(tables), set(Base.metadata.tables) | {"alembic_version"})
            self.assertEqual(await conn.scalar(text("SELECT version_num FROM alembic_version")),
                             "0002_reminder_delivery")

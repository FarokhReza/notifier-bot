import unittest
from datetime import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import database


class DeliveryMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_database_marks_legacy_past_task_reminders(self):
        conn = AsyncMock()
        conn.scalar.side_effect = [False, False, False]
        result = MagicMock()
        result.all.return_value = []
        conn.execute.return_value = result
        engine = MagicMock()
        engine.begin.return_value.__aenter__ = AsyncMock(return_value=conn)
        engine.begin.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(database, 'engine', engine):
            await database.init_db()
        sql = [str(call.args[0]) for call in conn.execute.await_args_list]
        self.assertEqual(len(sql), 5)
        self.assertIn('ADD COLUMN language', sql[0])
        self.assertIn('ADD COLUMN delivered_at', sql[1])
        self.assertIn('UPDATE reminders SET delivered_at', sql[2])
        self.assertIn('task_id IS NOT NULL', sql[2])
        self.assertIn('ADD COLUMN last_sent_on', sql[3])
        self.assertIn('SELECT r.id', sql[4])

    async def test_migration_is_skipped_after_column_exists(self):
        conn = AsyncMock()
        conn.scalar.side_effect = [True, True, True]
        engine = MagicMock()
        engine.begin.return_value.__aenter__ = AsyncMock(return_value=conn)
        engine.begin.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(database, 'engine', engine):
            await database.init_db()
        conn.execute.assert_not_awaited()

    async def test_first_upgrade_marks_due_recurring_reminders_as_sent_today(self):
        conn = AsyncMock()
        conn.scalar.side_effect = [True, True, False]
        result = MagicMock()
        result.all.return_value = [SimpleNamespace(
            id=7, time_of_day=time(0), days_of_week='0,1,2,3,4,5,6',
            habit_id=None, timezone='UTC',
        )]
        conn.execute.return_value = result
        engine = MagicMock()
        engine.begin.return_value.__aenter__ = AsyncMock(return_value=conn)
        engine.begin.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(database, 'engine', engine):
            await database.init_db()
        sql = [str(call.args[0]) for call in conn.execute.await_args_list]
        self.assertIn('UPDATE reminders SET last_sent_on', sql[-1])
        self.assertEqual(conn.execute.await_args_list[-1].args[1][0]['id'], 7)

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.handlers import tasks
from models import Reminder, Task


class TaskSaveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        self.due = self.now + timedelta(hours=2)
        self.source = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
        self.state = AsyncMock()
        self.state.get_data.return_value = {"title": "Read"}
        self.db = MagicMock(commit=AsyncMock())
        self.session = MagicMock(
            __aenter__=AsyncMock(return_value=self.db),
            __aexit__=AsyncMock(return_value=False),
        )

    async def test_task_and_reminder_are_committed_together_before_scheduling(self):
        async def commit():
            task, reminder = [call.args[0] for call in self.db.add.call_args_list]
            self.assertIsInstance(task, Task)
            self.assertIsInstance(reminder, Reminder)
            self.assertIs(reminder.task, task)
            task.id, reminder.id = 7, 12
            schedule.assert_not_called()

        self.db.commit.side_effect = commit
        with patch.object(tasks, "AsyncSessionLocal", return_value=self.session), \
             patch.object(tasks, "utcnow", return_value=self.now), \
             patch.object(tasks, "get_user_tz", AsyncMock(return_value=timezone.utc)), \
             patch.object(tasks, "schedule_task_reminder", side_effect=RuntimeError("scheduler unavailable")) as schedule:
            with self.assertLogs(tasks.log, level="ERROR"):
                await tasks._save_task(self.source, self.state, self.due)

        self.db.commit.assert_awaited_once()
        schedule.assert_called_once_with(12, 42, 7, self.now + timedelta(hours=1))
        self.state.clear.assert_awaited_once()
        self.source.answer.assert_awaited_once()

    async def test_commit_failure_does_not_schedule_or_report_success(self):
        self.db.commit.side_effect = RuntimeError("insert failed")
        with patch.object(tasks, "AsyncSessionLocal", return_value=self.session), \
             patch.object(tasks, "utcnow", return_value=self.now), \
             patch.object(tasks, "schedule_task_reminder") as schedule:
            with self.assertRaisesRegex(RuntimeError, "insert failed"):
                await tasks._save_task(self.source, self.state, self.due)
        self.db.commit.assert_awaited_once()
        schedule.assert_not_called()
        self.state.clear.assert_not_awaited()
        self.source.answer.assert_not_awaited()

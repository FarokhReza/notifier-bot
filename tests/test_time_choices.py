import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from app.ui.time_choices import task_date_kb, task_day_kb
from app.handlers import tasks
from states import TaskCreateStates


class TaskCalendarTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 16, 12, tzinfo=ZoneInfo('Asia/Tehran'))

    def buttons(self, keyboard):
        return [button for row in keyboard.inline_keyboard for button in row]

    def test_month_grid_starts_with_current_year_and_can_navigate(self):
        buttons = self.buttons(task_date_kb('task_pick:add', self.now))
        self.assertEqual(len([b for b in buttons if ':month:' in b.callback_data]), 2)
        self.assertIn('task_pick:add:month:2026-11', [b.callback_data for b in buttons])
        self.assertIn('task_pick:add:year:2027', [b.callback_data for b in buttons])
        self.assertIn('task_pick:add:manual', [b.callback_data for b in buttons])
        next_year = self.buttons(task_date_kb('task_pick:add', self.now, year=2027))
        self.assertEqual(len([b for b in next_year if ':month:' in b.callback_data]), 12)
        self.assertIn('task_pick:add:year:2026', [b.callback_data for b in next_year])

    def test_day_grid_disables_past_days_and_has_weekday_columns(self):
        keyboard = task_day_kb('task_pick:due', self.now, 2026, 11)
        self.assertEqual([b.text for b in keyboard.inline_keyboard[1]],
                         ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'])
        buttons = self.buttons(keyboard)
        callbacks = [b.callback_data for b in buttons]
        self.assertNotIn('task_pick:due:date:2026-11-15', callbacks)
        self.assertIn('task_pick:due:date:2026-11-16', callbacks)
        self.assertIn('task_pick:due:month:2026-12', callbacks)
        self.assertIn('task_pick:due:year:2026', callbacks)
        self.assertTrue(all(len(callback) <= 64 for callback in callbacks))


class TaskCalendarFlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_month_then_day_opens_time_choices(self):
        state = AsyncMock()
        state.get_state.return_value = TaskCreateStates.due.state
        now = datetime(2026, 11, 16, 12, tzinfo=timezone.utc)
        for data, expected in (
            ('task_pick:due:month:2026-12', 'Choose a day'),
            ('task_pick:due:date:2026-12-01', 'choose a time'),
        ):
            cb = SimpleNamespace(
                data=data, from_user=SimpleNamespace(id=42),
                message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock(),
            )
            with patch.object(tasks, 'get_user_tz', AsyncMock(return_value=ZoneInfo('Asia/Tehran'))), \
                 patch.object(tasks, 'utcnow', return_value=now):
                await tasks.task_pick(cb, state)
            self.assertIn(expected, cb.message.edit_text.call_args.args[0])
        state.update_data.assert_awaited_with(picker_date='2026-12-01')

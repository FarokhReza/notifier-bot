import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from app import miniapp
from app.handlers import tasks
from app.handlers import miniapp_data
from app.ui import miniapp_keyboard
from states import TaskCreateStates, TaskReminderStates, ReminderStates


class MiniAppTests(unittest.IsolatedAsyncioTestCase):
    async def test_page_contains_native_picker_and_telegram_transport(self):
        response = await miniapp.page(None)
        self.assertEqual(response.status, 200)
        self.assertIn('type="datetime-local"', response.text)
        self.assertIn('tg.sendData(', response.text)
        self.assertIn('textContent = params.get', response.text)

    async def test_keyboard_uses_public_https_and_timezone(self):
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', 'https://example.com/miniapp'):
            keyboard = tasks.miniapp_kb('Asia/Tehran')
        button = keyboard.keyboard[0][0]
        self.assertEqual(button.web_app.url, 'https://example.com/miniapp?tz=Asia%2FTehran&mode=datetime')
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', 'https://example.com/miniapp'):
            time_keyboard = miniapp_keyboard.picker_keyboard('UTC', mode='time')
        self.assertIn('mode=time', time_keyboard.keyboard[0][0].web_app.url)
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', ''):
            self.assertIsNone(tasks.miniapp_kb('UTC'))

    async def test_task_deadline_result_waits_for_confirmation(self):
        state = AsyncMock()
        state.get_state.return_value = TaskCreateStates.due.state
        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
            web_app_data=SimpleNamespace(data=json.dumps({
                'type': 'task_datetime', 'value': '2030-01-01T09:30',
            })),
        )
        with patch.object(tasks, 'get_user_tz', AsyncMock(return_value=ZoneInfo('Asia/Tehran'))), \
             patch.object(tasks, 'utcnow', return_value=datetime(2026, 11, 16, tzinfo=timezone.utc)):
            await tasks.task_miniapp_result(msg, state)
        state.update_data.assert_awaited_once_with(picker_pending='2030-01-01 09:30')
        self.assertEqual(msg.answer.await_count, 2)
        markup = msg.answer.call_args.kwargs['reply_markup']
        self.assertEqual(markup.inline_keyboard[0][0].callback_data, 'task_pick:due:confirm')

    async def test_invalid_result_is_rejected(self):
        state = AsyncMock()
        state.get_state.return_value = TaskReminderStates.time.state
        msg = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock(),
                              web_app_data=SimpleNamespace(data='{"type":"task_datetime","value":"bad"}'))
        await tasks.task_miniapp_result(msg, state)
        state.update_data.assert_not_awaited()
        self.assertIn("couldn't read", msg.answer.call_args.args[0])

    async def test_recurring_time_result_waits_for_confirmation(self):
        state = AsyncMock()
        state.get_state.return_value = ReminderStates.time.state
        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
            web_app_data=SimpleNamespace(data=json.dumps({'type': 'local_time', 'value': '09:30'})),
        )
        with patch.object(miniapp_data, 'get_user_tz', AsyncMock(return_value=ZoneInfo('Asia/Tehran'))):
            await miniapp_data.receive_miniapp_data(msg, state)
        state.update_data.assert_awaited_once_with(selected_time='09:30')
        self.assertEqual(msg.answer.call_args.kwargs['reply_markup'].inline_keyboard[0][0].callback_data,
                         'reminder_time:confirm')

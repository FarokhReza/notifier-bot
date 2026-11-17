import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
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
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', 'https://botfeature.thez.qzz.io/miniapp/clock'):
            keyboard = tasks.miniapp_kb('Asia/Tehran')
        button = keyboard.keyboard[0][0]
        self.assertEqual(button.web_app.url, 'https://botfeature.thez.qzz.io/miniapp/clock?tz=Asia%2FTehran&mode=datetime')
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', 'https://botfeature.thez.qzz.io/miniapp/clock'):
            time_keyboard = miniapp_keyboard.picker_keyboard('UTC', mode='time')
        self.assertIn('mode=time', time_keyboard.keyboard[0][0].web_app.url)
        with patch.object(miniapp_keyboard, 'WEBAPP_URL', ''):
            self.assertIsNone(tasks.miniapp_kb('UTC'))

    async def test_timezone_page_and_route(self):
        response = await miniapp.timezone_page(None)
        self.assertEqual(response.status, 200)
        self.assertIn("type: 'timezone'", response.text)
        self.assertIn('Asia/Tehran', response.text)
        paths = {resource.canonical for resource in miniapp.make_webapp().router.resources()}
        self.assertIn('/miniapp/clock', paths)
        self.assertIn('/miniapp/choose-timezone', paths)

    async def test_timezone_keyboard_uses_new_host(self):
        with patch.object(miniapp_keyboard, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeature.thez.qzz.io/miniapp/choose-timezone'):
            keyboard = miniapp_keyboard.timezone_picker_keyboard('Asia/Tehran')
        self.assertEqual(
            keyboard.keyboard[0][0].web_app.url,
            'https://botfeature.thez.qzz.io/miniapp/choose-timezone?tz=Asia%2FTehran',
        )

    async def test_settings_opens_timezone_miniapp(self):
        cb = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(
                chat=SimpleNamespace(type='private'),
                edit_text=AsyncMock(), answer=AsyncMock(),
            ),
            answer=AsyncMock(),
        )
        with patch.object(miniapp_keyboard, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeature.thez.qzz.io/miniapp/choose-timezone'), \
             patch.object(miniapp_data.settings, '_get_user_timezone', AsyncMock(return_value='UTC')):
            await miniapp_data.settings.timezone_menu(cb, AsyncMock())
        button = cb.message.answer.call_args.kwargs['reply_markup'].keyboard[0][0]
        self.assertIn('/miniapp/choose-timezone', button.web_app.url)

    async def test_timezone_result_is_validated_and_saved(self):
        state = AsyncMock()
        msg = SimpleNamespace(
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
            web_app_data=SimpleNamespace(data=json.dumps({
                'type': 'timezone', 'value': 'Asia/Tehran',
            })),
        )
        with patch.object(miniapp_data.settings, 'save_timezone_from_miniapp', AsyncMock()) as save:
            await miniapp_data.receive_miniapp_data(msg, state)
        state.clear.assert_awaited_once()
        save.assert_awaited_once_with(msg, 'Asia/Tehran')

        msg.web_app_data.data = json.dumps({'type': 'timezone', 'value': '../bad'})
        state.reset_mock()
        with patch.object(miniapp_data.settings, 'save_timezone_from_miniapp', AsyncMock()) as save:
            await miniapp_data.receive_miniapp_data(msg, state)
        save.assert_not_awaited()
        state.clear.assert_not_awaited()

    async def test_timezone_save_rebuilds_reminder_schedules(self):
        user = SimpleNamespace(timezone='UTC')
        result = MagicMock()
        result.scalar_one_or_none.return_value = user
        db = AsyncMock()
        db.execute.return_value = result
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        msg = SimpleNamespace(from_user=SimpleNamespace(id=42), answer=AsyncMock())
        with patch.object(miniapp_data.settings, 'AsyncSessionLocal', factory), \
             patch.object(miniapp_data.settings, 'reschedule_user_reminders', AsyncMock()) as reschedule:
            await miniapp_data.settings.save_timezone_from_miniapp(msg, 'Asia/Tehran')
        self.assertEqual(user.timezone, 'Asia/Tehran')
        db.commit.assert_awaited_once()
        reschedule.assert_awaited_once_with(42)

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

import json
import hashlib
import hmac
import os
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlencode
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from app import miniapp
from app.handlers import tasks
from app.handlers import miniapp_data
from app.ui import keyboards, miniapp_keyboard, miniapp_urls
from states import TaskCreateStates, TaskReminderStates, ReminderStates


class MiniAppConfigurationTests(unittest.TestCase):
    def test_legacy_clock_url_also_opens_timezone_picker(self):
        environment = dict(os.environ)
        environment['WEBAPP_BASE_URL'] = ''
        environment['WEBAPP_URL'] = 'https://example.org/miniapp/clock'
        result = subprocess.run(
            [sys.executable, '-c', 'from app.config import TIMEZONE_WEBAPP_URL; print(TIMEZONE_WEBAPP_URL)'],
            env=environment, capture_output=True, text=True, check=True,
        )
        self.assertEqual(result.stdout.strip(), 'https://example.org/miniapp/choose-timezone')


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
        self.assertIn('Map: Natural Earth', response.text)
        self.assertIn('id="world"', response.text)
        self.assertNotIn('tile.openstreetmap.org', response.text)
        self.assertIn('id="zoom-in"', response.text)
        self.assertIn('id="zoom-out"', response.text)
        self.assertIn('Where are you?', response.text)
        self.assertIn('Selected time zone', response.text)
        self.assertIn("svg.addEventListener('pointermove'", response.text)
        self.assertIn('Use this timezone', response.text)
        paths = {resource.canonical for resource in miniapp.make_webapp().router.resources()}
        self.assertIn('/miniapp/clock', paths)
        self.assertIn('/miniapp/choose-timezone', paths)
        self.assertIn('/miniapp/timezone-at', paths)

    async def test_timezone_lookup_uses_actual_position(self):
        for lat, lon in [('35.7', '51.4'), ('29.6', '52.5'), ('31.3', '48.7')]:
            response = await miniapp.timezone_at(SimpleNamespace(query={'lat': lat, 'lon': lon}))
            self.assertEqual(json.loads(response.text), {'timezone': 'Asia/Tehran'})
        response = await miniapp.timezone_at(SimpleNamespace(query={'lat': '40.7', 'lon': '-74'}))
        self.assertEqual(json.loads(response.text), {'timezone': 'America/New_York'})

    async def test_timezone_lookup_rejects_invalid_coordinates(self):
        from aiohttp import web
        for query in ({'lat': 'nan', 'lon': '0'}, {'lat': '91', 'lon': '0'}, {'lat': '0'}):
            with self.assertRaises(web.HTTPBadRequest):
                await miniapp.timezone_at(SimpleNamespace(query=query))
        with self.assertRaises(web.HTTPNotFound):
            await miniapp.timezone_at(SimpleNamespace(query={'lat': '0', 'lon': '0'}))

    async def test_timezone_keyboard_uses_new_host(self):
        with patch.object(miniapp_urls, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeature.thez.qzz.io/miniapp/choose-timezone'):
            keyboard = miniapp_keyboard.timezone_picker_keyboard('Asia/Tehran')
        self.assertEqual(
            keyboard.keyboard[0][0].web_app.url,
            'https://botfeature.thez.qzz.io/miniapp/choose-timezone?tz=Asia%2FTehran',
        )

    async def test_settings_button_opens_map_directly(self):
        with patch.object(miniapp_urls, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeatures.thez.qzz.io/miniapp/choose-timezone'):
            button = keyboards.settings_reply_kb('en', 'Asia/Tehran').keyboard[0][0]
        self.assertEqual(button.web_app.url,
                         'https://botfeatures.thez.qzz.io/miniapp/choose-timezone?tz=Asia%2FTehran')

    async def test_inline_map_save_validates_telegram_and_reschedules(self):
        token = '123:TEST'
        fields = {'auth_date': str(int(datetime.now(timezone.utc).timestamp())),
                  'query_id': 'query-123',
                  'user': json.dumps({'id': 42, 'first_name': 'Test'}, separators=(',', ':'))}
        check = '\n'.join(f'{key}={value}' for key, value in sorted(fields.items()))
        secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
        fields['hash'] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        request = SimpleNamespace(json=AsyncMock(return_value={
            'init_data': urlencode(fields), 'timezone': 'Asia/Tehran',
        }))
        user = SimpleNamespace(timezone='UTC')
        result = MagicMock()
        result.scalar_one_or_none.return_value = user
        db = AsyncMock()
        db.execute.return_value = result
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(miniapp, 'BOT_TOKEN', token), \
             patch.object(miniapp, 'AsyncSessionLocal', factory), \
             patch.object(miniapp, 'reschedule_user_reminders', AsyncMock()) as reschedule:
            response = await miniapp.save_timezone(request)
        self.assertEqual(json.loads(response.text), {'timezone': 'Asia/Tehran'})
        self.assertEqual(user.timezone, 'Asia/Tehran')
        reschedule.assert_awaited_once_with(42)

    async def test_inline_map_rejects_unsigned_save(self):
        from aiohttp import web
        request = SimpleNamespace(json=AsyncMock(return_value={
            'init_data': 'user=%7B%22id%22%3A42%7D&hash=bad', 'timezone': 'Asia/Tehran',
        }))
        with self.assertRaises(web.HTTPUnauthorized):
            await miniapp.save_timezone(request)

    async def test_settings_opens_timezone_miniapp(self):
        cb = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(
                chat=SimpleNamespace(type='private'),
                edit_text=AsyncMock(), answer=AsyncMock(),
            ),
            answer=AsyncMock(),
        )
        with patch.object(miniapp_urls, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeature.thez.qzz.io/miniapp/choose-timezone'), \
             patch.object(miniapp_data.settings, '_get_user_timezone', AsyncMock(return_value='UTC')):
            await miniapp_data.settings.timezone_menu(cb, AsyncMock())
        self.assertIsNone(cb.message.edit_text.call_args.kwargs['reply_markup'])
        button = cb.message.answer.call_args.kwargs['reply_markup'].keyboard[0][0]
        self.assertIn('/miniapp/choose-timezone', button.web_app.url)

    async def test_old_timezone_buttons_redirect_to_miniapp(self):
        cb = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(chat=SimpleNamespace(type='private'),
                                    edit_text=AsyncMock(), answer=AsyncMock()),
            answer=AsyncMock(),
        )
        with patch.object(miniapp_urls, 'TIMEZONE_WEBAPP_URL',
                          'https://botfeatures.thez.qzz.io/miniapp/choose-timezone'), \
             patch.object(miniapp_data.settings, '_get_user_timezone', AsyncMock(return_value='UTC')):
            await miniapp_data.settings.old_timezone_button(cb, AsyncMock())
        self.assertIsNone(cb.message.edit_text.call_args.kwargs['reply_markup'])
        self.assertIn('/miniapp/choose-timezone',
                      cb.message.answer.call_args.kwargs['reply_markup'].keyboard[0][0].web_app.url)

    async def test_timezone_menu_requires_miniapp_url(self):
        cb = SimpleNamespace(
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(chat=SimpleNamespace(type='private'),
                                    edit_text=AsyncMock(), answer=AsyncMock()),
            answer=AsyncMock(),
        )
        with patch.object(miniapp_urls, 'TIMEZONE_WEBAPP_URL', ''), \
             patch.object(miniapp_data.settings, '_get_user_timezone', AsyncMock(return_value='UTC')):
            await miniapp_data.settings.timezone_menu(cb, AsyncMock())
        cb.message.edit_text.assert_not_awaited()
        cb.message.answer.assert_not_awaited()
        self.assertTrue(cb.answer.call_args.kwargs['show_alert'])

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
        state.set_state.assert_awaited_once()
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

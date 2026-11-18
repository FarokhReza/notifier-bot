import unittest
from datetime import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup

from app.handlers import reply_navigation, reminders
from states import BrowseStates


class ReplyNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_reminder_list_text_contains_items(self):
        reminder = SimpleNamespace(id=17, is_active=True, time_of_day=time(9, 30),
                                   message='Read this quote')
        result = MagicMock()
        result.scalars.return_value.all.return_value = [reminder]
        db = AsyncMock()
        db.execute.return_value = result
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        with patch.object(reminders, 'AsyncSessionLocal', factory), \
             patch.object(reminders, 'get_user_tz', AsyncMock(return_value=ZoneInfo('UTC'))):
            text, markup = await reminders.build_reminders_view(42)
        self.assertIn('1. 🔔 09:30 · Read this quote', text)
        self.assertEqual(markup.inline_keyboard[1][0].callback_data, 'reminder:open:17')

    async def test_list_actions_move_to_keyboard_and_keep_ids(self):
        message = SimpleNamespace(answer=AsyncMock())
        state = AsyncMock()
        markup = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text='➕ New', callback_data='reminder:new')],
            [InlineKeyboardButton(text='1. Read', callback_data='reminder:open:17')],
            [InlineKeyboardButton(text='2. Read', callback_data='reminder:open:29')],
        ])
        await reply_navigation.show_actions(message, state, 'Reminders', markup)
        keyboard = message.answer.call_args.kwargs['reply_markup']
        self.assertIsInstance(keyboard, ReplyKeyboardMarkup)
        self.assertEqual([row[0].text for row in keyboard.keyboard],
                         ['➕ New', '1. Read', '2. Read'])
        state.set_state.assert_awaited_once_with(BrowseStates.actions)
        self.assertEqual(state.update_data.call_args.kwargs['reply_actions']['2. Read'],
                         'reminder:open:29')

    async def test_selecting_item_updates_keyboard_actions(self):
        source = SimpleNamespace(
            text='1. Read', chat=SimpleNamespace(type='private'),
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
        )
        state = AsyncMock()
        state.get_data.return_value = {'reply_actions': {'1. Read': 'reminder:open:17'}}

        async def show_item(cb):
            self.assertEqual(cb.data, 'reminder:open:17')
            await cb.message.edit_text('Read every day', reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text='Pause', callback_data='reminder:toggle:17')],
                [InlineKeyboardButton(text='Back', callback_data='menu:reminders')],
            ]))

        with patch.object(reminders, 'reminder_open', side_effect=show_item):
            await reply_navigation.choose_action(source, state)
        keyboard = source.answer.call_args.kwargs['reply_markup']
        self.assertIsInstance(keyboard, ReplyKeyboardMarkup)
        self.assertEqual(keyboard.keyboard[0][0].text, 'Pause')
        self.assertEqual(state.update_data.call_args.kwargs['reply_actions']['Pause'],
                         'reminder:toggle:17')

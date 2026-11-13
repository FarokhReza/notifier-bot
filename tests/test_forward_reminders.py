import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from aiogram import Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import Message, Update

from app.bot import bot
from app.handlers import register_all_routers, reminders
from states import ReminderStates, TaskCreateStates


class ForwardReminderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.storage = MemoryStorage()
        self.state = FSMContext(self.storage, StorageKey(bot_id=bot.id, chat_id=42, user_id=42))

    def message(self, **fields):
        return Message.model_validate({
            'message_id': 1, 'date': datetime.now(timezone.utc),
            'chat': {'id': 42, 'type': 'private'},
            'from': {'id': 42, 'is_bot': False, 'first_name': 'Test'},
            'forward_origin': {'type': 'hidden_user', 'sender_user_name': 'Private sender',
                               'date': datetime.now(timezone.utc)},
            **fields,
        })

    async def test_text_forward_preserves_content_and_requests_schedule(self):
        with patch.object(reminders, 'get_or_create_user', AsyncMock()), patch.object(Message, 'answer', AsyncMock()) as answer:
            await reminders.forward_to_reminder(self.message(text='Remember <this> & that'), self.state)
        self.assertEqual(await self.state.get_state(), ReminderStates.frequency.state)
        self.assertEqual(await self.state.get_data(), {'message': 'Remember <this> & that'})
        self.assertEqual(answer.call_args.args[0], 'How often?')

    async def test_caption_forward_explains_media_limit(self):
        with patch.object(reminders, 'get_or_create_user', AsyncMock()), patch.object(Message, 'answer', AsyncMock()) as answer:
            await reminders.forward_to_reminder(self.message(caption='A useful caption'), self.state)
        self.assertEqual((await self.state.get_data())['message'], 'A useful caption')
        self.assertIn("media won't be included", answer.call_args_list[0].args[0])

    async def test_invalid_forwards_do_not_start_flow(self):
        for fields in ({}, {'text': ' '}, {'text': 'x' * 3001}):
            with patch.object(reminders, 'get_or_create_user', AsyncMock()) as user, patch.object(Message, 'answer', AsyncMock()):
                await reminders.forward_to_reminder(self.message(**fields), self.state)
            self.assertIsNone(await self.state.get_state())
            user.assert_not_awaited()

    async def test_forward_does_not_overwrite_in_progress_flow(self):
        await self.state.set_state(TaskCreateStates.title)
        await self.state.update_data(title='Existing draft')
        with patch.object(Message, 'answer', AsyncMock()):
            await reminders.forward_to_reminder(self.message(text='New quote'), self.state)
        self.assertEqual(await self.state.get_state(), TaskCreateStates.title.state)
        self.assertEqual(await self.state.get_data(), {'title': 'Existing draft'})

    async def test_forward_can_supply_text_when_editing_reminder(self):
        await self.state.set_state(ReminderStates.text)
        await self.state.update_data(reminder_id=7)
        with patch.object(reminders, 'get_or_create_user', AsyncMock()), patch.object(Message, 'answer', AsyncMock()):
            await reminders.forward_to_reminder(self.message(text='Replacement quote'), self.state)
        self.assertEqual(await self.state.get_data(), {'reminder_id': 7, 'message': 'Replacement quote'})

    async def test_dispatch_treats_forwarded_command_as_content(self):
        dp = Dispatcher(storage=self.storage)
        register_all_routers(dp)
        msg = self.message(text='/start', entities=[{'type': 'bot_command', 'offset': 0, 'length': 6}])
        with patch.object(reminders, 'get_or_create_user', AsyncMock()), patch.object(Message, 'answer', AsyncMock()) as answer:
            await dp.feed_update(bot, Update(update_id=1, message=msg))
        self.assertEqual((await self.state.get_data())['message'], '/start')
        self.assertEqual(answer.call_args.args[0], 'How often?')

        # Saved Messages/copies may have no forward_origin at all.
        for fields, expected in (
            ({'text': 'My saved quote'}, 'My saved quote'),
            ({'caption': 'My saved caption'}, 'My saved caption'),
        ):
            await self.state.clear()
            with patch.object(reminders, 'get_or_create_user', AsyncMock()), patch.object(Message, 'answer', AsyncMock()) as answer:
                await dp.feed_update(bot, Update(update_id=2, message=self.message(forward_origin=None, **fields)))
            self.assertEqual((await self.state.get_data())['message'], expected)
            self.assertEqual(await self.state.get_state(), ReminderStates.frequency.state)
            self.assertEqual(answer.call_args.args[0], 'How often?')

        # Navigation remains navigation, even with a pending reminder.
        with patch.object(Message, 'answer', AsyncMock()) as answer:
            await dp.feed_update(bot, Update(update_id=3, message=self.message(forward_origin=None, text='🏠 Home')))
        self.assertIsNone(await self.state.get_state())
        self.assertEqual(answer.call_args.args[0], 'Main menu:')

        # Unknown commands must not accidentally create reminders.
        with patch.object(Message, 'answer', AsyncMock()) as answer:
            await dp.feed_update(bot, Update(update_id=4, message=self.message(forward_origin=None, text='/unknown')))
        self.assertIsNone(await self.state.get_state())
        answer.assert_not_awaited()

        # Unmarked content must not replace a pending schedule.
        await self.state.set_state(ReminderStates.frequency)
        await self.state.update_data(message='Existing quote')
        with patch.object(Message, 'answer', AsyncMock()):
            await dp.feed_update(bot, Update(update_id=5, message=self.message(forward_origin=None, text='Another quote')))
        self.assertEqual(await self.state.get_data(), {'message': 'Existing quote'})

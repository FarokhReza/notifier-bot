import asyncio
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram import Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import Message, Update

from app.bot import bot
from app.handlers import register_all_routers, reminders
from app.i18n import set_language
from states import ForwardCaptureStates, HabitCreateStates, ReminderStates, TaskCreateStates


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

    async def test_text_forward_preserves_content_and_asks_type(self):
        with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()) as answer:
            await reminders.forward_to_reminder(self.message(text='Remember <this> & that'), self.state)
        self.assertEqual(await self.state.get_state(), ForwardCaptureStates.choice.state)
        self.assertEqual(await self.state.get_data(), {'captured_text': 'Remember <this> & that'})
        self.assertIn('How should I save this?', answer.call_args.args[0])
        labels = [row[0].text for row in answer.call_args.kwargs['reply_markup'].inline_keyboard]
        self.assertIn('🗂 Task', labels)
        self.assertIn('📋 Habit', labels)
        self.assertIn('🔔 Just a reminder', labels)

    async def test_caption_forward_explains_media_limit(self):
        with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()) as answer:
            await reminders.forward_to_reminder(self.message(caption='A useful caption'), self.state)
        self.assertEqual((await self.state.get_data())['captured_text'], 'A useful caption')
        self.assertIn("media won't be included", answer.call_args_list[0].args[0])

    async def test_new_persian_user_sees_persian_forward_choice(self):
        try:
            with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='fa'), True))), \
                 patch.object(Message, 'answer', AsyncMock()) as answer:
                await reminders.forward_to_reminder(self.message(text='Quote'), self.state)
            self.assertIn('این پیام را چطور ذخیره کنم؟', answer.call_args.args[0])
        finally:
            set_language('en')

    async def test_invalid_forwards_do_not_start_flow(self):
        for fields in ({}, {'text': ' '}, {'text': 'x' * 3001}):
            with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))) as user, patch.object(Message, 'answer', AsyncMock()):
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
        with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()):
            await reminders.forward_to_reminder(self.message(text='Replacement quote'), self.state)
        self.assertEqual(await self.state.get_data(), {'reminder_id': 7, 'message': 'Replacement quote'})

    async def test_forward_during_new_reminder_setup_still_asks_type(self):
        await self.state.set_state(ReminderStates.text)
        with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()):
            await reminders.forward_to_reminder(self.message(text='Saved quote'), self.state)
        self.assertEqual(await self.state.get_state(), ForwardCaptureStates.choice.state)
        self.assertEqual(await self.state.get_data(), {'captured_text': 'Saved quote'})

    async def test_dispatch_treats_forwarded_command_as_content(self):
        dp = Dispatcher(storage=self.storage)
        register_all_routers(dp)

        async def dispatch(update_id, message):
            async with asyncio.timeout(5):
                await dp.feed_update(bot, Update(update_id=update_id, message=message))

        msg = self.message(text='/start', entities=[{'type': 'bot_command', 'offset': 0, 'length': 6}])
        with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()) as answer:
            await dispatch(1, msg)
        self.assertEqual((await self.state.get_data())['captured_text'], '/start')
        self.assertIn('How should I save this?', answer.call_args.args[0])

        # Saved Messages/copies may have no forward_origin at all.
        for fields, expected in (
            ({'text': 'My saved quote'}, 'My saved quote'),
            ({'caption': 'My saved caption'}, 'My saved caption'),
        ):
            await self.state.clear()
            with patch.object(reminders, 'get_or_create_user', AsyncMock(return_value=(SimpleNamespace(language='en'), False))), patch.object(Message, 'answer', AsyncMock()) as answer:
                await dispatch(2, self.message(forward_origin=None, **fields))
            self.assertEqual((await self.state.get_data())['captured_text'], expected)
            self.assertEqual(await self.state.get_state(), ForwardCaptureStates.choice.state)
            self.assertIn('How should I save this?', answer.call_args.args[0])

        # Navigation remains navigation, even with a pending reminder.
        with patch.object(Message, 'answer', AsyncMock()) as answer:
            await dispatch(3, self.message(forward_origin=None, text='🏠 Home'))
        self.assertIsNone(await self.state.get_state())
        self.assertEqual(answer.call_args.args[0], 'Choose a section below.')

        # Unknown commands must not accidentally create reminders.
        with patch.object(Message, 'answer', AsyncMock()) as answer:
            await dispatch(4, self.message(forward_origin=None, text='/unknown'))
        self.assertIsNone(await self.state.get_state())
        answer.assert_not_awaited()

        # Unmarked content must not replace a pending schedule.
        await self.state.set_state(ReminderStates.frequency)
        await self.state.update_data(message='Existing quote')
        with patch.object(Message, 'answer', AsyncMock()):
            await dispatch(5, self.message(forward_origin=None, text='Another quote'))
        self.assertEqual(await self.state.get_data(), {'message': 'Existing quote'})

    async def test_each_choice_continues_with_prefilled_text(self):
        full = 'First line <&>\n' + 'a' * 250
        for choice, next_state, field in (
            ('task', TaskCreateStates.category, 'title'),
            ('habit', HabitCreateStates.kind, 'name'),
            ('reminder', ReminderStates.frequency, 'message'),
        ):
            await self.state.clear()
            await self.state.update_data(captured_text=full)
            await self.state.set_state(ForwardCaptureStates.choice)
            cb = SimpleNamespace(
                data=f'capture:{choice}', from_user=SimpleNamespace(id=42),
                message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock(),
            )
            with patch.object(reminders, 'category_picker_kb', AsyncMock()):
                await reminders.choose_captured_type(cb, self.state)
            data = await self.state.get_data()
            self.assertEqual(await self.state.get_state(), next_state.state)
            if choice == 'reminder':
                self.assertEqual(data[field], full)
            else:
                self.assertEqual(data[field], 'First line <&>')
                self.assertEqual(data['forwarded_text'], full)
            cb.message.edit_text.assert_awaited_once()
            cb.answer.assert_awaited_once()

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.handlers import habits, tasks


class RenameTests(unittest.IsolatedAsyncioTestCase):
    def database(self, item):
        db = AsyncMock()
        result = MagicMock()
        result.scalar_one_or_none.return_value = item
        db.execute.return_value = result
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        return factory, db

    def message(self, title):
        return SimpleNamespace(text=title, from_user=SimpleNamespace(id=42), answer=AsyncMock())

    async def test_prompt_shows_and_copies_existing_title(self):
        for module, handler, callback, item in (
            (habits, habits.habit_rename_start, 'habit:rename:9', SimpleNamespace(name='Read 10 <pages>')),
            (tasks, tasks.task_rename_start, 'task:rename:9', SimpleNamespace(title='Read 10 <pages>')),
        ):
            factory, _ = self.database(item)
            state = AsyncMock()
            cb = SimpleNamespace(
                data=callback, from_user=SimpleNamespace(id=42),
                message=SimpleNamespace(edit_text=AsyncMock()), answer=AsyncMock(),
            )
            with patch.object(module, 'AsyncSessionLocal', factory):
                await handler(cb, state)
            kwargs = cb.message.edit_text.call_args.kwargs
            self.assertIn('Read 10 &lt;pages&gt;', cb.message.edit_text.call_args.args[0])
            self.assertEqual(
                kwargs['reply_markup'].inline_keyboard[0][0].copy_text.text,
                'Read 10 <pages>',
            )

    async def test_save_habit_title(self):
        item = SimpleNamespace(name='Old')
        factory, db = self.database(item)
        state = AsyncMock()
        state.get_data.return_value = {'habit_id': 9}
        msg = self.message('New <habit>')
        with patch.object(habits, 'AsyncSessionLocal', factory):
            await habits.habit_rename_save(msg, state)
        self.assertEqual(item.name, 'New <habit>')
        db.commit.assert_awaited_once()
        state.clear.assert_awaited_once()
        self.assertIn('New &lt;habit&gt;', msg.answer.call_args.args[0])

    async def test_save_task_title(self):
        item = SimpleNamespace(title='Old')
        factory, db = self.database(item)
        state = AsyncMock()
        state.get_data.return_value = {'task_id': 10}
        msg = self.message('New & task')
        with patch.object(tasks, 'AsyncSessionLocal', factory):
            await tasks.task_rename_save(msg, state)
        self.assertEqual(item.title, 'New & task')
        db.commit.assert_awaited_once()
        self.assertIn('New &amp; task', msg.answer.call_args.args[0])

    async def test_missing_items_do_not_commit(self):
        for module, handler, key in (
            (habits, habits.habit_rename_save, 'habit_id'),
            (tasks, tasks.task_rename_save, 'task_id'),
        ):
            factory, db = self.database(None)
            state = AsyncMock()
            state.get_data.return_value = {key: 9}
            msg = self.message('New title')
            with patch.object(module, 'AsyncSessionLocal', factory):
                await handler(msg, state)
            db.commit.assert_not_awaited()
            self.assertIn('not found', msg.answer.call_args.args[0])

    async def test_empty_titles_are_rejected(self):
        for handler in (habits.habit_rename_save, tasks.task_rename_save):
            state = AsyncMock()
            msg = self.message('  ')
            await handler(msg, state)
            state.get_data.assert_not_awaited()
            self.assertIn('between 1 and', msg.answer.call_args.args[0])

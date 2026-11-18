import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app import i18n
from app.handlers import settings
from app.ui.keyboards import language_reply_kb


class LanguageTests(unittest.IsolatedAsyncioTestCase):
    async def test_language_choices_open_on_reply_keyboard(self):
        msg = SimpleNamespace(answer=AsyncMock())
        state = AsyncMock()
        await settings.language_menu_reply(msg, state)
        keyboard = msg.answer.call_args.kwargs['reply_markup']
        self.assertIn('فارسی', {button.text for row in keyboard.keyboard for button in row})
        self.assertTrue(keyboard.is_persistent)

    async def test_telegram_language_is_normalized(self):
        self.assertEqual(i18n.normalize_language('fa-IR'), 'fa')
        self.assertEqual(i18n.normalize_language('de'), 'de')
        self.assertEqual(i18n.normalize_language('xx'), 'en')
        self.assertEqual(i18n.tr('menu.ready', lang='fa'), 'از پایین یک بخش را انتخاب کن.')
        self.assertTrue({'en', 'fa', 'ar', 'es', 'fr', 'de', 'tr', 'ru', 'pt'} <= set(i18n.SUPPORTED_LANGUAGES))
        self.assertEqual(i18n.tr('nav.tasks', lang='es'), '🗂 Tareas')
        self.assertEqual(i18n.tr('habit.ask_kind', lang='es'), i18n.tr('habit.ask_kind', lang='en'))
        options = {button.text for row in language_reply_kb().keyboard for button in row}
        self.assertIn('Русский', options)
        self.assertIn('Português', options)

    async def test_middleware_sets_and_restores_language(self):
        middleware = i18n.UserLanguageMiddleware()
        event = SimpleNamespace(event=SimpleNamespace(from_user=SimpleNamespace(id=42)))
        async def handler(_, __):
            return i18n.current_language()
        with patch.object(i18n, 'language_for_user', AsyncMock(return_value='fa')):
            result = await middleware(handler, event, {})
        self.assertEqual(result, 'fa')
        self.assertEqual(i18n.current_language(), 'en')

    async def test_language_choice_is_saved_and_replaces_keyboard(self):
        user = SimpleNamespace(language='en', timezone='UTC')
        result = MagicMock()
        result.scalar_one_or_none.return_value = user
        db = AsyncMock()
        db.execute.return_value = result
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        cb = SimpleNamespace(
            data='lang_pick:fa', from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
            answer=AsyncMock(),
        )
        try:
            with patch.object(settings, 'AsyncSessionLocal', factory):
                await settings.language_pick(cb)
            self.assertEqual(user.language, 'fa')
            db.commit.assert_awaited_once()
            keyboard = cb.message.answer.call_args.kwargs['reply_markup']
            labels = {button.text for row in keyboard.keyboard for button in row}
            self.assertIn('🏠 خانه', labels)
        finally:
            i18n.set_language('en')

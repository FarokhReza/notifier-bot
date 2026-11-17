import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.handlers import menu
from app.ui.keyboards import home_nav_kb
from app.i18n import tr


class MenuKeyboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_sections_are_on_persistent_keyboard(self):
        keyboard = home_nav_kb()
        labels = {button.text for row in keyboard.keyboard for button in row}
        self.assertEqual(labels, {tr(f'nav.{section}', lang='en') for section in menu.SECTIONS} | {'🏠 Home'})
        self.assertTrue(keyboard.is_persistent)
        persian = home_nav_kb('fa')
        persian_labels = {button.text for row in persian.keyboard for button in row}
        self.assertIn('🔔 یادآورها', persian_labels)
        self.assertIn('🏠 خانه', persian_labels)

    async def test_keyboard_buttons_open_their_sections(self):
        targets = {
            '🔔 Reminders': 'build_reminders_view',
            '✅ Today': 'build_today_view',
            '📋 Habits': 'build_habits_view',
            '🗂 Tasks': 'build_tasks_view',
            '📁 Categories': 'build_categories_view',
            '⚙️ Settings': 'build_settings_view',
        }
        for label, target in targets.items():
            with self.subTest(label=label):
                message = SimpleNamespace(
                    text=label, from_user=SimpleNamespace(id=42), answer=AsyncMock(),
                )
                state = AsyncMock()
                keyboard = object()
                with patch.object(menu, target, AsyncMock(return_value=('Screen', keyboard))) as build:
                    await menu.open_section(message, state)
                state.clear.assert_awaited_once()
                build.assert_awaited_once_with(42)
                message.answer.assert_awaited_once_with(
                    'Screen', parse_mode='HTML', reply_markup=keyboard,
                )

    async def test_persian_button_opens_same_section(self):
        message = SimpleNamespace(
            text=tr('nav.habits', lang='fa'),
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
        )
        state = AsyncMock()
        with patch.object(menu, 'build_habits_view', AsyncMock(return_value=('عادت‌ها', object()))) as build:
            await menu.open_section(message, state)
        build.assert_awaited_once_with(42)

    async def test_other_language_button_opens_same_section(self):
        message = SimpleNamespace(
            text=tr('nav.tasks', lang='de'),
            from_user=SimpleNamespace(id=42), answer=AsyncMock(),
        )
        with patch.object(menu, 'build_tasks_view', AsyncMock(return_value=('Aufgaben', object()))) as build:
            await menu.open_section(message, AsyncMock())
        build.assert_awaited_once_with(42)

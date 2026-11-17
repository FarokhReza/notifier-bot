import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.handlers import menu
from app.ui.keyboards import home_nav_kb


class MenuKeyboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_main_sections_are_on_persistent_keyboard(self):
        keyboard = home_nav_kb()
        labels = {button.text for row in keyboard.keyboard for button in row}
        self.assertEqual(labels, menu.SECTION_LABELS | {'🏠 Home'})
        self.assertTrue(keyboard.is_persistent)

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

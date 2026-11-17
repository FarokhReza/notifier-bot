from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from app.ui.keyboards import home_nav_kb
from app.handlers._views import build_today_view, build_habits_view, build_tasks_view
from app.handlers.reminders import build_reminders_view
from app.handlers.categories import build_categories_view
from app.handlers.settings import build_settings_view

router = Router(name="menu")
SECTION_LABELS = {
    "🔔 Reminders", "✅ Today", "📋 Habits", "🗂 Tasks",
    "📁 Categories", "⚙️ Settings",
}


@router.callback_query(F.data == "menu:root")
async def menu_root(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Main menu opened.")
    await cb.message.answer("Main menu:", reply_markup=home_nav_kb())
    await cb.answer()


@router.message(Command("menu"))
@router.message(F.text == "🏠 Home")
async def open_menu(message: Message, state: FSMContext):
    """Show the persistent main navigation."""
    await state.clear()  # Stop any unfinished habit/task/category flow.
    await message.answer("Main menu:", reply_markup=home_nav_kb())


@router.message(F.text.in_(SECTION_LABELS))
async def open_section(message: Message, state: FSMContext):
    await state.clear()
    label = message.text
    if label == "🔔 Reminders":
        text, kb = await build_reminders_view(message.from_user.id)
    elif label == "✅ Today":
        text, kb = await build_today_view(message.from_user.id)
    elif label == "📋 Habits":
        text, kb = await build_habits_view(message.from_user.id)
    elif label == "🗂 Tasks":
        text, kb = await build_tasks_view(message.from_user.id)
    elif label == "📁 Categories":
        text, kb = await build_categories_view(message.from_user.id)
    else:
        text, kb = await build_settings_view(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "flow:cancel")
async def cancel_flow(cb: CallbackQuery, state: FSMContext):
    """Make Cancel return to the persistent navigation."""
    await state.clear()
    await cb.message.edit_text("Cancelled.")
    await cb.message.answer("Main menu:", reply_markup=home_nav_kb())
    await cb.answer()

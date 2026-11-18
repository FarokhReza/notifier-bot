from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from app.ui.keyboards import home_nav_kb
from app.handlers._views import build_today_view, build_habits_view, build_tasks_view
from app.handlers.reminders import build_reminders_view
from app.handlers.categories import build_categories_view
from app.handlers.settings import build_settings_view
from app.handlers.reply_navigation import show_actions
from app.i18n import SUPPORTED_LANGUAGES, tr
from states import SettingsStates

router = Router(name="menu")
SECTIONS = ("reminders", "today", "habits", "tasks", "categories", "settings")
SECTION_BY_LABEL = {
    tr(f"nav.{section}", lang=lang): section
    for lang in SUPPORTED_LANGUAGES for section in SECTIONS
}
SECTION_LABELS = set(SECTION_BY_LABEL)
HOME_LABELS = {tr("nav.home", lang=lang) for lang in SUPPORTED_LANGUAGES}


@router.callback_query(F.data == "menu:root")
async def menu_root(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text(tr("nav.home"))
    await cb.message.answer(tr("menu.ready"), reply_markup=home_nav_kb())
    await cb.answer()


@router.message(Command("menu"))
@router.message(F.text.in_(HOME_LABELS))
async def open_menu(message: Message, state: FSMContext):
    """Show the persistent main navigation."""
    await state.clear()  # Stop any unfinished habit/task/category flow.
    await message.answer(tr("menu.ready"), reply_markup=home_nav_kb())


@router.message(F.text.in_(SECTION_LABELS))
async def open_section(message: Message, state: FSMContext):
    await state.clear()
    section = SECTION_BY_LABEL[message.text]
    if section == "reminders":
        text, kb = await build_reminders_view(message.from_user.id)
    elif section == "today":
        text, kb = await build_today_view(message.from_user.id)
    elif section == "habits":
        text, kb = await build_habits_view(message.from_user.id)
    elif section == "tasks":
        text, kb = await build_tasks_view(message.from_user.id)
    elif section == "categories":
        text, kb = await build_categories_view(message.from_user.id)
    else:
        text, kb = await build_settings_view(message.from_user.id)
        await state.set_state(SettingsStates.menu)
    if section == "settings":
        await message.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        await show_actions(message, state, text, kb, parse_mode="HTML")


@router.callback_query(F.data == "flow:cancel")
async def cancel_flow(cb: CallbackQuery, state: FSMContext):
    """Make Cancel return to the persistent navigation."""
    await state.clear()
    await cb.message.edit_text(tr("menu.cancelled"))
    await cb.message.answer(tr("menu.ready"), reply_markup=home_nav_kb())
    await cb.answer()

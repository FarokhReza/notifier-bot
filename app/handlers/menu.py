from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext

from app.ui.keyboards import main_menu_kb

router = Router(name="menu")


@router.callback_query(F.data == "menu:root")
async def menu_root(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Main menu:", reply_markup=main_menu_kb())
    await cb.answer()


@router.message(Command("menu"))
@router.message(F.text == "🏠 Home")
async def open_menu(message: Message, state: FSMContext):
    """Open a fresh inline menu from the persistent keyboard or /menu."""
    await state.clear()  # Stop any unfinished habit/task/category flow.
    await message.answer("Main menu:", reply_markup=main_menu_kb())


@router.callback_query(F.data == "flow:cancel")
async def cancel_flow(cb: CallbackQuery, state: FSMContext):
    """Make the existing Cancel buttons return to the main menu."""
    await state.clear()
    await cb.message.edit_text("Main menu:", reply_markup=main_menu_kb())
    await cb.answer()

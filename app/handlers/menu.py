from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.fsm.context import FSMContext

from app.ui.keyboards import main_menu_kb

router = Router(name="menu")


@router.callback_query(F.data == "menu:root")
async def menu_root(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("Main menu:", reply_markup=main_menu_kb())
    await cb.answer()

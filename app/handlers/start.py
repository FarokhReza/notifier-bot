from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from app.core.users import get_or_create_user
from app.ui.keyboards import welcome_kb, home_nav_kb
from app.i18n import set_language, tr

router = Router(name="start")


@router.message(Command("start"))
async def cmd_start(message: Message):
    user, created = await get_or_create_user(message.from_user)
    set_language(user.language)

    if created:
        await message.answer(
            tr("start.new"),
            reply_markup=home_nav_kb(),
        )
        await message.answer(
            tr("start.welcome"),
            parse_mode="HTML",
            reply_markup=welcome_kb(),
        )
        return

    await message.answer(
        tr("start.returning", name=message.from_user.first_name),
        reply_markup=home_nav_kb(),
    )


@router.callback_query(F.data == "welcome:continue")
async def welcome_continue(cb: CallbackQuery):
    await cb.message.edit_text(
        tr("start.continue"),
        parse_mode="HTML",
    )
    await cb.answer()

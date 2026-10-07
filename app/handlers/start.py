from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from app.core.users import get_or_create_user
from app.ui.keyboards import main_menu_kb
from app.handlers._views import build_today_view, build_habits_view, build_tasks_view

router = Router(name="start")


@router.message(Command("start"))
async def cmd_start(message: Message):
    await get_or_create_user(message.from_user)
    await message.answer(
        f"Hi {message.from_user.first_name} 👋\n\n"
        "I track your <b>habits</b> (do / don't) and one-off <b>tasks</b> with deadlines.",
        parse_mode="HTML",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("menu"))
async def cmd_menu(message: Message):
    await message.answer("Main menu:", reply_markup=main_menu_kb())


@router.message(Command("today"))
async def cmd_today(message: Message):
    text, kb = await build_today_view(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Command("habits"))
async def cmd_habits(message: Message):
    text, kb = await build_habits_view(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Command("tasks"))
async def cmd_tasks(message: Message):
    text, kb = await build_tasks_view(message.from_user.id)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>Commands</b>\n"
        "/start   — register + main menu\n"
        "/menu    — main menu\n"
        "/today   — today's habits\n"
        "/habits  — manage habits\n"
        "/tasks   — manage tasks\n"
        "/cancel  — abort current flow\n"
        "/help    — this message\n\n"
        "<b>Habits</b> — recurring trackers (do / don't).\n"
        "<b>Tasks</b> — one-off items with deadlines.\n"
        "<b>Categories</b> — folders for both.",
        parse_mode="HTML",
    )


@router.message(Command("cancel"))
@router.callback_query(F.data == "flow:cancel")
async def cmd_cancel(event, state: FSMContext):
    await state.clear()
    if isinstance(event, CallbackQuery):
        await event.message.answer("Cancelled.", reply_markup=main_menu_kb())
        await event.answer()
    else:
        await event.answer("Cancelled.", reply_markup=main_menu_kb())
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext

from app.core.users import get_or_create_user
from app.ui.keyboards import main_menu_kb, welcome_kb, home_nav_kb
from app.handlers._views import build_today_view, build_habits_view, build_tasks_view

router = Router(name="start")


WELCOME_TEXT = (
    "👋 <b>Welcome to your Habit Tracker!</b>\n\n"

    "I help you <b>build good habits</b> and <b>quit bad ones</b> "
    "by sending daily reminders and keeping score.\n\n"

    "<b>What I do</b>\n"
    "• ✅ Track habits you want to build (\"read 10 pages\", \"gym 3×/week\")\n"
    "• 🚫 Track vices you want to avoid (\"no porn\", \"no smoking\")\n"
    "• 🗂 Manage one-off tasks with deadlines\n"
    "• 💬 Repeat quotes or personal reminders without tracking\n"
    "• 🔔 Ping you at the times you choose — in your timezone\n"
    "• 📊 Show your streaks and weekly progress\n\n"

    "<b>How it works</b>\n"
    "1. Pick a category (Health, Vices, Mind, …)\n"
    "2. Add a habit — say whether it's a DO or a DON'T\n"
    "3. Choose how often and when you want the reminder\n"
    "4. Check in daily by tapping ✅ or ❌\n\n"

    "That's it. Ready to start?"
)


@router.message(Command("start"))
async def cmd_start(message: Message):
    user, created = await get_or_create_user(message.from_user)

    # Install the persistent Home button for new and returning users.
    # Telegram doesn't allow inline and reply keyboards on the same message.
    await message.answer(
        "🏠 Use the Home button below to open your menu anytime.",
        reply_markup=home_nav_kb(),
    )

    if created:
        # First time — show welcome, don't show the menu yet.
        await message.answer(
            WELCOME_TEXT,
            parse_mode="HTML",
            reply_markup=welcome_kb(),
        )
        return

    # Returning user — straight to the main menu.
    await message.answer(
        f"Welcome back, {message.from_user.first_name} 👋",
        reply_markup=main_menu_kb(),
    )


@router.callback_query(F.data == "welcome:continue")
async def welcome_continue(cb: CallbackQuery):
    await cb.message.edit_text(
        "Great. Here's your main menu — pick anything to get started.\n\n"
        "<i>Tip: begin with ⚙️ Settings → change timezone so reminders "
        "fire at the right local time.</i>",
        parse_mode="HTML",
        reply_markup=main_menu_kb(),
    )
    await cb.answer()

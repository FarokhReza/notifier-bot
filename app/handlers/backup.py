"""Private admin-only on-demand backup command."""
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from app.config import ADMIN_TELEGRAM_ID
from app.services.backup import create_and_send_backup

router = Router(name="admin_backup")


@router.message(Command("myid"))
async def show_my_id(msg: Message):
    if msg.chat.type == "private":
        await msg.answer(f"Your Telegram user ID: <code>{msg.from_user.id}</code>", parse_mode="HTML")


@router.message(Command("backup"))
async def backup_now(msg: Message):
    if ADMIN_TELEGRAM_ID <= 0 or msg.chat.type != "private" or msg.from_user.id != ADMIN_TELEGRAM_ID:
        await msg.answer("Not available.")
        return
    await msg.answer("Creating a database backup. I'll send the archive here when it's ready.")
    await create_and_send_backup()

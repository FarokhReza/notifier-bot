from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from database import AsyncSessionLocal
from models import User
from states import SettingsStates
from app.ui.keyboards import settings_kb, timezone_picker_kb
from app.services.scheduler import reschedule_user_reminders

router = Router(name="settings")


async def build_settings_view(user_id: int):
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == user_id)
        )).scalar_one_or_none()

    tz_name = user.timezone if user else "UTC"
    try:
        tz = ZoneInfo(tz_name)
        now_local = datetime.now(tz).strftime("%Y-%m-%d %H:%M")
    except ZoneInfoNotFoundError:
        now_local = "unknown"

    text = (
        f"<b>Settings</b>\n\n"
        f"🌍 Timezone: <code>{tz_name}</code>\n"
        f"🕐 Current time there: {now_local}"
    )
    return text, settings_kb()


@router.callback_query(F.data == "menu:settings")
async def settings_menu(cb: CallbackQuery):
    text, kb = await build_settings_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "settings:tz")
async def timezone_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text(
        "Pick your timezone.\n\n"
        "<i>Reminders will fire at the local times you choose.</i>",
        parse_mode="HTML",
        reply_markup=timezone_picker_kb(),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("tz_pick:"))
async def timezone_pick(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":", 1)[1]

    if choice == "__manual__":
        await state.set_state(SettingsStates.waiting_for_timezone)
        await cb.message.edit_text(
            "Send your timezone name in IANA format.\n\n"
            "Examples:\n"
            "  <code>Asia/Tehran</code>\n"
            "  <code>Europe/London</code>\n"
            "  <code>America/New_York</code>\n\n"
            "Full list: <a href='https://en.wikipedia.org/wiki/List_of_tz_database_time_zones'>"
            "List of tz database time zones</a>",
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        await cb.answer()
        return

    await _save_timezone(cb, choice)


@router.message(SettingsStates.waiting_for_timezone)
async def timezone_manual(msg: Message, state: FSMContext):
    tz_name = msg.text.strip()

    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        await msg.answer(
            "That timezone wasn't recognized. Try again with the exact "
            "IANA name (e.g. <code>Asia/Tehran</code>), or /cancel.",
            parse_mode="HTML",
        )
        return

    await state.clear()

    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == msg.from_user.id)
        )).scalar_one_or_none()
        if user is None:
            await msg.answer("Something's off — try /start first.")
            return
        user.timezone = tz_name
        await db.commit()

    await reschedule_user_reminders(msg.from_user.id)

    await msg.answer(
        f"✅ Timezone set to <code>{tz_name}</code>.\n"
        f"All your reminders will now fire in this zone.",
        parse_mode="HTML",
    )


async def _save_timezone(cb: CallbackQuery, tz_name: str) -> None:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(
            select(User).where(User.telegram_id == cb.from_user.id)
        )).scalar_one_or_none()
        if user is None:
            await cb.answer("Try /start first.", show_alert=True)
            return
        user.timezone = tz_name
        await db.commit()

    await reschedule_user_reminders(cb.from_user.id)

    await cb.message.edit_text(
        f"✅ Timezone set to <code>{tz_name}</code>.\n"
        f"All your reminders will now fire in this zone.",
        parse_mode="HTML",
    )
    await cb.answer()

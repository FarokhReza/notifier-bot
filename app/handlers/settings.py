from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from database import AsyncSessionLocal
from models import User
from states import SettingsStates
from app.ui.keyboards import settings_kb, timezone_picker_kb, language_picker_kb, home_nav_kb
from app.services.scheduler import reschedule_user_reminders
from app.i18n import SUPPORTED_LANGUAGES, normalize_language, set_language, tr
from app.ui.miniapp_keyboard import timezone_picker_keyboard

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

    lang = normalize_language(user.language if user else None)
    text = (
        f"<b>{tr('settings.title', lang=lang)}</b>\n\n"
        f"🌍 {tr('settings.timezone', lang=lang)}: <code>{tz_name}</code>\n"
        f"🕐 {tr('settings.current_time', lang=lang)}: {now_local}\n"
        f"🌐 {tr('settings.language', lang=lang)}: {SUPPORTED_LANGUAGES[lang]}"
    )
    return text, settings_kb(lang)


@router.callback_query(F.data == "menu:settings")
async def settings_menu(cb: CallbackQuery):
    text, kb = await build_settings_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "settings:tz")
async def timezone_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    picker = (timezone_picker_keyboard((await _get_user_timezone(cb.from_user.id)))
              if cb.message.chat.type == "private" else None)
    await cb.message.edit_text(
        tr("settings.pick_timezone"),
        parse_mode="HTML",
        reply_markup=timezone_picker_kb(),
    )
    if picker:
        await cb.message.answer(tr("settings.open_timezone_picker"), reply_markup=picker)
    await cb.answer()


async def _get_user_timezone(user_id: int) -> str:
    async with AsyncSessionLocal() as db:
        value = (await db.execute(select(User.timezone).where(
            User.telegram_id == user_id
        ))).scalar_one_or_none()
    return value or "UTC"


async def save_timezone_from_miniapp(msg: Message, tz_name: str) -> None:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(
            User.telegram_id == msg.from_user.id
        ))).scalar_one_or_none()
        if user is None:
            await msg.answer("Use /start first.", reply_markup=home_nav_kb())
            return
        user.timezone = tz_name
        await db.commit()
    await reschedule_user_reminders(msg.from_user.id)
    await msg.answer(
        tr("settings.timezone_saved", timezone=tz_name),
        parse_mode="HTML", reply_markup=home_nav_kb(),
    )


@router.callback_query(F.data == "settings:language")
async def language_menu(cb: CallbackQuery):
    await cb.message.edit_text(tr("settings.pick_language"), reply_markup=language_picker_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("lang_pick:"))
async def language_pick(cb: CallbackQuery):
    choice = cb.data.split(":", 1)[1]
    if choice not in SUPPORTED_LANGUAGES:
        await cb.answer("Unknown language.", show_alert=True)
        return
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(
            User.telegram_id == cb.from_user.id
        ))).scalar_one_or_none()
        if user is None:
            await cb.answer("Use /start first.", show_alert=True)
            return
        user.language = choice
        await db.commit()
    set_language(choice)
    await cb.message.edit_text(tr("settings.language_saved"))
    await cb.message.answer(tr("menu.ready"), reply_markup=home_nav_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("tz_pick:"))
async def timezone_pick(cb: CallbackQuery, state: FSMContext):
    choice = cb.data.split(":", 1)[1]

    if choice == "__manual__":
        await state.set_state(SettingsStates.waiting_for_timezone)
        await cb.message.edit_text(
            tr("settings.manual_timezone"),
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
            tr("settings.unknown_timezone"),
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
        tr("settings.timezone_saved", timezone=tz_name),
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
        tr("settings.timezone_saved", timezone=tz_name),
        parse_mode="HTML",
    )
    await cb.answer()

from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from sqlalchemy import select

from database import AsyncSessionLocal
from models import User
from states import SettingsStates
from app.ui.keyboards import settings_reply_kb, language_reply_kb, home_nav_kb
from app.services.scheduler import reschedule_user_reminders
from app.i18n import SUPPORTED_LANGUAGES, normalize_language, set_language, tr
from app.ui.miniapp_keyboard import timezone_picker_keyboard

router = Router(name="settings")
CHANGE_LANGUAGE_LABELS = {tr("settings.change_language", lang=lang) for lang in SUPPORTED_LANGUAGES}
LANGUAGE_BY_LABEL = {label: code for code, label in SUPPORTED_LANGUAGES.items()}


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
    return text, settings_reply_kb(lang, tz_name)


@router.callback_query(F.data == "menu:settings")
async def settings_menu(cb: CallbackQuery, state: FSMContext):
    text, kb = await build_settings_view(cb.from_user.id)
    await state.set_state(SettingsStates.menu)
    await cb.message.edit_reply_markup(reply_markup=None)
    await cb.message.answer(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "settings:tz")
async def timezone_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    if cb.message.chat.type != "private":
        await cb.answer(tr("settings.miniapp_private"), show_alert=True)
        return
    picker = timezone_picker_keyboard(await _get_user_timezone(cb.from_user.id))
    if picker is None:
        await cb.answer(tr("settings.miniapp_unavailable"), show_alert=True)
        return
    await cb.message.edit_text(
        tr("settings.pick_timezone"),
        parse_mode="HTML",
        reply_markup=None,
    )
    await cb.message.answer(tr("settings.open_timezone_picker"), reply_markup=picker)
    await cb.answer()


@router.callback_query(F.data.startswith("tz_pick:"))
async def old_timezone_button(cb: CallbackQuery, state: FSMContext):
    """Old messages may still contain timezone buttons; reopen the Mini App."""
    await timezone_menu(cb, state)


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
        parse_mode="HTML", reply_markup=settings_reply_kb(tz_name=tz_name),
    )


@router.message(SettingsStates.menu, F.text.in_(CHANGE_LANGUAGE_LABELS))
async def language_menu_reply(msg: Message, state: FSMContext):
    await state.set_state(SettingsStates.language)
    await msg.answer(tr("settings.pick_language"), reply_markup=language_reply_kb())


@router.message(SettingsStates.language, F.text.in_(LANGUAGE_BY_LABEL))
async def language_pick_reply(msg: Message, state: FSMContext):
    choice = LANGUAGE_BY_LABEL[msg.text]
    if not await _set_language(msg.from_user.id, choice):
        await msg.answer("Use /start first.")
        return
    await state.set_state(SettingsStates.menu)
    text, kb = await build_settings_view(msg.from_user.id)
    await msg.answer(tr("settings.language_saved") + "\n\n" + text,
                     parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "settings:language")
async def language_menu(cb: CallbackQuery, state: FSMContext):
    await state.set_state(SettingsStates.language)
    await cb.message.answer(tr("settings.pick_language"), reply_markup=language_reply_kb())
    await cb.answer()


@router.callback_query(F.data.startswith("lang_pick:"))
async def language_pick(cb: CallbackQuery):
    choice = cb.data.split(":", 1)[1]
    if choice not in SUPPORTED_LANGUAGES:
        await cb.answer("Unknown language.", show_alert=True)
        return
    if not await _set_language(cb.from_user.id, choice):
        await cb.answer("Use /start first.", show_alert=True)
        return
    text, kb = await build_settings_view(cb.from_user.id)
    await cb.message.answer(tr("settings.language_saved") + "\n\n" + text,
                            parse_mode="HTML", reply_markup=kb)
    await cb.answer()


async def _set_language(user_id: int, choice: str) -> bool:
    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(
            User.telegram_id == user_id
        ))).scalar_one_or_none()
        if user is None:
            return False
        user.language = choice
        await db.commit()
    set_language(choice)
    return True

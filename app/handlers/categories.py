from aiogram import Router, F
from html import escape
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, delete, or_, and_

from database import AsyncSessionLocal
from models import Category
from states import CategoryCreateStates
from app.ui.keyboards import home_nav_kb, cancel_kb
from app.i18n import tr

router = Router(name="categories")


async def build_categories_view(user_id: int):
    async with AsyncSessionLocal() as db:
        cats = (await db.execute(
            select(Category)
            .where(or_(Category.is_global == True, Category.user_id == user_id))
            .order_by(Category.is_global.desc(), Category.sort_order, Category.name)
        )).scalars().all()

    lines = [f"<b>{tr('categories.title')}</b>\n"]
    for c in cats:
        scope = f"🌍 {tr('categories.global')}" if c.is_global else f"🔒 {tr('categories.private')}"
        lines.append(f"{escape(c.emoji or '')} <b>{escape(c.name)}</b> — {scope}")

    kb_rows = [[InlineKeyboardButton(text=tr("categories.new"), callback_data="cat:new")]]
    for c in cats:
        if not c.is_global:
            kb_rows.append([InlineKeyboardButton(
                text=f"🗑 {c.name}", callback_data=f"cat:delete:{c.id}")])
    kb_rows.append([InlineKeyboardButton(text=tr("back"), callback_data="menu:root")])

    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=kb_rows)


@router.callback_query(F.data == "menu:categories")
async def categories_menu(cb: CallbackQuery):
    text, kb = await build_categories_view(cb.from_user.id)
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data == "cat:new")
async def cat_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CategoryCreateStates.name)
    await cb.message.answer("Category name? (max 40 chars)", reply_markup=cancel_kb())
    await cb.answer()


@router.message(CategoryCreateStates.name)
async def cat_name(msg: Message, state: FSMContext):
    name = msg.text.strip()[:40]
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(Category).where(or_(
            and_(Category.user_id == msg.from_user.id, Category.name == name),
            and_(Category.is_global == True, Category.name == name),
        )))).scalar_one_or_none()
        if existing:
            await msg.answer("That name is taken. Try another:")
            return
        db.add(Category(user_id=msg.from_user.id, name=name,
                        is_global=False, sort_order=100))
        await db.commit()
    await state.clear()
    await msg.answer(f"✅ Category <b>{escape(name)}</b> created.",
                     parse_mode="HTML", reply_markup=home_nav_kb())


@router.callback_query(F.data.startswith("cat:delete:"))
async def cat_delete(cb: CallbackQuery):
    cid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Category).where(
            Category.id == cid,
            Category.user_id == cb.from_user.id,
            Category.is_global == False,
        ))
        await db.commit()
    await cb.answer("Deleted.")
    await categories_menu(cb)

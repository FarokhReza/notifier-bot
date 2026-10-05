from datetime import datetime, timedelta, timezone
from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, delete

from database import AsyncSessionLocal
from models import Task, Category, Reminder, TaskStatus
from states import TaskCreateStates
from app.core.time import get_user_tz, utcnow
from app.ui.keyboards import main_menu_kb, cancel_kb, category_picker_kb
from app.services.scheduler import schedule_task_reminder

router = Router(name="tasks")


@router.callback_query(F.data == "menu:tasks")
async def tasks_menu(cb: CallbackQuery):
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(Task, Category)
            .outerjoin(Category, Task.category_id == Category.id)
            .where(Task.user_id == cb.from_user.id, Task.status == TaskStatus.OPEN)
            .order_by(Task.due_at.is_(None), Task.due_at, Task.created_at)
        )).all()

    if not rows:
        text = "No open tasks."
    else:
        lines = ["<b>Open tasks</b>\n"]
        for t, c in rows:
            due = f" · due {t.due_at.strftime('%a %d %b %H:%M')}" if t.due_at else ""
            cat = f"[{c.name}] " if c else ""
            lines.append(f"• {cat}<b>{t.title}</b>{due}")
        text = "\n".join(lines)

    kb_rows = [[InlineKeyboardButton(text="➕ New task", callback_data="task:new")]]
    for t, _ in rows:
        kb_rows.append([InlineKeyboardButton(
            text=f"⚙️ {t.title[:40]}", callback_data=f"task:open:{t.id}")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:root")])

    await cb.message.edit_text(text, parse_mode="HTML",
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    await cb.answer()


@router.callback_query(F.data.startswith("task:open:"))
async def task_open(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        t = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))).scalar_one_or_none()
    if not t:
        await cb.answer("Not found.", show_alert=True)
        return
    due = t.due_at.strftime("%a %d %b %Y %H:%M") if t.due_at else "no deadline"
    text = f"<b>{t.title}</b>\nStatus: {t.status.value}\nDue: {due}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Complete", callback_data=f"task:done:{t.id}")],
        [InlineKeyboardButton(text="🗑 Delete",   callback_data=f"task:delete:{t.id}")],
        [InlineKeyboardButton(text="⬅️ Back",     callback_data="menu:tasks")],
    ])
    await cb.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.callback_query(F.data.startswith("task:done:"))
async def task_done(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        t = (await db.execute(select(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))).scalar_one_or_none()
        if t:
            t.status = TaskStatus.DONE
            t.completed_at = utcnow()
            await db.commit()
    await cb.answer("Completed!")
    await tasks_menu(cb)


@router.callback_query(F.data.startswith("task:delete:"))
async def task_delete(cb: CallbackQuery):
    tid = int(cb.data.split(":")[2])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Task).where(
            Task.id == tid, Task.user_id == cb.from_user.id))
        await db.commit()
    await cb.answer("Deleted.")
    await tasks_menu(cb)


# ============ Create flow ============
@router.callback_query(F.data == "task:new")
async def task_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(TaskCreateStates.title)
    await cb.message.answer("Task title?", reply_markup=cancel_kb())
    await cb.answer()


@router.message(TaskCreateStates.title)
async def task_title(msg: Message, state: FSMContext):
    await state.update_data(title=msg.text.strip()[:200])
    await state.set_state(TaskCreateStates.category)
    kb = await category_picker_kb(msg.from_user.id, "task_cat")
    await msg.answer("Category?", reply_markup=kb)


@router.callback_query(TaskCreateStates.category, F.data.startswith("task_cat:"))
async def task_category(cb: CallbackQuery, state: FSMContext):
    raw = cb.data.split(":")[1]
    await state.update_data(category_id=None if raw == "none" else int(raw))
    await state.set_state(TaskCreateStates.due)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏭ No deadline", callback_data="task_due:none")],
        [InlineKeyboardButton(text="❌ Cancel",      callback_data="flow:cancel")],
    ])
    await cb.message.edit_text(
        "Deadline? Send <code>2025-01-20 18:00</code> or <code>today 22:00</code>, or skip.",
        parse_mode="HTML", reply_markup=kb)
    await cb.answer()


@router.message(TaskCreateStates.due)
async def task_due(msg: Message, state: FSMContext):
    text = msg.text.strip().lower()
    tz = await get_user_tz(msg.from_user.id)
    now = datetime.now(tz)
    try:
        if text in ("skip", "no", "none", "-"):
            due = None
        elif " " in text:
            d_part, t_part = text.split(" ", 1)
            t = datetime.strptime(t_part, "%H:%M").time()
            if d_part == "today":
                d = now.date()
            elif d_part == "tomorrow":
                d = (now + timedelta(days=1)).date()
            else:
                d = datetime.strptime(d_part, "%Y-%m-%d").date()
            due = datetime.combine(d, t).replace(tzinfo=tz).astimezone(timezone.utc)
        else:
            raise ValueError
    except ValueError:
        await msg.answer("Couldn't parse. Try <code>2025-01-20 18:00</code> or 'skip'.",
                         parse_mode="HTML")
        return
    await _save_task(msg, state, due)


@router.callback_query(TaskCreateStates.due, F.data == "task_due:none")
async def task_due_none(cb: CallbackQuery, state: FSMContext):
    await _save_task(cb, state, None)


async def _save_task(source, state: FSMContext, due):
    data = await state.get_data()
    user_id = source.from_user.id
    async with AsyncSessionLocal() as db:
        task = Task(user_id=user_id, category_id=data.get("category_id"),
                    title=data["title"], due_at=due, status=TaskStatus.OPEN)
        db.add(task)
        await db.commit()
        await db.refresh(task)
        tid = task.id

        if due is not None:
            fire = due - timedelta(hours=1)
            if fire > utcnow():
                rem = Reminder(user_id=user_id, task_id=tid, fire_at=fire, is_active=True)
                db.add(rem)
                await db.commit()
                await db.refresh(rem)
                schedule_task_reminder(rem.id, user_id, tid, fire)

    await state.clear()
    text = f"✅ Task <b>{data['title']}</b> saved."
    if due:
        text += f"\nDue: {due.astimezone(await get_user_tz(user_id)).strftime('%a %d %b %H:%M')}"

    if isinstance(source, CallbackQuery):
        await source.message.edit_text(text, parse_mode="HTML")
        await source.message.answer("Menu:", reply_markup=main_menu_kb())
        await source.answer()
    else:
        await source.answer(text, parse_mode="HTML", reply_markup=main_menu_kb())
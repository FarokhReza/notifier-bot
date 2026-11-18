"""Show list and item actions on the chat keyboard while keeping old callbacks working."""
from types import SimpleNamespace

from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, KeyboardButton, Message, ReplyKeyboardMarkup

from states import BrowseStates

router = Router(name="reply_navigation")

ACTION_PREFIXES = (
    "menu:", "reminder:", "habit:", "task:", "cat:", "log:", "day:",
)


async def show_actions(message: Message, state: FSMContext, text: str,
                       markup: InlineKeyboardMarkup, **kwargs):
    """Render a legacy list/detail markup as a keyboard with an unambiguous action map."""
    rows = []
    actions = {}
    for row in markup.inline_keyboard:
        keyboard_row = []
        for button in row:
            if not button.callback_data or not button.callback_data.startswith(ACTION_PREFIXES):
                return await message.answer(text, reply_markup=markup, **kwargs)
            label = button.text
            number = 2
            while label in actions:
                label = f"{button.text} ({number})"
                number += 1
            actions[label] = button.callback_data
            keyboard_row.append(KeyboardButton(text=label))
        if keyboard_row:
            rows.append(keyboard_row)
    await state.set_state(BrowseStates.actions)
    await state.update_data(reply_actions=actions)
    keyboard = ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)
    return await message.answer(text, reply_markup=keyboard, **kwargs)


class _MessageProxy:
    def __init__(self, source: Message, state: FSMContext):
        self.source = source
        self.state = state
        self.chat = source.chat

    async def answer(self, text: str, **kwargs):
        markup = kwargs.pop("reply_markup", None)
        if isinstance(markup, InlineKeyboardMarkup):
            return await show_actions(self.source, self.state, text, markup, **kwargs)
        return await self.source.answer(text, reply_markup=markup, **kwargs)

    async def edit_text(self, text: str, **kwargs):
        return await self.answer(text, **kwargs)


class _CallbackProxy:
    def __init__(self, source: Message, state: FSMContext, data: str):
        self.data = data
        self.from_user = source.from_user
        self.message = _MessageProxy(source, state)
        self.source = source

    async def answer(self, text: str | None = None, *, show_alert: bool = False, **_kwargs):
        if text and show_alert:
            await self.source.answer(text)


async def _dispatch(source: Message, state: FSMContext, data: str):
    from . import categories, habits, menu, reminders, tasks

    cb = _CallbackProxy(source, state, data)
    if data == "menu:root":
        await menu.menu_root(cb, state)
    elif data == "menu:reminders":
        await reminders.reminders_menu(cb, state)
    elif data == "menu:habits":
        await habits.habits_menu(cb)
    elif data == "menu:today":
        await habits.today_view(cb)
    elif data == "menu:tasks":
        await tasks.tasks_menu_cb(cb)
    elif data == "menu:categories":
        await categories.categories_menu(cb)
    elif data == "reminder:new":
        await reminders.reminder_new(cb, state)
    elif data.startswith("reminder:open:"):
        await reminders.reminder_open(cb)
    elif data.startswith("reminder:toggle:"):
        await reminders.reminder_toggle(cb)
    elif data.startswith("reminder:edit:"):
        await reminders.reminder_edit(cb, state)
    elif data.startswith("reminder:delete:"):
        await reminders.reminder_delete(cb, state)
    elif data == "habit:new":
        await habits.habit_new(cb, state)
    elif data.startswith("habit:open:"):
        await habits.habit_open(cb)
    elif data.startswith("habit:rename:"):
        await habits.habit_rename_start(cb, state)
    elif data.startswith("habit:edit_time:"):
        await habits.habit_edit_reminder_time(cb, state)
    elif data.startswith("habit:delete:"):
        await habits.habit_delete(cb)
    elif data == "task:new":
        await tasks.task_new(cb, state)
    elif data.startswith("task:open:"):
        await tasks.task_open(cb)
    elif data.startswith("task:rename:"):
        await tasks.task_rename_start(cb, state)
    elif data.startswith("task:add_reminder:"):
        await tasks.task_add_reminder(cb, state)
    elif data.startswith("task:remove_reminder:"):
        await tasks.task_remove_reminder(cb)
    elif data.startswith("task:done:"):
        await tasks.task_done(cb)
    elif data.startswith("task:delete:"):
        await tasks.task_delete(cb)
    elif data == "cat:new":
        await categories.cat_new(cb, state)
    elif data.startswith("cat:delete:"):
        await categories.cat_delete(cb)
    elif data.startswith("log:"):
        await habits.log_habit(cb)
    elif data.startswith("day:"):
        await habits.day_view(cb)


@router.message(BrowseStates.actions, F.text)
async def choose_action(message: Message, state: FSMContext):
    actions = (await state.get_data()).get("reply_actions", {})
    data = actions.get(message.text)
    if data is None:
        raise SkipHandler()
    await _dispatch(message, state, data)

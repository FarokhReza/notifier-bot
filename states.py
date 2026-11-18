from aiogram.fsm.state import State, StatesGroup


class HabitCreateStates(StatesGroup):
    name          = State()
    kind          = State()
    frequency     = State()
    quota         = State()
    category      = State()
    reminder_time = State()


class HabitReminderEditStates(StatesGroup):
    """Input state when changing the reminder time of an existing habit."""
    time = State()


class TaskCreateStates(StatesGroup):
    title    = State()
    category = State()
    due      = State()


class CategoryCreateStates(StatesGroup):
    name = State()

class SettingsStates(StatesGroup):
    menu = State()
    language = State()

class BrowseStates(StatesGroup):
    actions = State()

class ReminderStates(StatesGroup):
    text = State()
    frequency = State()
    time = State()


class ForwardCaptureStates(StatesGroup):
    choice = State()


class HabitRenameStates(StatesGroup):
    title = State()


class TaskRenameStates(StatesGroup):
    title = State()


class TaskReminderStates(StatesGroup):
    time = State()

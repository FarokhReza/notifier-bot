from aiogram.fsm.state import State, StatesGroup


class HabitCreateStates(StatesGroup):
    name          = State()
    kind          = State()
    frequency     = State()
    quota         = State()
    category      = State()
    reminder_time = State()


class TaskCreateStates(StatesGroup):
    title    = State()
    category = State()
    due      = State()


class CategoryCreateStates(StatesGroup):
    name = State()

class SettingsStates(StatesGroup):
    waiting_for_timezone = State()
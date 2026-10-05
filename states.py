from aiogram.fsm.state import State, StatesGroup

class TaskStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_scope = State()

class HabitStates(StatesGroup):
    waiting_for_title = State()
    waiting_for_time = State()
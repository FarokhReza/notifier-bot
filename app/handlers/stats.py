from datetime import datetime, timedelta
from aiogram import Router, F
from aiogram.types import CallbackQuery
from sqlalchemy import select, func

from database import AsyncSessionLocal
from models import Habit, HabitLog, Task, LogStatus, TaskStatus
from app.core.time import get_user_tz
from app.ui.keyboards import back_kb

router = Router(name="stats")
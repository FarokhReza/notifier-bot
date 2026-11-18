from database import AsyncSessionLocal
from models import Reminder
from app.services.scheduler import (
    schedule_habit_reminder, schedule_task_reminder,
)


async def create_habit_reminder(user_id: int, habit_id: int, t) -> Reminder:
    async with AsyncSessionLocal() as db:
        rem = Reminder(user_id=user_id, habit_id=habit_id,
                       time_of_day=t, days_of_week="0,1,2,3,4,5,6", is_active=True)
        db.add(rem)
        await db.commit()
        await db.refresh(rem)
    await schedule_habit_reminder(rem.id, user_id, habit_id, t)
    return rem


async def create_task_reminder(user_id: int, task_id: int, fire_at) -> Reminder:
    async with AsyncSessionLocal() as db:
        rem = Reminder(user_id=user_id, task_id=task_id, fire_at=fire_at, is_active=True)
        db.add(rem)
        await db.commit()
        await db.refresh(rem)
    schedule_task_reminder(rem.id, user_id, task_id, fire_at)
    return rem+
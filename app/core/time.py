from datetime import datetime, timezone
from pytz import timezone as pytz_timezone

from sqlalchemy import select
from database import AsyncSessionLocal
from models import User


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def get_user_tz(tg_id: int):
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(User).where(User.telegram_id == tg_id))
        user = result.scalar_one_or_none()
        tz_name = user.timezone if user else "UTC"
    try:
        return pytz_timezone(tz_name)
    except Exception:
        return pytz_timezone("UTC")
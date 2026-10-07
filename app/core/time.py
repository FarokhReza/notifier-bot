from datetime import datetime, timezone

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")
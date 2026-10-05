from sqlalchemy import select
from database import AsyncSessionLocal
from models import User


async def get_or_create_user(tg_user) -> User:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(User).where(User.telegram_id == tg_user.id)
        )
        user = result.scalar_one_or_none()
        if user is None:
            user = User(
                telegram_id=tg_user.id,
                username=tg_user.username,
                timezone="UTC",
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        elif user.username != tg_user.username:
            user.username = tg_user.username
            await db.commit()
        return user
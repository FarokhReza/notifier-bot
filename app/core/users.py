from sqlalchemy import select
from database import AsyncSessionLocal
from models import User
from app.i18n import normalize_language


async def get_or_create_user(tg_user) -> tuple[User, bool]:
    """Returns (user, created). created=True if this is a brand-new user."""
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
                language=normalize_language(getattr(tg_user, "language_code", None)),
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
            return user, True

        # Update username if changed
        if user.username != tg_user.username:
            user.username = tg_user.username
            await db.commit()

        return user, False

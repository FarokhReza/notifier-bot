"""
Management CLI. Usage:
    python manage.py init      # apply database migrations
    python manage.py seed      # insert global categories
    python manage.py reset     # drop + recreate (DESTRUCTIVE)
    python manage.py stats     # row counts
"""
import argparse
import asyncio

from sqlalchemy import text, select, func, delete
from database import AsyncSessionLocal, init_db, engine
from models import (
    Base, Category, User, Habit, HabitLog, Task, Reminder,
)


DEFAULTS = [
    ("Health", "💪", 10),
    ("Vices",  "🚫", 20),
    ("Mind",   "🧠", 30),
    ("Diet",   "🥗", 40),
    ("Work",   "💼", 50),
    ("Home",   "🏠", 60),
    ("Other",  "📦", 99),
]


async def cmd_init():
    print("Applying database migrations...")
    await init_db()
    print("Done.")


async def cmd_seed():
    await init_db()
    async with AsyncSessionLocal() as db:
        for name, emoji, order in DEFAULTS:
            exists = (await db.execute(
                select(Category).where(
                    Category.is_global == True, Category.name == name
                )
            )).scalar_one_or_none()
            if not exists:
                db.add(Category(user_id=None, name=name, emoji=emoji,
                                is_global=True, sort_order=order))
        await db.commit()
    print("Global categories seeded.")


async def cmd_reset():
    confirm = input("This DELETES all data. Type 'yes' to continue: ")
    if confirm.strip().lower() != "yes":
        print("Aborted.")
        return
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    await init_db()
    await cmd_seed()
    print("Reset complete.")


async def cmd_stats():
    async with AsyncSessionLocal() as db:
        for model in (User, Category, Habit, HabitLog, Task, Reminder):
            n = (await db.execute(
                select(func.count()).select_from(model)
            )).scalar()
            print(f"{model.__tablename__:>12}: {n}")


COMMANDS = {
    "init":  cmd_init,
    "seed":  cmd_seed,
    "reset": cmd_reset,
    "stats": cmd_stats,
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=COMMANDS.keys())
    args = parser.parse_args()
    asyncio.run(COMMANDS[args.command]())


if __name__ == "__main__":
    main()

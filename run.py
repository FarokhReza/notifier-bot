import asyncio
import logging

from app.bot import bot, dp, scheduler
from app.logging_setup import setup_logging
from app.handlers import register_all_routers
from app.services.scheduler import restore_schedules
from database import init_db


async def main() -> None:
    setup_logging()
    log = logging.getLogger("bot")

    await init_db()
    register_all_routers(dp)
    await restore_schedules()

    scheduler.start()
    log.info("Bot starting...")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    asyncio.run(main())
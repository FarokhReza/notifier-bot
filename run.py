import asyncio
import logging

from app.bot import bot, dp, scheduler
from app.logging_setup import setup_logging
from app.handlers import register_all_routers
from app.services.scheduler import restore_schedules
from database import init_db
from app.config import WEBAPP_URL
from app.miniapp import start_webapp_server
from app.services.backup import schedule_daily_backup
from app.i18n import UserLanguageMiddleware


async def main() -> None:
    setup_logging()
    log = logging.getLogger("bot")

    await init_db()
    dp.update.outer_middleware(UserLanguageMiddleware())
    register_all_routers(dp)
    await restore_schedules()
    schedule_daily_backup()

    webapp_runner = await start_webapp_server() if WEBAPP_URL else None
    scheduler.start()
    log.info("Bot starting...")
    try:
        await dp.start_polling(bot)
    finally:
        scheduler.shutdown(wait=False)
        if webapp_runner:
            await webapp_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())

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
from app.services.habit_grace import mark_unanswered_days_missed
from app.i18n import UserLanguageMiddleware
from apscheduler.triggers.interval import IntervalTrigger


async def main() -> None:
    setup_logging()
    log = logging.getLogger("bot")

    await init_db()
    dp.update.outer_middleware(UserLanguageMiddleware())
    register_all_routers(dp)
    await restore_schedules()
    scheduler.add_job(
        restore_schedules, trigger=IntervalTrigger(minutes=1), kwargs={"missing_only": True},
        id="reconcile_reminder_schedules", replace_existing=True, coalesce=True, max_instances=1,
    )
    await mark_unanswered_days_missed(catch_up=True)
    schedule_daily_backup()
    scheduler.add_job(
        mark_unanswered_days_missed, trigger=IntervalTrigger(minutes=1),
        id="habit_missed_grace", replace_existing=True, coalesce=True, max_instances=1,
    )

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

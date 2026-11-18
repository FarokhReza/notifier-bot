from aiogram import Dispatcher

from . import start, menu, habits, tasks, categories, stats, settings, reminders, miniapp_data, backup, reply_navigation


def register_all_routers(dp: Dispatcher) -> None:
    """Attach every feature router to the dispatcher.
    Order matters — more specific routers first."""
    dp.include_router(miniapp_data.router)
    dp.include_router(backup.router)
    dp.include_router(reminders.forward_router)
    dp.include_router(start.router)
    dp.include_router(menu.router)
    dp.include_router(reply_navigation.router)
    dp.include_router(reminders.router)
    dp.include_router(habits.router)
    dp.include_router(tasks.router)
    dp.include_router(categories.router)
    dp.include_router(settings.router)
    dp.include_router(stats.router)
    dp.include_router(reminders.capture_router)

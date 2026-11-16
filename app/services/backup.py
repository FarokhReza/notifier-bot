"""Daily PostgreSQL dump delivered to one configured Telegram admin."""
import asyncio
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import tempfile
from zoneinfo import ZoneInfo

from aiogram.types import FSInputFile
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.engine import make_url

from app.bot import bot, scheduler
from app.config import (ADMIN_TELEGRAM_ID, BACKUP_TIME, BACKUP_TIMEZONE,
                        DATABASE_URL)

log = logging.getLogger("backup")
MAX_TELEGRAM_UPLOAD = 50_000_000
_backup_lock = asyncio.Lock()


def _pg_environment() -> dict[str, str]:
    """Pass database credentials through the child environment, never argv."""
    url = make_url(DATABASE_URL)
    if url.get_backend_name() != "postgresql" or not url.database:
        raise ValueError("Daily backups require a PostgreSQL DATABASE_URL")
    env = os.environ.copy()
    for key in ("PGHOST", "PGPORT", "PGUSER", "PGPASSWORD", "PGDATABASE", "PGSSLMODE"):
        env.pop(key, None)
    env["PGDATABASE"] = url.database
    if url.host:
        env["PGHOST"] = url.host
    if url.port:
        env["PGPORT"] = str(url.port)
    if url.username:
        env["PGUSER"] = url.username
    if url.password:
        env["PGPASSWORD"] = url.password
    sslmode = url.query.get("sslmode") or url.query.get("ssl")
    if isinstance(sslmode, str) and sslmode in (
        "disable", "allow", "prefer", "require", "verify-ca", "verify-full"
    ):
        env["PGSSLMODE"] = sslmode
    return env


async def _write_dump(path: Path) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as output:
        process = await asyncio.create_subprocess_exec(
            "pg_dump", "--format=custom", "--no-owner", "--no-acl",
            stdout=output, stderr=asyncio.subprocess.PIPE,
            env=_pg_environment(),
        )
        try:
            await asyncio.wait_for(process.communicate(), timeout=900)
        except TimeoutError:
            process.kill()
            await process.wait()
            raise RuntimeError("pg_dump timed out") from None
        except asyncio.CancelledError:
            process.kill()
            await process.wait()
            raise
    if process.returncode != 0:
        log.error("pg_dump exited with code %s", process.returncode)
        raise RuntimeError("pg_dump failed")
    with path.open("rb") as archive:
        signature = archive.read(5)
    if signature != b"PGDMP":
        raise RuntimeError("pg_dump produced an invalid archive")


async def create_and_send_backup() -> bool:
    if ADMIN_TELEGRAM_ID <= 0:
        return False
    async with _backup_lock:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        filename = f"notifier-{stamp}-UTC.dump"
        try:
            with tempfile.TemporaryDirectory(prefix="notifier-backup-") as directory:
                archive = Path(directory) / filename
                await _write_dump(archive)
                size = archive.stat().st_size
                if size > MAX_TELEGRAM_UPLOAD:
                    raise RuntimeError("backup exceeds Telegram's 50 MB upload limit")
                await bot.send_document(
                    ADMIN_TELEGRAM_ID, FSInputFile(archive, filename=filename),
                    caption=f"Database backup · {stamp} UTC · {size:,} bytes",
                )
            log.info("database backup delivered to admin")
            return True
        except Exception as exc:
            log.exception("database backup failed")
            try:
                # No archive or credentials are included in this alert.
                await bot.send_message(ADMIN_TELEGRAM_ID, "⚠️ Database backup failed. Check the bot logs.")
            except Exception:
                log.exception("could not notify admin about backup failure")
            return False


def schedule_daily_backup() -> None:
    if ADMIN_TELEGRAM_ID <= 0:
        log.info("daily database backup disabled: ADMIN_TELEGRAM_ID not set")
        return
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", BACKUP_TIME):
        raise ValueError("BACKUP_TIME must be HH:MM in 24-hour format")
    hour, minute = map(int, BACKUP_TIME.split(":"))
    scheduler.add_job(
        create_and_send_backup,
        trigger=CronTrigger(hour=hour, minute=minute, timezone=ZoneInfo(BACKUP_TIMEZONE)),
        id="daily_database_backup", replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=3600,
    )
    log.info("daily database backup scheduled for %s %s", BACKUP_TIME, BACKUP_TIMEZONE)

import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN missing in .env")

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL missing in .env")

DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "UTC")

# Public HTTPS URL for the Telegram Mini App, served by this process through a
# reverse proxy. Leave empty to use the existing in-chat picker.
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "127.0.0.1")
WEBAPP_PORT = int(os.getenv("WEBAPP_PORT", "8080"))

# Daily database backup. Disabled until an admin's numeric Telegram ID is set.
ADMIN_TELEGRAM_ID = int(os.getenv("ADMIN_TELEGRAM_ID") or "0")
BACKUP_TIMEZONE = os.getenv("BACKUP_TIMEZONE", "Asia/Tehran")
BACKUP_TIME = os.getenv("BACKUP_TIME", "02:00")

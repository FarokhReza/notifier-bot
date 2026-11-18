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

# Public HTTPS host for both Mini App pages. WEBAPP_URL remains a legacy
# fallback for installations that have not moved to the shared host yet.
WEBAPP_BASE_URL = os.getenv("WEBAPP_BASE_URL", "").strip().rstrip("/")
_legacy_webapp_url = os.getenv("WEBAPP_URL", "").strip()
if not WEBAPP_BASE_URL and _legacy_webapp_url.startswith("https://"):
    for suffix in ("/miniapp/clock", "/miniapp"):
        if _legacy_webapp_url.rstrip("/").endswith(suffix):
            WEBAPP_BASE_URL = _legacy_webapp_url.rstrip("/")[:-len(suffix)]
            break
WEBAPP_URL = (f"{WEBAPP_BASE_URL}/miniapp/clock" if WEBAPP_BASE_URL
              else _legacy_webapp_url)
TIMEZONE_WEBAPP_URL = (f"{WEBAPP_BASE_URL}/miniapp/choose-timezone"
                       if WEBAPP_BASE_URL else "")
WEBAPP_HOST = os.getenv("WEBAPP_HOST", "127.0.0.1")
WEBAPP_PORT = int(os.getenv("WEBAPP_PORT", "8080"))

# Daily database backup. Disabled until an admin's numeric Telegram ID is set.
ADMIN_TELEGRAM_ID = int(os.getenv("ADMIN_TELEGRAM_ID") or "0")
BACKUP_TIMEZONE = os.getenv("BACKUP_TIMEZONE", "Asia/Tehran")
BACKUP_TIME = os.getenv("BACKUP_TIME", "02:00")

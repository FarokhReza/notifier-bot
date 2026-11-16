"""Reply-keyboard launcher for the Telegram Mini App."""
from urllib.parse import urlencode

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, WebAppInfo

from app.config import WEBAPP_URL


def picker_keyboard(tz_name: str, *, mode: str = "datetime") -> ReplyKeyboardMarkup | None:
    if not WEBAPP_URL.startswith("https://"):
        return None
    separator = "&" if "?" in WEBAPP_URL else "?"
    url = WEBAPP_URL + separator + urlencode({"tz": tz_name, "mode": mode})
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text="🕐 Open time picker" if mode == "time" else "📅 Open date and time picker",
                        web_app=WebAppInfo(url=url))],
        [KeyboardButton(text="🏠 Home")],
    ], resize_keyboard=True, is_persistent=True)

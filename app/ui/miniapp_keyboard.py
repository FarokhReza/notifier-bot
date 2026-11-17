"""Reply-keyboard launcher for the Telegram Mini App."""
from urllib.parse import urlencode

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, WebAppInfo

from app.config import WEBAPP_URL, TIMEZONE_WEBAPP_URL
from app.ui.keyboards import home_nav_kb
from app.i18n import tr


def picker_keyboard(tz_name: str, *, mode: str = "datetime") -> ReplyKeyboardMarkup | None:
    if not WEBAPP_URL.startswith("https://"):
        return None
    separator = "&" if "?" in WEBAPP_URL else "?"
    url = WEBAPP_URL + separator + urlencode({"tz": tz_name, "mode": mode})
    navigation = home_nav_kb()
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=tr("picker.time" if mode == "time" else "picker.datetime"),
                        web_app=WebAppInfo(url=url))],
        *navigation.keyboard,
    ], resize_keyboard=True, is_persistent=True)


def timezone_picker_keyboard(tz_name: str) -> ReplyKeyboardMarkup | None:
    if not TIMEZONE_WEBAPP_URL.startswith("https://"):
        return None
    separator = "&" if "?" in TIMEZONE_WEBAPP_URL else "?"
    url = TIMEZONE_WEBAPP_URL + separator + urlencode({"tz": tz_name})
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=tr("settings.change_timezone_miniapp"), web_app=WebAppInfo(url=url))],
        *home_nav_kb().keyboard,
    ], resize_keyboard=True, is_persistent=True)

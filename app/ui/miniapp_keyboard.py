"""Reply-keyboard launcher for the Telegram Mini App."""
from urllib.parse import urlencode

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, WebAppInfo

from app.config import WEBAPP_URL
from app.ui.keyboards import home_nav_kb
from app.ui.miniapp_urls import timezone_picker_url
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
    url = timezone_picker_url(tz_name)
    if url is None:
        return None
    return ReplyKeyboardMarkup(keyboard=[
        [KeyboardButton(text=tr("settings.change_timezone_miniapp"), web_app=WebAppInfo(url=url))],
    ], resize_keyboard=True, is_persistent=True)

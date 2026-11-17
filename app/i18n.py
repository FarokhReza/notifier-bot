"""User language context and translation lookup.

Each language lives in app/locales/<code>.py. Missing text falls back to English.
"""

from contextvars import ContextVar

from aiogram import BaseMiddleware
from sqlalchemy import select

from app.locales import ar, de, en, es, fa, fr, pt, ru, tr as turkish
from database import AsyncSessionLocal
from models import User


SUPPORTED_LANGUAGES = {
    "en": "English", "fa": "فارسی", "ar": "العربية", "es": "Español",
    "fr": "Français", "de": "Deutsch", "tr": "Türkçe",
    "ru": "Русский", "pt": "Português",
}
TEXT = {
    "en": en.TEXT, "fa": fa.TEXT, "ar": ar.TEXT, "es": es.TEXT,
    "fr": fr.TEXT, "de": de.TEXT, "tr": turkish.TEXT,
    "ru": ru.TEXT, "pt": pt.TEXT,
}
_language = ContextVar("bot_language", default="en")


def normalize_language(code: str | None) -> str:
    base = (code or "").lower().replace("_", "-").split("-", 1)[0]
    return base if base in SUPPORTED_LANGUAGES else "en"


def current_language() -> str:
    return _language.get()


def set_language(code: str):
    return _language.set(normalize_language(code))


def tr(key: str, *, lang: str | None = None, **values) -> str:
    language = normalize_language(lang or current_language())
    template = TEXT[language].get(key, TEXT["en"].get(key, key))
    return template.format(**values)


async def language_for_user(user_id: int) -> str:
    async with AsyncSessionLocal() as db:
        value = (await db.execute(select(User.language).where(
            User.telegram_id == user_id
        ))).scalar_one_or_none()
    return normalize_language(value)


class UserLanguageMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        actor = getattr(getattr(event, "event", event), "from_user", None)
        language = await language_for_user(actor.id) if actor else "en"
        token = set_language(language)
        try:
            return await handler(event, data)
        finally:
            _language.reset(token)

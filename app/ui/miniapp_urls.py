"""Public Mini App URLs shared by inline and reply keyboards."""
from urllib.parse import urlencode

from app.config import TIMEZONE_WEBAPP_URL


def timezone_picker_url(tz_name: str) -> str | None:
    if not TIMEZONE_WEBAPP_URL.startswith("https://"):
        return None
    separator = "&" if "?" in TIMEZONE_WEBAPP_URL else "?"
    return TIMEZONE_WEBAPP_URL + separator + urlencode({"tz": tz_name})

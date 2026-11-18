"""Telegram Mini App pages for clock and timezone selection."""
import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import web
from aiogram.utils.web_app import safe_parse_webapp_init_data
from sqlalchemy import select
from timezonefinder import TimezoneFinder

from app.config import BOT_TOKEN, WEBAPP_HOST, WEBAPP_PORT
from app.services.scheduler import reschedule_user_reminders
from database import AsyncSessionLocal
from models import User


HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <title>Choose date and time</title>
  <script src="https://telegram.org/js/telegram-web-app.js"></script>
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; padding: 24px 20px; font: 16px system-ui, sans-serif;
      color: var(--tg-theme-text-color, #17202a);
      background: var(--tg-theme-bg-color, #fff); }
    main { max-width: 480px; margin: 0 auto; }
    h1 { font-size: 24px; margin: 12px 0; }
    p { color: var(--tg-theme-hint-color, #666); line-height: 1.45; }
    label { display: block; font-weight: 600; margin: 28px 0 8px; }
    input { display: block; width: 100%; padding: 14px; font: inherit; border-radius: 12px;
      border: 1px solid var(--tg-theme-hint-color, #aaa); color: inherit;
      background: var(--tg-theme-secondary-bg-color, #f4f4f4); }
    button { width: 100%; margin-top: 24px; padding: 15px; border: 0; border-radius: 12px;
      color: var(--tg-theme-button-text-color, #fff);
      background: var(--tg-theme-button-color, #2481cc); font: 600 17px system-ui; }
    #error { color: #c0392b; min-height: 1.4em; }
  </style>
</head>
<body><main>
  <h1 id="heading">Choose date and time</h1>
  <p>Pick the date and time in your bot timezone: <strong id="zone"></strong>.</p>
  <label id="field-label" for="when">Date and time</label>
  <input id="when" type="datetime-local" required>
  <button id="save" type="button">Continue in chat</button>
  <p id="error" role="alert"></p>
</main>
<script>
  const tg = window.Telegram?.WebApp;
  const params = new URLSearchParams(location.search);
  const timeOnly = params.get('mode') === 'time';
  document.getElementById('zone').textContent = params.get('tz') || 'UTC';
  if (timeOnly) {
    document.getElementById('heading').textContent = 'Choose a time';
    document.getElementById('field-label').textContent = 'Time';
    document.getElementById('when').type = 'time';
  }
  tg?.ready();
  tg?.expand();
  document.getElementById('save').addEventListener('click', () => {
    const value = document.getElementById('when').value;
    const error = document.getElementById('error');
    const valid = timeOnly ? /^\\d{2}:\\d{2}$/.test(value)
                           : /^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}$/.test(value);
    if (!valid) {
      error.textContent = 'Please choose both a date and time.';
      return;
    }
    if (!tg || !tg.sendData) {
      error.textContent = 'Open this page from the bot in Telegram.';
      return;
    }
    tg.sendData(JSON.stringify({ type: timeOnly ? 'local_time' : 'task_datetime', value }));
  });
</script>
</body></html>"""


async def page(_request: web.Request) -> web.Response:
    return web.Response(text=HTML, content_type="text/html", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


@lru_cache(maxsize=1)
def _timezone_html() -> str:
    template = (Path(__file__).with_name("miniapp_pages") / "choose_timezone.html").read_text(encoding="utf-8")
    world = (Path(__file__).with_name("miniapp_pages") / "world.svg").read_text(encoding="utf-8")
    return template.replace("__WORLD_SVG__", world)


@lru_cache(maxsize=1)
def _timezone_finder() -> TimezoneFinder:
    return TimezoneFinder()


async def timezone_page(_request: web.Request) -> web.Response:
    response = web.Response(text=_timezone_html(), content_type="text/html", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })
    response.enable_compression()
    return response


async def timezone_at(request: web.Request) -> web.Response:
    try:
        latitude = float(request.query["lat"])
        longitude = float(request.query["lon"])
        if not (math.isfinite(latitude) and math.isfinite(longitude)
                and -90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError
    except (KeyError, ValueError):
        raise web.HTTPBadRequest(text="Invalid coordinates")
    zone = _timezone_finder().timezone_at(lat=latitude, lng=longitude)
    if not zone or zone.startswith("Etc/"):
        raise web.HTTPNotFound(text="No timezone at this location")
    try:
        ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        raise web.HTTPNotFound(text="Timezone unavailable")
    return web.json_response({"timezone": zone}, headers={"Cache-Control": "public, max-age=86400"})


async def save_timezone(request: web.Request) -> web.Response:
    try:
        payload = await request.json()
        init_data = payload["init_data"]
        zone = payload["timezone"]
        if not isinstance(init_data, str) or not isinstance(zone, str) or len(zone) > 64:
            raise ValueError
        session = safe_parse_webapp_init_data(BOT_TOKEN, init_data)
        now = datetime.now(timezone.utc)
        auth_date = session.auth_date.replace(tzinfo=timezone.utc) if session.auth_date.tzinfo is None else session.auth_date
        age = now - auth_date
        if not session.user or not -timedelta(minutes=1) <= age <= timedelta(hours=1):
            raise ValueError
        ZoneInfo(zone)
    except (KeyError, TypeError, ValueError, ZoneInfoNotFoundError):
        raise web.HTTPUnauthorized(text="Invalid or expired Mini App session")

    async with AsyncSessionLocal() as db:
        user = (await db.execute(select(User).where(User.telegram_id == session.user.id))).scalar_one_or_none()
        if user is None:
            raise web.HTTPNotFound(text="Use /start in the bot first")
        user.timezone = zone
        await db.commit()
    await reschedule_user_reminders(session.user.id)
    return web.json_response({"timezone": zone}, headers={"Cache-Control": "no-store"})


def make_webapp() -> web.Application:
    app = web.Application()
    app.router.add_get("/miniapp/clock", page)
    app.router.add_get("/miniapp/choose-timezone", timezone_page)
    app.router.add_get("/miniapp/timezone-at", timezone_at)
    app.router.add_post("/miniapp/timezone", save_timezone)
    app.router.add_get("/miniapp", old_page_redirect)
    app.router.add_get("/miniapp/", old_page_redirect)
    return app


async def old_page_redirect(_request: web.Request) -> web.Response:
    raise web.HTTPFound("/miniapp/clock")


async def start_webapp_server() -> web.AppRunner:
    app = make_webapp()
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, WEBAPP_HOST, WEBAPP_PORT).start()
    except Exception:
        await runner.cleanup()
        raise
    return runner

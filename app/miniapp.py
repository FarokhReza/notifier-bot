"""Telegram Mini App pages for clock and timezone selection."""
import json
from functools import lru_cache
from pathlib import Path
from zoneinfo import available_timezones

from aiohttp import web

from app.config import WEBAPP_HOST, WEBAPP_PORT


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
    zones = sorted({"UTC"} | {
        zone for zone in available_timezones()
        if "/" in zone and not zone.startswith(("Etc/", "posix/", "right/"))
    })
    return template.replace("__TIMEZONES__", json.dumps(zones, ensure_ascii=False))


async def timezone_page(_request: web.Request) -> web.Response:
    return web.Response(text=_timezone_html(), content_type="text/html", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


def make_webapp() -> web.Application:
    app = web.Application()
    app.router.add_get("/miniapp/clock", page)
    app.router.add_get("/miniapp/choose-timezone", timezone_page)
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

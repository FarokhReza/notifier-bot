# Notifier Bot

Telegram bot for tracking habits (do / don't) and one-off tasks with deadlines.
The persistent chat keyboard contains Reminders, Today, Habits, Tasks,
Categories, Settings, and Home. Opening a section replaces the chat keyboard
with its list and item actions. Setup and confirmation choices stay attached to
the relevant message.
Opening Settings replaces the chat keyboard with Change timezone, Change
language, and Home. Choosing a language shows language buttons there too.
English, Persian, Arabic, Spanish, French, German, Turkish, Russian, and
Portuguese are available under **Settings → Change language**. New users start
in a supported Telegram language when available; existing accounts keep English
until they choose another language. The bot adds the language column automatically
on startup. Translation catalogs live in `app/locales/`. The main navigation and
common screens are translated; text not yet translated in a language falls back
to English.
Open a habit or task from the menu and tap **Edit title** to rename it.
The current title appears with a **Copy title** button; paste it into the chat
box, change the wording, and send it back.
The Today screen has Previous day and Next day controls, so a habit result can
be corrected after midnight. An unanswered habit day becomes Missed 48 hours
after the midnight that ended that day, using the user's timezone. Existing
check-ins are kept, and an automatic Missed result can still be corrected.

Standalone reminders repeat quotes or other text without done/missed tracking.
Open a saved reminder to pause or resume it. Open a task to add multiple
reminders at specific future dates and times, or remove an upcoming reminder.
If the bot is offline when a task reminder is due, it sends that reminder
after restarting while the task is still open. Successful one-time deliveries
are recorded, and temporary Telegram delivery failures are retried after five
minutes. On the first upgrade to this version, already-overdue task reminders
from older versions are retired because their prior delivery status is unknown.
Task deadlines and extra task reminders open a Telegram Mini App with the
phone's date and time controls when `WEBAPP_BASE_URL` is configured. Habit and
recurring reminders open its time-only control. The bot confirms the choice in
the saved timezone before saving. Without an HTTPS URL, the in-chat calendar
and time shortcuts remain available. Exact date and time entry also works.
Open **Home → 🔔 Reminders** (or `/reminders`), add your text, choose every
day, weekdays (Mon–Fri), or weekends (Sat–Sun), and enter a 24-hour time such
as `09:00`. Set your timezone under Settings. Open a saved reminder to edit
its text and schedule or delete it. Schedules survive restarts and follow
timezone changes. If the bot was offline at a habit or recurring text reminder's
scheduled time, it sends today's reminder after restarting. It does not replay
older days, and each recurring reminder is sent at most once per local day.
The bot adds a delivery-date column automatically on upgrade. To avoid duplicate
messages, reminders already due on that first upgrade are not replayed that day.

You can also forward a text message directly to the bot in private chat, then
choose **Task**, **Habit**, or **Just a reminder**. A task continues to its
category and deadline; a habit continues to its kind and schedule; a standalone
reminder continues to its frequency and time. The first line becomes the task
title or habit name, and the full text is kept as its description. Forwarded media captions are saved as text;
attachments and original sender attribution are not retained. Messages must
contain 1–3000 characters. Finish or cancel an existing setup before forwarding
another message. Nothing is saved until you choose a time.

Plain text and captioned messages sent in private chat also start this flow
when no setup is active. This covers Saved Messages and copies that arrive
without forwarding metadata. Commands and Home keep their normal behavior.

## Setup

1. Clone the repo
2. `python3.12 -m venv venv && source venv/bin/activate`
3. `pip install -r requirements.txt`
4. `cp .env.example .env` and fill in `BOT_TOKEN` + `DATABASE_URL`
5. Create the database (Postgres): see `docs/setup.md`
6. `python run.py`

The bot applies pending Alembic migrations at startup. `python manage.py init`
applies the same upgrades without starting the bot. The first run adopts an
existing Notifier database and backfills legacy reminder delivery state where
the tracking columns are missing.

Run tests with `python -m unittest discover -s tests`. To include the migration
integration tests, set `TEST_DATABASE_URL` to a PostgreSQL test database using
the `postgresql+asyncpg` driver. The tests create isolated schemas there.

## Mini App setup

Set `WEBAPP_BASE_URL=https://botfeatures.thez.qzz.io` in `.env`. The bot serves
`/miniapp/clock` for date and time and `/miniapp/choose-timezone` for a map
timezone picker with a small, bundled world map. Tap a country and the bot
looks up the timezone for that exact point; zoom near borders if needed.
Only the selected point is marked. The displayed timezone and local time can
be checked before saving. The map is derived from Natural Earth's public-domain
110m country boundaries via `world-atlas`; it does not request map tiles.
Timezone boundary data is installed on the server with `timezonefinder`.
Telegram requires
public HTTPS. `run.py` serves both paths on
`WEBAPP_HOST:WEBAPP_PORT` (default `127.0.0.1:8080`); forward `/miniapp/` on
the new host to that local address in Nginx. For example, inside the new host's
HTTPS server block:

```nginx
location = /miniapp {
    return 302 /miniapp/clock;
}

location /miniapp/ {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

Restart the bot after changing `.env`. The clock page sends the chosen date or
time back through Telegram for confirmation. The timezone page saves a valid
IANA timezone immediately and rebuilds that user's reminder schedules. The old
`/miniapp` path redirects to `/miniapp/clock` during migration.
Settings offers timezone selection only through the Mini App. Set
`WEBAPP_BASE_URL` before letting users change their timezone. The **Change
timezone** button in Settings opens the map directly; inline Mini App saves
are checked against Telegram's signed session data before changing the user.

## Daily admin backup

Message `/myid` to the bot in a private chat to get your numeric user ID.
Set `ADMIN_TELEGRAM_ID` to that ID in `.env`, then restart the bot. The bot
will send a PostgreSQL custom-format `.dump` archive to that private chat at
`BACKUP_TIME` in `BACKUP_TIMEZONE` (defaults: `02:00`, `Asia/Tehran`). Send
`/backup` from that same account to make an immediate backup and check that
delivery works. Other accounts cannot use the backup command. The admin must
have started a private chat with the bot for Telegram to accept the file.
Archives are created in a temporary directory and removed after delivery or
failure. A failed run sends an admin alert when possible and logs the error.
Telegram's Bot API currently limits document uploads to 50 MB; larger archives
trigger an alert instead. A custom archive can be inspected with
`pg_restore --list notifier-*.dump` and restored with `pg_restore`.

## Layout

- `run.py` — entry point
- `app/` — bot code (handlers, services, UI, core helpers)
- `models.py` — SQLAlchemy models
- `database.py` — engine + session
- `states.py` — FSM state groups

## Run as a service

See `docs/systemd.md`.

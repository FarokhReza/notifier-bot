# Notifier Bot

Telegram bot for tracking habits (do / don't) and one-off tasks with deadlines.
Open a habit or task from the menu and tap **Edit title** to rename it.
The current title appears with a **Copy title** button; paste it into the chat
box, change the wording, and send it back.

Standalone reminders repeat quotes or other text without done/missed tracking.
Open a saved reminder to pause or resume it. Open a task to add multiple
reminders at specific future dates and times, or remove an upcoming reminder.
Task deadlines and extra task reminders open a Telegram Mini App with the
phone's date and time controls when `WEBAPP_URL` is configured. Habit and
recurring reminders open its time-only control. The bot confirms the choice in
the saved timezone before saving. Without an HTTPS URL, the in-chat calendar
and time shortcuts remain available. Exact date and time entry also works.
Open **Home → 🔔 Reminders** (or `/reminders`), add your text, choose every
day, weekdays (Mon–Fri), or weekends (Sat–Sun), and enter a 24-hour time such
as `09:00`. Set your timezone under Settings. Open a saved reminder to edit
its text and schedule or delete it. Schedules survive restarts and follow
timezone changes. This uses the existing reminders table; no migration is needed.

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

## Mini App setup

Set `WEBAPP_URL` to a public HTTPS address ending in `/miniapp`, for example
`https://bot.example.com/miniapp`. Telegram requires HTTPS for a Mini App.
`run.py` serves this page on `WEBAPP_HOST:WEBAPP_PORT` (default
`127.0.0.1:8080`); configure your HTTPS reverse proxy to forward `/miniapp`
to that local address. Restart the bot after configuring the URL. No database
migration is needed. The page sends the chosen date back through Telegram; the
bot checks it against the user's saved timezone and asks for confirmation.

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

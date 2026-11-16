# Notifier Bot

Telegram bot for tracking habits (do / don't) and one-off tasks with deadlines.

Standalone reminders repeat quotes or other text without done/missed tracking.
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

## Layout

- `run.py` — entry point
- `app/` — bot code (handlers, services, UI, core helpers)
- `models.py` — SQLAlchemy models
- `database.py` — engine + session
- `states.py` — FSM state groups

## Run as a service

See `docs/systemd.md`.

# Notifier Bot

Telegram bot for tracking habits (do / don't) and one-off tasks with deadlines.

Standalone reminders repeat quotes or other text without done/missed tracking.
Open **Home → 🔔 Reminders** (or `/reminders`), add your text, choose every
day, weekdays (Mon–Fri), or weekends (Sat–Sun), and enter a 24-hour time such
as `09:00`. Set your timezone under Settings. Open a saved reminder to edit
its text and schedule or delete it. Schedules survive restarts and follow
timezone changes. This uses the existing reminders table; no migration is needed.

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

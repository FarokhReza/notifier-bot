# Notifier Bot

Telegram bot for tracking habits (do / don't) and one-off tasks with deadlines.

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

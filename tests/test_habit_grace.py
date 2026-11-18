import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from sqlalchemy.dialects import postgresql

from app.handlers import _views, habits
from app.services import habit_grace
from models import HabitKind, LogStatus


def session_with_results(*results):
    db = AsyncMock()
    db.execute.side_effect = results
    factory = MagicMock()
    factory.return_value.__aenter__ = AsyncMock(return_value=db)
    factory.return_value.__aexit__ = AsyncMock(return_value=False)
    return factory, db


class HabitGraceTests(unittest.IsolatedAsyncioTestCase):
    async def test_deadline_is_48_elapsed_hours_after_local_midnight(self):
        tehran = ZoneInfo('Asia/Tehran')
        self.assertEqual(habit_grace.missed_deadline(date(2026, 11, 14), tehran),
                         datetime(2026, 11, 16, 20, 30, tzinfo=timezone.utc))
        london = ZoneInfo('Europe/London')
        midnight_utc = datetime(2026, 10, 25, 0, 0, tzinfo=london).astimezone(timezone.utc)
        self.assertEqual(habit_grace.missed_deadline(date(2026, 10, 24), london),
                         midnight_utc + timedelta(hours=48))

    async def test_catchup_inserts_only_due_days_with_conflict_protection(self):
        habit = SimpleNamespace(id=7, user_id=42,
                                created_at=datetime(2026, 11, 13, tzinfo=timezone.utc))
        rows = MagicMock()
        rows.all.return_value = [(habit, 'Asia/Tehran')]
        factory, db = session_with_results(rows, MagicMock())
        now = datetime(2026, 11, 18, 12, tzinfo=timezone.utc)
        with patch.object(habit_grace, 'AsyncSessionLocal', factory):
            count = await habit_grace.mark_unanswered_days_missed(catch_up=True, now_utc=now)
        self.assertEqual(count, 3)
        statement = db.execute.call_args_list[1].args[0]
        sql = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn('ON CONFLICT (habit_id, log_date) DO NOTHING', sql)
        params = statement.compile(dialect=postgresql.dialect()).params
        days = {value for key, value in params.items() if key.startswith('log_date')}
        self.assertEqual(days, {date(2026, 11, 13), date(2026, 11, 14), date(2026, 11, 15)})
        db.commit.assert_awaited_once()

    async def test_yesterday_view_has_dated_actions_and_navigation(self):
        tz = ZoneInfo('Asia/Tehran')
        yesterday = datetime.now(tz).date() - timedelta(days=1)
        habit = SimpleNamespace(id=7, name='Read', kind=HabitKind.DO,
                                created_at=datetime.now(timezone.utc) - timedelta(days=5))
        habit_rows = MagicMock()
        habit_rows.scalars.return_value.all.return_value = [habit]
        log_rows = MagicMock()
        log_rows.scalars.return_value.all.return_value = []
        factory, _ = session_with_results(habit_rows, log_rows)
        with patch.object(_views, 'AsyncSessionLocal', factory), \
             patch.object(_views, 'get_user_tz', AsyncMock(return_value=tz)):
            text, keyboard = await _views.build_today_view(42, day=yesterday)
        callbacks = [button.callback_data for row in keyboard.inline_keyboard for button in row]
        self.assertIn(f'log:7:{yesterday:%Y%m%d}:done', callbacks)
        self.assertIn(f'log:7:{yesterday:%Y%m%d}:missed', callbacks)
        self.assertIn(f'day:{datetime.now(tz).date():%Y%m%d}', callbacks)
        self.assertIn('Read', text)

    async def test_today_numbers_match_habit_action_ids(self):
        tz = ZoneInfo('Asia/Tehran')
        day = datetime.now(tz).date()
        habits_today = [
            SimpleNamespace(id=7, name='Brushing my teeth', kind=HabitKind.DO,
                            created_at=datetime.now(timezone.utc) - timedelta(days=5)),
            SimpleNamespace(id=9, name='Avoid sugar', kind=HabitKind.DONT,
                            created_at=datetime.now(timezone.utc) - timedelta(days=5)),
        ]
        habit_rows = MagicMock()
        habit_rows.scalars.return_value.all.return_value = habits_today
        log_rows = MagicMock()
        log_rows.scalars.return_value.all.return_value = []
        factory, _ = session_with_results(habit_rows, log_rows)
        with patch.object(_views, 'AsyncSessionLocal', factory), \
             patch.object(_views, 'get_user_tz', AsyncMock(return_value=tz)):
            text, keyboard = await _views.build_today_view(42)

        self.assertIn('1. ⬜ <b>Brushing my teeth</b>', text)
        self.assertIn('2. ⬜ 🚫 <b>Avoid sugar</b>', text)
        self.assertEqual(
            [(button.text, button.callback_data) for row in keyboard.inline_keyboard[:2] for button in row],
            [
                ('1 - ✅ Done', f'log:7:{day:%Y%m%d}:done'),
                ('1 - ❌ Missed', f'log:7:{day:%Y%m%d}:missed'),
                ('2 - 🟢 Clean', f'log:9:{day:%Y%m%d}:done'),
                ('2 - 🔴 Failed', f'log:9:{day:%Y%m%d}:missed'),
            ],
        )

    async def test_checkin_upsert_can_correct_automatic_miss(self):
        tz = ZoneInfo('Asia/Tehran')
        yesterday = datetime.now(tz).date() - timedelta(days=1)
        habit = SimpleNamespace(id=7, user_id=42, is_active=True,
                                created_at=datetime.now(timezone.utc) - timedelta(days=5))
        result = MagicMock()
        result.scalar_one_or_none.return_value = habit
        factory, db = session_with_results(result, MagicMock())
        with patch.object(habits, 'AsyncSessionLocal', factory), \
             patch.object(habits, 'get_user_tz', AsyncMock(return_value=tz)), \
             patch.object(habits, 'cancel_later_habit_reminder', AsyncMock()):
            saved = await habits._save_checkin(42, 7, yesterday, LogStatus.DONE)
        self.assertTrue(saved)
        sql = str(db.execute.call_args_list[1].args[0].compile(dialect=postgresql.dialect()))
        self.assertIn('ON CONFLICT (habit_id, log_date) DO UPDATE', sql)
        db.commit.assert_awaited_once()

    async def test_dated_checkin_reopens_the_same_day(self):
        tz = ZoneInfo('Asia/Tehran')
        yesterday = datetime.now(tz).date() - timedelta(days=1)
        cb = SimpleNamespace(
            data=f'log:7:{yesterday:%Y%m%d}:done',
            from_user=SimpleNamespace(id=42),
            message=SimpleNamespace(edit_text=AsyncMock()),
            answer=AsyncMock(),
        )
        with patch.object(habits, 'get_user_tz', AsyncMock(return_value=tz)), \
             patch.object(habits, '_save_checkin', AsyncMock(return_value=True)) as save, \
             patch.object(habits, 'build_today_view', AsyncMock(return_value=('Yesterday', None))) as view:
            await habits.log_habit(cb)
        save.assert_awaited_once_with(42, 7, yesterday, LogStatus.DONE)
        view.assert_awaited_once_with(42, day=yesterday)

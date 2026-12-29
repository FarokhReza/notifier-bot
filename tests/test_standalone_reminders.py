import unittest
from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.exceptions import TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import SendMessage

from app.services import scheduler as service


class StandaloneReminderTests(unittest.IsolatedAsyncioTestCase):
    def reminder(self, **overrides):
        values = dict(id=12, user_id=42, habit_id=None, task_id=None,
                      message='Remember <this> & that', is_active=True,
                      time_of_day=time(9, 30), days_of_week='0,1,2,3,4', fire_at=None,
                      delivered_at=None, last_sent_on=None,
                      created_at=datetime(2026, 11, 16, tzinfo=timezone.utc))
        values.update(overrides)
        return SimpleNamespace(**values)

    def database(self, reminders=None, reminder=None, language='en'):
        result = MagicMock()
        result.scalars.return_value.all.return_value = reminders or []
        result.scalar_one_or_none.return_value = reminder
        timezone_result = MagicMock()
        timezone_result.scalar_one_or_none.return_value = 'UTC'
        language_result = MagicMock()
        language_result.scalar_one_or_none.return_value = language
        db = AsyncMock()
        db.execute.side_effect = lambda stmt: (
            timezone_result if 'users.timezone' in str(stmt) else
            language_result if 'users.language' in str(stmt) else result
        )
        factory = MagicMock()
        factory.return_value.__aenter__ = AsyncMock(return_value=db)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)
        return factory

    async def test_weekday_schedule_uses_local_wall_clock(self):
        rem = self.reminder()
        with patch.object(service, '_user_tz_name', AsyncMock(return_value='Asia/Tehran')), patch.object(service, 'scheduler') as scheduler:
            await service.schedule_standalone_reminder(rem)
        kwargs = scheduler.add_job.call_args.kwargs
        trigger = kwargs['trigger']
        friday = datetime(2026, 11, 13, 0, 0, tzinfo=timezone.utc)
        first = trigger.get_next_fire_time(None, friday)
        self.assertEqual((first.weekday(), first.hour, first.minute), (4, 9, 30))
        next_fire = trigger.get_next_fire_time(first, first)
        self.assertEqual(next_fire.weekday(), 0)
        self.assertEqual(str(trigger.timezone), 'Asia/Tehran')
        self.assertEqual(kwargs['id'], 'standalone_rem_12')

    async def test_delivery_is_plain_text_without_checkins(self):
        rem = self.reminder()
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminder=rem)), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(rem.id)
        self.assertEqual(send.call_args.args, (42, '🔔 Remember <this> & that'))
        self.assertIsNone(send.call_args.kwargs['parse_mode'])
        keyboard = send.call_args.kwargs['reply_markup']
        labels = {button.text for row in keyboard.keyboard for button in row}
        self.assertIn('🏠 Home', labels)
        self.assertIn('🔔 Reminders', labels)
        self.assertEqual(rem.last_sent_on, date(2026, 11, 17))

    async def test_deleted_or_inactive_reminder_is_not_sent(self):
        with patch.object(service, 'AsyncSessionLocal', self.database()), patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(12)
        send.assert_not_awaited()

    async def test_restart_restores_standalone_schedule(self):
        rem = self.reminder(message='habit_later:2026-11-11')
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), \
             patch.object(service, 'schedule_standalone_reminder', AsyncMock()) as schedule, \
             patch.object(service, '_schedule_today_catchup', AsyncMock(return_value=False)):
            await service.restore_schedules()
        schedule.assert_awaited_once_with(rem)

    async def test_reconciliation_restores_missing_jobs_without_replacing_existing_jobs(self):
        now = datetime(2026, 11, 17, 12, tzinfo=timezone.utc)
        missing = self.reminder(id=10, task_id=7, fire_at=now)
        existing = self.reminder(id=11, task_id=7, fire_at=now)
        factory = self.database(reminders=[missing, existing])
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service, 'scheduler') as scheduler, \
             patch.object(service, 'schedule_task_reminder') as schedule:
            scheduler.get_job.side_effect = [None, object()]
            await service.restore_schedules(missing_only=True)
        schedule.assert_called_once_with(10, 42, 7, now + service.timedelta(seconds=2))

    def followup(self):
        now = datetime(2026, 11, 17, 23, 55, tzinfo=timezone.utc)
        rem = self.reminder(habit_id=8, fire_at=now, message='habit_later:2026-11-17')
        habit = SimpleNamespace(id=8, name='Read', kind=service.HabitKind.DO)
        factory = self.database()
        db = factory.return_value.__aenter__.return_value
        db.get.return_value = SimpleNamespace(timezone='UTC', language='en')
        db.execute.side_effect = [MagicMock(scalar_one_or_none=MagicMock(return_value=value))
                                  for value in (rem, habit, None)]
        return now, rem, factory, db

    async def test_followup_stays_pending_until_send_succeeds(self):
        now, rem, factory, db = self.followup()
        error = TelegramNetworkError(SendMessage(chat_id=42, text='Read'), 'offline')
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, 'utcnow', return_value=now) as clock, \
             patch.object(service.bot, 'send_message', AsyncMock(side_effect=error)) as send, \
             patch.object(service, '_schedule_later_job') as schedule:
            results = list(db.execute.side_effect)
            db.execute.side_effect = results
            await service.fire_later_habit_reminder(rem.id)
            self.assertTrue(rem.is_active)
            self.assertIsNone(rem.delivered_at)
            self.assertEqual(rem.fire_at, now + service.LATER_RETRY_DELAY)
            db.commit.assert_awaited_once()
            schedule.assert_called_once_with(rem.id, rem.habit_id, now.date(), rem.fire_at)

            db.execute.side_effect = results
            clock.return_value = rem.fire_at
            send.side_effect = None
            await service.fire_later_habit_reminder(rem.id)
        self.assertFalse(rem.is_active)
        self.assertEqual(rem.delivered_at, rem.fire_at)

    async def test_followup_does_not_retry_past_midnight_or_on_forbidden_send(self):
        method = SendMessage(chat_id=42, text='Read')
        for error in (TelegramRetryAfter(method, 'rate limited', 600),
                      TelegramForbiddenError(method, 'blocked')):
            with self.subTest(error=type(error).__name__):
                now, rem, factory, db = self.followup()
                with patch.object(service, 'AsyncSessionLocal', factory), \
                     patch.object(service, 'utcnow', return_value=now), \
                     patch.object(service.bot, 'send_message', AsyncMock(side_effect=error)), \
                     patch.object(service, '_schedule_later_job') as schedule:
                    await service.fire_later_habit_reminder(rem.id)
                self.assertFalse(rem.is_active)
                self.assertIsNone(rem.delivered_at)
                schedule.assert_not_called()
                db.commit.assert_awaited_once()

    async def test_timezone_change_rebuilds_standalone_schedule(self):
        rem = self.reminder(message='habit_later:2026-11-11')
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), patch.object(service, '_user_tz_name', AsyncMock(return_value='Europe/London')), patch.object(service, 'scheduler') as scheduler, patch.object(service, 'schedule_standalone_reminder', AsyncMock()) as schedule, patch.object(service, '_schedule_today_catchup', AsyncMock(return_value=False)):
            await service.reschedule_user_reminders(42)
        self.assertEqual([call.args[0] for call in scheduler.remove_job.call_args_list],
                         ['standalone_rem_12', 'standalone_catchup_12'])
        schedule.assert_awaited_once_with(rem)

    async def test_multiple_task_reminders_have_independent_jobs(self):
        when = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        with patch.object(service, 'scheduler') as scheduler:
            service.schedule_task_reminder(10, 42, 7, when)
            service.schedule_task_reminder(11, 42, 7, when)
        jobs = scheduler.add_job.call_args_list
        self.assertEqual([job.kwargs['id'] for job in jobs], ['task_rem_10', 'task_rem_11'])
        self.assertEqual([job.kwargs['args'] for job in jobs], [[10], [11]])

    async def test_removed_task_reminder_is_not_delivered(self):
        with patch.object(service, 'AsyncSessionLocal', self.database()), patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_task_reminder(10)
        send.assert_not_awaited()

    async def test_restart_catches_up_overdue_task_once(self):
        past = datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc)
        rem = self.reminder(task_id=7, time_of_day=None, days_of_week=None, fire_at=past)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), \
             patch.object(service, 'utcnow', return_value=datetime(2026, 11, 17, 8, 0, tzinfo=timezone.utc)), \
             patch.object(service, 'schedule_task_reminder') as schedule:
            await service.restore_schedules()
        schedule.assert_called_once()
        args = schedule.call_args.args
        self.assertEqual(args[:3], (12, 42, 7))
        self.assertEqual(args[3], datetime(2026, 11, 17, 8, 0, 2, tzinfo=timezone.utc))

    async def test_restore_skips_already_delivered_task(self):
        past = datetime(2026, 11, 16, 8, 0, tzinfo=timezone.utc)
        rem = self.reminder(task_id=7, time_of_day=None, days_of_week=None,
                            fire_at=past, delivered_at=past)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), \
             patch.object(service, 'schedule_task_reminder') as schedule:
            await service.restore_schedules()
        schedule.assert_not_called()

    async def test_success_marks_task_reminder_delivered(self):
        rem = self.reminder(task_id=7, fire_at=datetime(2026, 11, 16, 8, tzinfo=timezone.utc))
        task = SimpleNamespace(id=7, user_id=42, title='Read 10 pages', status=service.TaskStatus.OPEN)
        first = MagicMock()
        first.scalar_one_or_none.return_value = rem
        second = MagicMock()
        second.scalar_one_or_none.return_value = task
        factory = self.database()
        db = factory.return_value.__aenter__.return_value
        language = MagicMock()
        language.scalar_one_or_none.return_value = 'en'
        db.execute.side_effect = [first, second, language]
        now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_task_reminder(12)
        send.assert_awaited_once()
        self.assertIn('Delayed task reminder', send.call_args.args[1])
        self.assertEqual(rem.delivered_at, now)
        self.assertFalse(rem.is_active)
        db.commit.assert_awaited_once()

    async def test_failed_send_stays_pending_and_retries(self):
        rem = self.reminder(task_id=7, fire_at=datetime(2026, 11, 16, 8, tzinfo=timezone.utc))
        task = SimpleNamespace(id=7, user_id=42, title='Read', status=service.TaskStatus.OPEN)
        first = MagicMock()
        first.scalar_one_or_none.return_value = rem
        second = MagicMock()
        second.scalar_one_or_none.return_value = task
        factory = self.database()
        db = factory.return_value.__aenter__.return_value
        language = MagicMock()
        language.scalar_one_or_none.return_value = 'en'
        db.execute.side_effect = [first, second, language]
        now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock(side_effect=RuntimeError('offline'))), \
             patch.object(service, 'schedule_task_reminder') as schedule:
            await service.fire_task_reminder(12)
        self.assertTrue(rem.is_active)
        self.assertIsNone(rem.delivered_at)
        db.commit.assert_not_awaited()
        self.assertEqual(schedule.call_args.args[3], now + service.timedelta(minutes=5))

    async def test_restart_catches_up_habit_and_standalone_only_once_today(self):
        habit = self.reminder(id=21, habit_id=8, message=None, time_of_day=time(9))
        text_rem = self.reminder(id=22)
        sent = self.reminder(id=23, last_sent_on=date(2026, 11, 17))
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[habit, text_rem, sent])), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service, 'scheduler') as scheduler:
            await service.restore_schedules()
        jobs = {call.kwargs['id']: call.kwargs for call in scheduler.add_job.call_args_list}
        self.assertIn('habit_catchup_21', jobs)
        self.assertEqual(jobs['habit_catchup_21']['args'], [21, 42, 8])
        self.assertIn('standalone_catchup_22', jobs)
        self.assertNotIn('standalone_catchup_23', jobs)

    async def test_restart_skips_future_time_and_other_weekday(self):
        future = self.reminder(id=24, time_of_day=time(11))
        other_day = self.reminder(id=25, days_of_week='4')
        just_created = self.reminder(
            id=27, created_at=datetime(2026, 11, 17, 9, 45, tzinfo=timezone.utc),
        )
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[future, other_day, just_created])), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service, 'scheduler') as scheduler:
            await service.restore_schedules()
        ids = [call.kwargs['id'] for call in scheduler.add_job.call_args_list]
        self.assertNotIn('standalone_catchup_24', ids)
        self.assertNotIn('standalone_catchup_25', ids)
        self.assertNotIn('standalone_catchup_27', ids)

    async def test_successful_habit_checkin_is_not_sent_twice(self):
        rem = self.reminder(id=26, habit_id=8, message=None, time_of_day=time(9))
        habit = SimpleNamespace(id=8, name='Read 10 pages', kind=service.HabitKind.DO)
        results = []
        for value in (rem, 'en', habit, None, rem):
            result = MagicMock()
            result.scalar_one_or_none.return_value = value
            results.append(result)
        factory = self.database()
        db = factory.return_value.__aenter__.return_value
        db.execute.side_effect = results
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_habit_reminder(26, 42, 8)
            await service.fire_habit_reminder(26, 42, 8)
        send.assert_awaited_once()
        self.assertEqual(rem.last_sent_on, date(2026, 11, 17))
        db.commit.assert_awaited_once()

    async def test_successful_standalone_is_not_sent_twice(self):
        rem = self.reminder()
        factory = self.database(reminder=rem)
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(rem.id)
            await service.fire_standalone_reminder(rem.id)
        send.assert_awaited_once()
        factory.return_value.__aenter__.return_value.commit.assert_awaited_once()

    async def test_persian_user_receives_persian_navigation(self):
        rem = self.reminder()
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', self.database(reminder=rem, language='fa')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(rem.id)
        keyboard = send.call_args.kwargs['reply_markup']
        labels = {button.text for row in keyboard.keyboard for button in row}
        self.assertIn('🏠 خانه', labels)

    async def test_failed_standalone_send_can_retry_today(self):
        rem = self.reminder()
        factory = self.database(reminder=rem)
        now = datetime(2026, 11, 17, 10, tzinfo=timezone.utc)
        with patch.object(service, 'AsyncSessionLocal', factory), \
             patch.object(service, '_user_tz_name', AsyncMock(return_value='UTC')), \
             patch.object(service, 'utcnow', return_value=now), \
             patch.object(service, 'scheduler') as scheduler, \
             patch.object(service.bot, 'send_message', AsyncMock(side_effect=RuntimeError('offline'))):
            await service.fire_standalone_reminder(rem.id)
        self.assertIsNone(rem.last_sent_on)
        factory.return_value.__aenter__.return_value.commit.assert_not_awaited()
        self.assertEqual(scheduler.add_job.call_args.kwargs['id'], 'standalone_retry_12')

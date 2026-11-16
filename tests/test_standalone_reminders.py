import unittest
from datetime import datetime, time, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.services import scheduler as service


class StandaloneReminderTests(unittest.IsolatedAsyncioTestCase):
    def reminder(self, **overrides):
        values = dict(id=12, user_id=42, habit_id=None, task_id=None,
                      message='Remember <this> & that', is_active=True,
                      time_of_day=time(9, 30), days_of_week='0,1,2,3,4', fire_at=None)
        values.update(overrides)
        return SimpleNamespace(**values)

    def database(self, reminders=None, reminder=None):
        result = MagicMock()
        result.scalars.return_value.all.return_value = reminders or []
        result.scalar_one_or_none.return_value = reminder
        db = AsyncMock()
        db.execute.return_value = result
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
        with patch.object(service, 'AsyncSessionLocal', self.database(reminder=rem)), patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(rem.id)
        self.assertEqual(send.call_args.args, (42, '🔔 Remember <this> & that'))
        self.assertIsNone(send.call_args.kwargs['parse_mode'])
        keyboard = send.call_args.kwargs['reply_markup']
        self.assertEqual(keyboard.keyboard[0][0].text, '🏠 Home')

    async def test_deleted_or_inactive_reminder_is_not_sent(self):
        with patch.object(service, 'AsyncSessionLocal', self.database()), patch.object(service.bot, 'send_message', AsyncMock()) as send:
            await service.fire_standalone_reminder(12)
        send.assert_not_awaited()

    async def test_restart_restores_standalone_schedule(self):
        rem = self.reminder(message='habit_later:2026-11-11')
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), patch.object(service, 'schedule_standalone_reminder', AsyncMock()) as schedule:
            await service.restore_schedules()
        schedule.assert_awaited_once_with(rem)

    async def test_timezone_change_rebuilds_standalone_schedule(self):
        rem = self.reminder(message='habit_later:2026-11-11')
        with patch.object(service, 'AsyncSessionLocal', self.database(reminders=[rem])), patch.object(service, '_user_tz_name', AsyncMock(return_value='Europe/London')), patch.object(service, 'scheduler') as scheduler, patch.object(service, 'schedule_standalone_reminder', AsyncMock()) as schedule:
            await service.reschedule_user_reminders(42)
        scheduler.remove_job.assert_called_once_with('standalone_rem_12')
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

import os
from pathlib import Path
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from app.handlers import backup as backup_handlers
from app.services import backup


class BackupTests(unittest.IsolatedAsyncioTestCase):
    async def test_admin_command_rejects_other_users_and_groups(self):
        with patch.object(backup_handlers, 'ADMIN_TELEGRAM_ID', 42), \
             patch.object(backup_handlers, 'create_and_send_backup', AsyncMock()) as create:
            for user_id, chat_type in ((43, 'private'), (42, 'group')):
                msg = SimpleNamespace(from_user=SimpleNamespace(id=user_id),
                                      chat=SimpleNamespace(type=chat_type), answer=AsyncMock())
                await backup_handlers.backup_now(msg)
                self.assertEqual(msg.answer.call_args.args[0], 'Not available.')
            create.assert_not_awaited()
            msg = SimpleNamespace(from_user=SimpleNamespace(id=42),
                                  chat=SimpleNamespace(type='private'), answer=AsyncMock())
            await backup_handlers.backup_now(msg)
            create.assert_awaited_once()

    async def test_database_password_is_only_in_child_environment(self):
        with patch.object(backup, 'DATABASE_URL',
                          'postgresql+asyncpg://backup_user:secret@localhost:5432/notifier'):
            env = backup._pg_environment()
        self.assertEqual(env['PGUSER'], 'backup_user')
        self.assertEqual(env['PGPASSWORD'], 'secret')
        self.assertEqual(env['PGDATABASE'], 'notifier')

    async def test_dump_is_private_and_uses_custom_format(self):
        async def fake_exec(*args, **kwargs):
            self.assertNotIn('secret', ' '.join(args))
            self.assertEqual(args[:2], ('pg_dump', '--format=custom'))
            kwargs['stdout'].write(b'PGDMPtest')
            kwargs['stdout'].flush()
            return SimpleNamespace(returncode=0, communicate=AsyncMock(return_value=(None, b'')))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'backup.dump'
            with patch.object(backup.asyncio, 'create_subprocess_exec', fake_exec), \
                 patch.object(backup, '_pg_environment', return_value={'PGPASSWORD': 'secret'}):
                await backup._write_dump(path)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    async def test_daily_schedule_uses_admin_timezone(self):
        with patch.object(backup, 'ADMIN_TELEGRAM_ID', 42), \
             patch.object(backup, 'BACKUP_TIME', '02:00'), \
             patch.object(backup, 'BACKUP_TIMEZONE', 'Asia/Tehran'), \
             patch.object(backup, 'scheduler') as scheduler:
            backup.schedule_daily_backup()
        kwargs = scheduler.add_job.call_args.kwargs
        self.assertEqual(kwargs['id'], 'daily_database_backup')
        self.assertEqual(str(kwargs['trigger'].timezone), 'Asia/Tehran')

    async def test_temp_archive_exists_during_send_then_is_removed(self):
        paths = []
        async def fake_dump(path):
            path.write_bytes(b'PGDMPtest')
            paths.append(path)
        async def fake_send(_chat_id, document, **_kwargs):
            self.assertTrue(Path(document.path).exists())
        with patch.object(backup, 'ADMIN_TELEGRAM_ID', 42), \
             patch.object(backup, '_write_dump', fake_dump), \
             patch.object(backup.bot, 'send_document', side_effect=fake_send) as send:
            self.assertTrue(await backup.create_and_send_backup())
        send.assert_awaited_once()
        self.assertFalse(paths[0].exists())

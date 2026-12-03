"""Windows registration, independent wake handles and Qt tray lifecycle without desktop side effects."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from . import desktop_system as desktop


class DesktopSystemTests(unittest.TestCase):
    def test_startup_readback_and_explicit_windows_veto(self):
        system = desktop.DesktopSystem()
        from contextlib import nullcontext
        entries = {}
        reg = SimpleNamespace(HKEY_CURRENT_USER=1, KEY_SET_VALUE=2, REG_SZ=1,
                              CreateKeyEx=lambda *args: nullcontext(1),
                              OpenKey=lambda *args: nullcontext(1),
                              SetValueEx=lambda _, name, reserved, kind, value: entries.update({desktop._RUN_KEY: value}),
                              DeleteValue=lambda _, name: entries.pop(desktop._RUN_KEY))
        exe = Path('C:/Program Files/Revon/Revon.exe')
        with (patch.object(desktop.sys, 'platform', 'win32'), patch.dict('sys.modules', winreg=reg),
              patch.object(desktop, '_installed_executable', return_value=exe),
              patch.object(desktop, '_read_value', side_effect=lambda hive, key, name: entries.get(key))):
            self.assertFalse(system.startup_enabled())
            system.set_startup(True)
            self.assertEqual(entries[desktop._RUN_KEY], f'"{exe}" --minimized')
            self.assertTrue(system.startup_enabled())
            entries[desktop._APPROVED_KEY] = bytes([3] + [0] * 11)
            self.assertFalse(system.startup_enabled())
            with self.assertRaises(OSError):
                system.set_startup(True)
            self.assertEqual(entries[desktop._APPROVED_KEY][0], 3)
            system.set_startup(False)
            self.assertNotIn(desktop._RUN_KEY, entries)

    def test_interpreter_and_script_arguments_are_not_registered(self):
        reg = SimpleNamespace(HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2)
        with (patch.dict('sys.modules', winreg=reg), patch.object(desktop, '_read_value', return_value=None),
              patch.dict(desktop.os.environ, {'LOCALAPPDATA': ''}), patch.object(desktop.sys, 'frozen', True, create=True),
              patch.object(desktop.sys, 'executable', 'C:/qa/Revon.exe'),
              patch.object(desktop.sys, 'argv', ['qa.py'])):
            self.assertEqual(desktop._startup_command(), '')

    def test_wake_rollback_and_idempotent_release(self):
        wake = desktop._WakeRequest.__new__(desktop._WakeRequest)
        wake.handle = None
        wake._create = MagicMock(return_value=17)
        wake._set = MagicMock(side_effect=[True, False, True, True])
        wake._clear = MagicMock()
        wake._close = MagicMock()
        self.assertFalse(wake.acquire())
        wake._clear.assert_called_once_with(17, wake.SYSTEM)
        wake._close.assert_called_once_with(17)
        self.assertTrue(wake.acquire())
        self.assertTrue(wake.acquire())
        self.assertEqual(wake._create.call_count, 2)
        wake.release()
        wake.release()
        self.assertEqual(wake._close.call_count, 2)
        self.assertIsNone(wake.handle)

    def test_notifications_clear_and_release_on_shutdown(self):
        system = desktop.DesktopSystem()
        with (patch.object(system, 'notifications_available', return_value=True),
              patch.object(desktop, 'QSystemTrayIcon') as tray, patch.object(desktop, 'QGuiApplication') as app):
            app.windowIcon.return_value.isNull.return_value = False
            self.assertTrue(system.notify('Revon', '任务已完成'))
            self.assertTrue(system.notify('Revon', '任务失败', failed=True))
            self.assertEqual(tray.call_count, 1)
            tray.return_value.showMessage.assert_called_with('Revon', '任务失败', tray.MessageIcon.Warning)
            system.clear_notifications()
            tray.return_value.hide.assert_called_once()
            system._wake = MagicMock()
            system.shutdown()
            system._wake.release.assert_called_once()
        self.assertFalse(system.notifications_available())
        self.assertFalse(system.set_awake(True))

    def test_smoke_and_unsupported_platforms_make_no_system_changes(self):
        system = desktop.DesktopSystem(enabled=False)
        with patch.object(desktop, '_startup_command') as resolve:
            self.assertFalse(system.startup_available())
            self.assertFalse(system.startup_enabled())
            self.assertFalse(system.notify('Revon', '测试'))
            self.assertFalse(system.set_awake(True))
            with self.assertRaises(OSError):
                system.set_startup(True)
            resolve.assert_not_called()
        with patch.object(desktop.sys, 'platform', 'linux'):
            system = desktop.DesktopSystem()
            self.assertFalse(system.wake_available())
            self.assertFalse(system.startup_available())
            self.assertFalse(system.set_awake(True))

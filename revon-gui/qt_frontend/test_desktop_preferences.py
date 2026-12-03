"""Desktop preferences affect presentation and OS integration independently of execution."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from ._test_app import APP
from .controller import glyph_source
from .desktop_preferences import DesktopPreferences
from .test_backend import until
from .workbench import WorkbenchController


class DesktopPreferencesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.os = Mock()
        self.os.startup_enabled.return_value = False
        self.os.set_awake.return_value = True
        self.prefs = DesktopPreferences(self.home, system=self.os)
        self.addCleanup(self.prefs.shutdown)

    def test_defaults_and_updates_from_another_window(self):
        second = DesktopPreferences(self.home, system=self.os)
        self.addCleanup(second.shutdown)
        self.assertTrue(second.attachPastedPaths and second.showToolCalls)
        self.assertFalse(second.continueUnanswered or second.keepAwake or second.notifications)
        self.prefs.setOption('attachPastedPaths', False)
        second.setOption('showToolCalls', False)
        until(lambda: not self.prefs.showToolCalls and not second.attachPastedPaths)
        third = DesktopPreferences(self.home, system=self.os)
        self.addCleanup(third.shutdown)
        self.assertFalse(third.attachPastedPaths or third.showToolCalls)
        self.assertFalse(third.startAtLogin)
        self.os.set_startup.assert_not_called()

    def test_os_preferences_report_actual_startup_and_release_resources(self):
        self.os.set_startup.side_effect = OSError("Windows policy")
        self.prefs.setOption('startAtLogin', True)
        self.assertFalse(self.prefs.startAtLogin)
        self.assertEqual(self.prefs.error, "Windows policy")
        self.prefs.update_wake(True)
        self.os.set_awake.assert_not_called()
        self.prefs.setOption('keepAwake', True)
        self.prefs.update_wake(True)
        self.prefs.update_wake(True)
        self.os.set_awake.assert_called_once_with(True)
        self.prefs.update_wake(False)
        self.os.set_awake.assert_called_with(False)
        self.prefs.notify_result('Work', True)
        self.os.notify.assert_not_called()
        self.prefs.setOption('notifications', True)
        self.prefs.notify_result('Work', True)
        self.os.notify.assert_called_once()
        self.prefs.setOption('notifications', False)
        self.os.clear_notifications.assert_called_once()

    def test_shutdown_removes_the_profile_watch_and_releases_wake_once(self):
        watcher = self.prefs._watch
        self.prefs.setOption('keepAwake', True)
        self.prefs.update_wake(True)
        self.prefs.shutdown()
        self.assertEqual(watcher.directories(), [])
        self.prefs.shutdown()
        self.prefs.update_wake(True)
        self.assertEqual([call.args for call in self.os.set_awake.call_args_list], [(True,), (False,)])

    def test_code_receipts_stay_with_the_task_and_survive_hiding_details(self):
        bench = WorkbenchController(self.home, demo=True)
        self.addCleanup(bench.shutdown)
        def message(role, body):
            bench._receive({'event': 'coding_message', 'message': {'role': role, 'body': body, 'stamp': '10:00'}})
        def receipt(outcome):
            bench._receive({'event': 'coding_receipt', 'receipt': {'id': 'a1', 'name': 'read_file',
                            'outcome': outcome, 'detail': 'sample'}})
        message('user', 'Inspect file')
        receipt('执行中')
        bench.desktopPrefs.setOption('showToolCalls', False)
        receipt('已完成')
        message('assistant', 'Done.')
        message('user', 'Second task')
        message('assistant', 'No tool needed.')
        rows = bench.codingMessages.rows
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1]['textContent'], 'Done.')
        self.assertEqual([r['outcome'] for r in rows[1]['toolReceipts']], ['已完成'])
        self.assertNotIn('toolReceipts', rows[3])

    def test_desktop_glyphs_resolve_without_falling_back_to_info(self):
        import base64
        for name in ('power', 'workflow', 'clipboard-paste', 'bell', 'message-circle-question', 'coffee',
                     'book-open-check', 'briefcase-business', 'network', 'library-big', 'cable', 'cpu', 'mouse-pointer-2'):
            with self.subTest(name=name):
                uri = glyph_source(name, '#ffffff')
                svg = base64.b64decode(uri.split(',', 1)[1]).decode()
                self.assertIn('lucide-' + name, svg)
                self.assertIn('#ffffff', svg)

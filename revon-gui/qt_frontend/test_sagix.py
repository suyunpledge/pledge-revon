"""Local-only smoke tests for the retained Sagix child and the turn boundary."""
import ctypes
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QProcess
from PySide6.QtTest import QTest

from .sagix import SagixPanel, SagixTurn
from . import test_workbench as gui

EXE = Path(os.environ.get("REVON_TEST_SAGIX", Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Sagix/Sagix.exe"))


class TurnTests(unittest.TestCase):
    def setUp(self):
        self.panel = Mock(blocked=threading.Event(), lease=threading.Lock(), generation=0)

    def test_busy_cancel_and_revoke_do_not_start_or_share(self):
        first = SagixTurn(self.panel)
        cancel = threading.Event()
        self.panel.lease.acquire()
        first.generation = 0
        other = SagixTurn(self.panel)
        self.assertEqual(other.call('browser_connect', {}, cancel)['error'], 'sagix_busy')
        self.panel.generation += 1
        self.assertEqual(first.call('browser_click', {}, cancel)['error'], 'sagix_access_revoked')
        self.assertFalse(self.panel.lease.locked())
        cancel.set()
        self.assertEqual(other.call('browser_connect', {}, cancel)['error'], 'sagix_cancelled')
        self.panel.reveal.emit.assert_not_called()

    def test_loading_stops_and_unknown_is_never_replayed(self):
        turn = SagixTurn(self.panel)
        turn.socket = Mock()
        turn.LOAD_TIMEOUT = 0
        turn.exchange = Mock(return_value=dict(ok=False, error='page_loading', meta=dict(execution_state='not_started')))
        self.assertEqual(turn.call('browser_click', {}, threading.Event())['error'], 'page_loading')
        turn.exchange.assert_called_once()
        turn.exchange = Mock(side_effect=OSError)
        self.assertEqual(turn.call('browser_click', {}, threading.Event())['meta']['execution_state'], 'unknown')
        turn.exchange.assert_called_once()
        self.assertIsNone(turn.socket)

    def test_only_resume_non_dispatched_operations(self):
        turn = SagixTurn(self.panel)
        turn.socket = object()
        pending = {"ok": False, "error": "user_in_control", "meta": {"execution_state": "not_started"}}
        responses = [pending, dict(authorized=True, paused=True), dict(authorized=True, paused=False),
                     dict(ok=True), dict(pending, meta=dict(execution_state="unknown"))]
        calls = []
        def exchange(name, args, _):
            calls.append((name, args))
            return responses.pop(0)
        turn.exchange = exchange
        cancel = threading.Event()
        args = dict(page_id="tab-2", observation_id="one", ref="c1")
        self.assertTrue(turn.call("browser_click", args, cancel)["ok"])
        self.assertEqual(calls[0], calls[3])
        self.assertEqual(turn.call("browser_click", args, cancel)["meta"]["execution_state"], "unknown")
        self.assertEqual(len(calls), 5)

    def test_waiting_for_handoff_expires_without_clicking_again(self):
        turn = SagixTurn(self.panel)
        turn.socket = Mock()
        turn.PAUSE_TIMEOUT = 0
        turn.exchange = Mock(return_value=dict(ok=False, error='user_in_control', meta=dict(execution_state='not_started')))
        result = turn.call('browser_click', {}, threading.Event())
        self.assertEqual(result['error'], 'sagix_paused_expired')
        self.assertEqual(result['meta']['execution_state'], 'not_started')
        turn.exchange.assert_called_once()
        self.assertIsNone(turn.socket)


@unittest.skipUnless(sys.platform == "win32" and EXE.with_name("sagix-tools.json").is_file(), "Sagix 1.4 required")
class NativePanelTests(unittest.TestCase):
    def test_native_child_pair_cancel_resize_and_shutdown(self):
        original = SagixPanel.__init__
        def use_test_browser(panel, host):
            with patch.object(host, 'demo', False):
                original(panel, host, EXE)
        case = gui.WorkbenchTests()
        with patch('qt_frontend.sagix.SagixPanel.__init__', use_test_browser):
            case.setUp()
        self.addCleanup(case.tearDown)
        work = case.workbench
        panel = work.sagix
        self.assertTrue(panel.enabled)
        self.assertEqual(panel.tools(), {})
        work.setPermission('manual')
        self.assertIn("keystone_browser_click", panel.tools())
        cancel = threading.Event()
        results = []
        def request():
            try:
                results.append(panel.call('browser_connect', {}, cancel))
            finally:
                panel.end_turn()
        thread = threading.Thread(target=request, daemon=True)
        with patch.dict(os.environ, LOCALAPPDATA=case.temp.name):
            thread.start()
            try:
                gui.until(lambda: panel.failed or bool(panel.pairCode), timeout=22)
                self.assertFalse(panel.failed, panel._diagnostics[-900:])
                QTest.qWait(600)
                child = int(panel.surface.winId())
                self.assertTrue(ctypes.windll.user32.IsChild(int(case.window.winId()), child))
                gui.until(lambda: ctypes.windll.user32.IsWindowVisible(child))
                narrow = panel.surface.width()
                work.toggleBrowserWidth()
                gui.until(lambda: panel.surface.width() > narrow)
                work._pending.append(dict(id='sample', title='Check', detail='{}', source='local'))
                work.changed.emit()
                gui.until(lambda: not work.browserExpanded and panel.surface.width() == narrow)
                work.resolveApproval('sample', False)
                work.showSideTool('office')
                gui.until(lambda: not ctypes.windll.user32.IsWindowVisible(child))
                work.showSideTool('browser')
                gui.until(lambda: ctypes.windll.user32.IsWindowVisible(child))
                self.assertEqual(child, int(panel.surface.winId()))
            finally:
                cancel.set()
                thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertFalse(results[0]['ok'])
        gui.until(lambda: not panel.pairCode)
        work.shutdown()
        self.assertEqual(panel.process.state(), QProcess.NotRunning)
        self.assertEqual(panel.process.exitCode(), 0, panel._diagnostics[-900:])

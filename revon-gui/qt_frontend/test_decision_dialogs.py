import tempfile
import threading
import time
import unittest
from pathlib import Path

from PySide6.QtCore import QObject

from config_model import load_user_layer, save_user_layer
from ._test_app import APP
from .decision_dialogs import DecisionDialogs


class Host(QObject):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send(self, message):
        self.sent.append(message)


class DecisionDialogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.host = Host()
        self.dialogs = DecisionDialogs(self.home, self.host)
        self.addCleanup(self.dialogs.shutdown)

    def until(self, predicate):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            APP.processEvents()
            if predicate():
                return
            time.sleep(.005)
        self.fail("timed out waiting for decision")

    def test_persist_and_repair_without_enabling_or_replacing_planner(self):
        self.assertEqual(self.dialogs.mode, 'auto')
        rows = [{'id': 'planning', 'disabled': True, 'config': {'model': ['one', 'two'], 'decisionMode': 'bad'}}]
        save_user_layer(self.home, rows)
        self.dialogs.refresh()
        self.assertEqual(self.dialogs.mode, '')
        self.assertTrue(self.dialogs.error)
        self.assertTrue(self.dialogs.setMode('user'))
        reopened = DecisionDialogs(self.home, self.host)
        self.assertEqual(reopened.mode, 'user')
        rows[0]['config']['decisionMode'] = 'user'
        self.assertEqual(load_user_layer(self.home), rows)

    def test_cancel_response_and_shutdown_are_bound_to_independent_workers(self):
        results = {}
        stop = threading.Event()
        def ask(question, cancel=None):
            results[question] = self.dialogs.ask(question, [], cancel, context='Work')
        def start(question, cancel=None):
            threading.Thread(target=ask, args=(question, cancel), daemon=True).start()
        start('one', stop)
        self.until(lambda: self.dialogs.count == 1)
        first = self.dialogs.current['id']
        start('two')
        self.until(lambda: self.dialogs.count == 2)
        stop.set()
        self.until(lambda: self.dialogs.current.get('question') == 'two')
        self.dialogs.answer(first, 'late')
        self.dialogs.answer(self.dialogs.current['id'], 'x' * 4001)
        self.assertEqual(self.dialogs.count, 1)
        self.dialogs.answer(self.dialogs.current['id'], ' blue ')
        self.until(lambda: results == {'one': None, 'two': 'blue'})
        start('three')
        self.until(lambda: self.dialogs.count == 1)
        self.dialogs.shutdown()
        self.until(lambda: 'three' in results)
        self.assertIsNone(results['three'])
        self.assertIsNone(self.dialogs.ask('closed', []))

    def test_remote_disconnect_and_late_answers_do_not_reach_another_task(self):
        for name in ('a', 'b'):
            self.dialogs.from_host({'id': name, 'question': name})
        self.dialogs.finish_host('a')
        self.dialogs.answer('host:a', 'stale')
        self.dialogs.cancel(self.dialogs.current['id'])
        self.assertEqual(self.host.sent, [{'command': 'decision_answer', 'id': 'b', 'answer': None}])
        self.dialogs.from_host({'id': 'c', 'question': 'third'})
        self.dialogs.clear_host()
        self.assertEqual(self.dialogs.count, 0)
        self.assertEqual(len(self.host.sent), 1)

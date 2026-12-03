"""Durability and isolation at the Qt composer's navigation boundaries."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PySide6.QtTest import QTest

from ._test_app import APP
from .controller import ChatController
from .store import SessionStore
from .test_backend import Gateway, until
from revon_client import ChatMessage, ModelStreamInterrupted


def write_checkpoint(*, state='completed', call_id='w1'):
    call = {'id': 'w1', 'type': 'function', 'function': {'name': 'keystone_write_file',
            'arguments': json.dumps({'path': 'decision.txt', 'content': 'chosen'})}}
    result = {'ok': state == 'completed', 'content': 'chosen', 'meta': {'authorization': 'allow',
              'action_id': 'one-write', 'request_digest': 'original-request', 'execution_state': state}}
    return [ChatMessage('assistant', '', tool_calls=[call]),
            ChatMessage('tool', json.dumps(result), tool_call_id=call_id)]


class SessionPersistenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        self.store = SessionStore(home)
        for sid in ('alpha', 'beta'):
            self.store.save_session({'id': sid, 'title': sid, 'updated': 1,
                                     'messages': [{'role': 'user', 'content': 'initial'}]})
        self.chat = ChatController(home)
        self.addCleanup(APP.processEvents)
        self.addCleanup(self.chat.deleteLater)
        self.addCleanup(self.chat.shutdown)
        self.chat.selectSession('alpha')

    def connect(self):
        class LocalGateway(Gateway):
            requests, fail, usage = [], False, None

        server = ThreadingHTTPServer(('127.0.0.1', 0), LocalGateway)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.chat.setGateway(f'http://127.0.0.1:{server.server_port}')
        until(lambda: self.chat.connected)
        return LocalGateway

    def test_exhausted_model_stream_reopens_as_incomplete_and_resumes_the_original_turn(self):
        from . import conversation
        gateway = self.connect()
        self.chat.newSession()
        sid = self.chat.sessionId
        def interrupted(_client, messages, *, checkpoint, **kwargs):
            question = {'id': 'q1', 'type': 'function', 'function': {'name':'ask_question', 'arguments':'{}'}}
            answer = {'ok': True, 'content':'chosen', 'meta': {'source':'planning_model', 'execution_state':'completed'}}
            checkpoint(messages + [ChatMessage('assistant', '', tool_calls=[question]),
                                   ChatMessage('tool', json.dumps(answer), tool_call_id='q1', decision_state='answered')]
                       + write_checkpoint())
            raise ModelStreamInterrupted('read timeout')
        with patch.object(conversation, 'run', interrupted):
            self.chat.draft = 'make one decision and write once'
            self.chat.send()
            until(lambda: not self.chat.busy)
        self.assertEqual(self.chat.messages.rows[-1]['state'], 'error')
        self.assertTrue(self.chat.messages.rows[-1]['continuable'])
        self.assertEqual(self.store.load_session(sid)['runErrorKind'], 'checkpoint_interrupted')
        self.chat.newSession()
        self.chat.selectSession(sid)
        self.assertEqual(self.chat.messages.rows[-1]['state'], 'error')
        self.assertTrue(self.chat.messages.rows[-1]['continuable'])
        self.assertFalse(self.chat.busy)
        self.assertEqual(gateway.requests, [])
        self.chat.continueWork()
        until(lambda: not self.chat.busy)
        self.assertEqual(self.chat.sessionId, sid)
        self.assertEqual(self.chat.messages.rows[-1]['state'], 'complete')
        self.assertEqual(len(gateway.requests), 1)
        wire = gateway.requests[0]['messages']
        self.assertEqual([m['tool_call_id'] for m in wire if m['role']=='tool'], ['q1', 'w1'])
        saved = self.store.load_session(sid)
        self.assertNotIn('runError', saved)
        self.assertEqual([m['role'] for m in saved['messages']],
                         ['user', 'assistant', 'tool', 'assistant', 'tool', 'assistant'])
        self.assertFalse(saved['messages'][0].get('interrupted', False))

    def test_imported_interruption_requires_complete_matching_receipts(self):
        msg = '流式连接提前结束，回复尚未完成；请重试。'
        for label, tail, error, resumable in (
                ('legacy', write_checkpoint(), msg, True),
                ('denied', write_checkpoint(), 'permission denied', False),
                ('ordinary', write_checkpoint(), msg, False),
                ('unknown', write_checkpoint(state='unknown'), msg, False),
                ('mismatch', write_checkpoint(call_id='unrelated'), msg, False),
                ('finished', write_checkpoint()+[ChatMessage('assistant','done')], '', False)):
            with self.subTest(label=label):
                row = {'id': label, 'title': label, 'updated': 1,
                       'messages': [m.to_session_dict() for m in [ChatMessage('user','write')]+tail]}
                if error:
                    row['runError'] = error
                if label == 'ordinary':
                    row['runErrorKind'] = 'failed'
                self.store.save_session(row)
                self.chat.selectSession(label)
                self.assertEqual(bool(self.chat.messages.rows[-1].get('continuable')), resumable)
                self.assertEqual(self.chat.messages.rows[-1]['state'], 'error' if error else 'complete')
                self.assertFalse(self.chat.busy)
                if error and not resumable:
                    self.chat.continueWork()
                    self.assertEqual(self.store.load_session(label), row)

    def test_browsing_preserves_another_windows_newer_snapshot_and_draft(self):
        newer = self.store.load_session('alpha')
        newer['messages'].append({'role': 'assistant', 'content': 'other window'})
        newer['updated'] = 7
        self.store.save_session(newer)
        self.store.save_draft('alpha', 'other draft')
        with patch.object(self.chat.store, 'save_session', wraps=self.chat.store.save_session) as save:
            self.chat.selectSession('beta')
            self.chat.newSession()
            self.chat.shutdown()
            save.assert_not_called()
        self.assertEqual(self.store.load_session('alpha'), newer)
        self.assertEqual(self.store.draft('alpha'), 'other draft')

    def test_switch_flushes_only_the_edited_draft_and_cancels_its_timer(self):
        self.chat.draft = 'alpha draft'
        with patch.object(self.chat.store, 'save_draft', wraps=self.chat.store.save_draft) as save:
            self.chat.selectSession('beta')
            self.store.save_draft('beta', 'newer beta draft')
            QTest.qWait(750)
            self.chat.shutdown()
            save.assert_called_once_with('alpha', 'alpha draft')
        self.assertEqual(self.store.draft('beta'), 'newer beta draft')

    def test_failed_saves_keep_current_session_and_retry_before_leaving(self):
        self.chat.draft = 'recover me'
        with patch.object(self.chat.store, 'save_draft', side_effect=OSError()):
            self.chat.newSession()
        self.assertEqual(self.chat.sessionId, 'alpha')
        self.assertEqual(self.chat.draft, 'recover me')
        with patch.object(self.chat.store, 'save_session', side_effect=OSError()):
            self.chat.renameSession('pending title')
            self.chat.selectSession('beta')
        self.assertEqual(self.chat.sessionId, 'alpha')
        self.chat.selectSession('beta')
        self.assertEqual(self.chat.sessionId, 'beta')
        self.assertEqual(self.store.draft('alpha'), 'recover me')
        self.assertEqual(self.store.load_session('alpha')['title'], 'pending title')

    def test_continuing_preserves_already_autosaved_draft_on_disk(self):
        self.connect()
        self.chat.draft = 'private unsent draft'
        until(lambda: self.store.draft('alpha') == 'private unsent draft')
        with patch.object(self.chat.store, 'save_draft', wraps=self.chat.store.save_draft) as save:
            self.chat.continueWork()
            until(lambda: not self.chat.busy)
            save.assert_not_called()
        self.assertEqual(self.chat.draft, 'private unsent draft')
        self.assertEqual(self.store.draft('alpha'), self.chat.draft)
        texts = [m['content'] for m in self.store.load_session('alpha')['messages']]
        self.assertIn('继续完成剩余工作', texts)
        self.assertEqual(texts[-1], '真实流式 reply 123')
        self.assertNotIn(self.chat.draft, texts)

    def test_shutting_down_saves_uncheckpointed_background_usage_in_its_own_session(self):
        from revon_client import CompletionResult
        from . import conversation

        self.connect()
        released, reported = threading.Event(), threading.Event()
        workers = []

        def run(_client, _messages, *, on_usage, cancel, **_):
            workers.append(threading.current_thread())
            if released.wait(4):
                on_usage({'prompt_tokens': 37, 'completion_tokens': 4})
                reported.set()
            cancel.wait(4)
            return CompletionResult('')

        with patch.object(conversation, 'run', run):
            self.chat.draft = 'test task'
            self.chat.send()
            until(lambda: bool(workers))
            try:
                with patch.object(self.chat.store, 'save_session', wraps=self.chat.store.save_session) as save:
                    self.chat.selectSession('beta')
                    self.assertEqual(save.call_count, 1)
                released.set()
                self.assertTrue(reported.wait(3))
                until(lambda: bool(self.chat._runs['alpha']._history[-1].turn_usage))
                self.chat.draft = 'beta draft'
                self.chat.shutdown()
            finally:
                released.set()
                self.chat.shutdown()
                workers[0].join(4)
        self.assertTrue(self.store.load_session('alpha')['messages'][-1]['turn_usage'])
        self.assertEqual(self.store.draft('beta'), 'beta draft')
        self.assertNotIn('turn_usage', self.store.load_session('beta')['messages'][-1])

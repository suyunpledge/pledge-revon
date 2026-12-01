"""Real local gateway/file IO; only the model stream is substituted."""
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from revon.change_review import ChangeReviewStore
from revon.gateway import GatewayConfig, serve
from revon.policy import Policy, Mode
from revon.tools import build_builtin_registry
from revon_client import RevonGatewayClient, CompletionResult, GatewayError, GenerationCancelled
from .controller import ChatController
from .permissions import authorize

from ._test_app import APP


def until(predicate):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        APP.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError('timed out')


class ReplyChangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.ws, self.home = root / 'work', root / 'home'
        self.ws.mkdir()
        (self.ws / 'sample.py').write_bytes(b'# user draft\r\nvalue = 1\r\n')
        self.cfg = GatewayConfig(upstream='http://127.0.0.1:1', port=0, home=self.home,
            workspace=str(self.ws), registry=build_builtin_registry(),
            policy=Policy(mode=Mode.ACCEPT_EDITS, workspace=self.ws, non_interactive=True))
        self.server = serve(self.cfg)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = 'http://127.0.0.1:' + str(self.server.server_address[1])
        self.controller = ChatController(self.home)
        self.controller._gateway = self.endpoint
        self.controller._connected = True
        self.controller.tool_authorizer = lambda: lambda name, args, cancel: authorize(
            'sandbox', self.ws, name, args, lambda *_: False, cancel)

    def tearDown(self):
        self.controller.shutdown()
        self.server.shutdown()
        self.server.server_close()
        self.cfg.close_runtime()
        self.temp.cleanup()

    def generate(self, ending='success', tool='write_file'):
        client = RevonGatewayClient(self.endpoint)
        # Use the real advertised wire name so this also covers the desktop
        # policy boundary, rather than bypassing it with a canonical test name.
        tool_name = next(t['function']['name'] for t in client.list_tools()
                         if t['function']['name'] == 'keystone_' + tool)
        args = {'path': 'sample.py'}
        if tool == 'write_file':
            args['content'] = 'value = 2\n'
        turns = []
        def stream(*_, **kwargs):
            if not turns:
                turns.append(1)
                return CompletionResult('', tool_calls=[{'id': 'edit-1', 'type': 'function',
                    'function': {'name': tool_name, 'arguments': json.dumps(args)}}])
            if ending == 'failure':
                raise GatewayError('model unavailable after write')
            if ending == 'cancel':
                raise GenerationCancelled('stopped after write')
            return CompletionResult('已更新代码。')
        client.stream_chat = stream
        self.controller._client = client
        self.controller.draft = 'update sample'
        self.controller.send()
        until(lambda: not self.controller.busy)
        self.assertFalse(self.controller.changeReview.error, self.controller.changeReview.error)
        return self.controller.messages.rows[-1]['changeKey']

    def test_rejected_edits_allow_the_batch_and_model_to_continue(self):
        a, b = self.ws / 'a.txt', self.ws / 'b.txt'
        a.write_text('第一行：你好\n重复行\n重复行\n', encoding='utf8')
        b.write_bytes(b'alpha\r\nbeta\r\n')

        def call(identity, tool, **args):
            return {'id': identity, 'type': 'function',
                    'function': {'name': 'keystone_' + tool, 'arguments': json.dumps(args)}}

        rounds = iter([
            CompletionResult('', tool_calls=[
                call('ambiguous', 'edit_file', path='a.txt', old='重复行', new='不应写入'),
                call('unique', 'edit_file', path='a.txt', old='第一行：你好', new='第一行：您好')]),
            CompletionResult('', tool_calls=[
                call('range', 'edit_file', path='a.txt', start_line=2, end_line=3, new='第二行\n第三行'),
                call('missing', 'apply_patch', patches=[
                    {'path': 'b.txt', 'old': 'alpha', 'new': 'ALPHA'},
                    {'path': 'a.txt', 'old': '这段文字不存在', 'new': 'x'}])]),
            CompletionResult('实测完成。')])
        client = RevonGatewayClient(self.endpoint)
        client.stream_chat = lambda *args, **kwargs: next(rounds)
        self.controller._client = client
        self.controller.draft = '测试文件编辑'
        self.controller.send()
        until(lambda: not self.controller.busy)
        self.assertEqual(self.controller.error, '')
        self.assertEqual(self.controller._history[-1].content, '实测完成。')
        receipts = {m.tool_call_id: json.loads(m.content) for m in self.controller._history if m.role == 'tool'}
        self.assertTrue(receipts['unique']['ok'])
        self.assertTrue(receipts['range']['ok'])
        for identity in ('ambiguous', 'missing'):
            self.assertFalse(receipts[identity]['ok'])
            self.assertEqual(receipts[identity]['meta']['execution_state'], 'not_started')
        self.assertEqual(a.read_text(encoding='utf8'), '第一行：您好\n第二行\n第三行\n')
        self.assertEqual(b.read_bytes(), b'alpha\r\nbeta\r\n')

    def test_reply_card_reload_diff_and_revert(self):
        key = self.generate()
        card = self.controller.messages.rows[-1]['changeInfo']
        self.assertEqual(card['count'], 1)
        self.assertEqual((card['added'], card['removed']), (1, 2))
        self.assertTrue(card['canRevert'])
        sid = self.controller.sessionId
        self.controller.newSession()
        self.controller.selectSession(sid)
        self.assertEqual(self.controller.messages.rows[-1]['changeKey'], key)
        self.controller.changeReview.open(key)
        until(lambda: not self.controller.busy)
        self.assertIn('-# user draft', self.controller.changeReview.data['files'][0]['diff'])
        self.controller.changeReview.revert()
        until(lambda: not self.controller.busy)
        self.assertFalse(self.controller.changeReview.error)
        self.assertEqual((self.ws / 'sample.py').read_bytes(), b'# user draft\r\nvalue = 1\r\n')
        self.assertTrue(self.controller.messages.rows[-1]['changeInfo']['restored'])
        self.assertIn('sample.py', self.controller.changeReview.notice())
        self.controller.newSession()
        self.controller.selectSession(sid)
        self.assertTrue(self.controller.messages.rows[-1]['changeInfo']['restored'])

    def test_reattaching_during_background_review_keeps_the_receipt_and_busy_state(self):
        owner = self.controller
        client = RevonGatewayClient(self.endpoint)
        finish_reply, finish_review = threading.Event(), threading.Event()
        awaiting_reply, reviewing = threading.Event(), threading.Event()
        original_review = RevonGatewayClient.review_changes

        def stream(messages, **kwargs):
            if messages[-1].role != 'tool':
                return CompletionResult('', tool_calls=[{'id': 'new1', 'type': 'function',
                    'function': {'name': 'keystone_write_file',
                                 'arguments': json.dumps({'path': 'new.txt', 'content': 'ok'})}}])
            awaiting_reply.set()
            if not finish_reply.wait(5):
                raise AssertionError('reply gate timed out')
            return CompletionResult('saved')

        def review(instance, identifiers, **kwargs):
            reviewing.set()
            if not finish_review.wait(5):
                raise AssertionError('review gate timed out')
            return original_review(instance, identifiers, **kwargs)

        client.stream_chat = stream
        owner._client = client
        owner.draft = 'write new.txt'
        with patch.object(RevonGatewayClient, 'review_changes', review):
            try:
                owner.send()
                until(awaiting_reply.is_set)
                first = owner.sessionId
                owner.newSession()
                finish_reply.set()
                until(reviewing.is_set)
                self.assertFalse(owner.busy)
                owner.selectSession(first)
                self.assertTrue(owner.busy)
                owner.newSession()
                self.assertEqual(owner.sessionId, first)
                finish_review.set()
                until(lambda: not owner.busy)
            finally:
                finish_reply.set()
                finish_review.set()
        self.assertTrue(owner.messages.rows[-1]['changeInfo']['canRevert'])
        self.assertEqual((self.ws / 'new.txt').read_text(), 'ok')

    def test_later_edit_blocks_ui_revert(self):
        key = self.generate()
        (self.ws / 'sample.py').write_text('later user edit')
        self.controller.changeReview.open(key)
        until(lambda: not self.controller.busy)
        self.assertFalse(self.controller.changeReview.data['canRevert'])
        self.controller.changeReview.revert()
        self.assertEqual((self.ws / 'sample.py').read_text(), 'later user edit')

    def test_deleted_file_restored_from_reply_card(self):
        path = self.ws / 'sample.py'
        original = path.read_bytes()
        key = self.generate(tool='delete_file')
        self.assertFalse(path.exists())
        self.controller.changeReview.open(key)
        until(lambda: not self.controller.busy)
        self.assertEqual(self.controller.changeReview.data['files'][0]['kind'], 'deleted')
        self.controller.changeReview.revert()
        until(lambda: not self.controller.busy)
        self.assertTrue(self.controller.changeReview.data['restored'])
        self.assertEqual(path.read_bytes(), original)

    def test_deleted_file_can_be_restored_from_backup_after_session_reload(self):
        path = self.ws / 'sample.py'
        original = path.read_bytes()
        with patch.object(ChangeReviewStore, '_save', side_effect=OSError('receipt unavailable')):
            key = self.generate(tool='delete_file')
        sid = self.controller.sessionId
        self.controller.newSession()
        self.controller.selectSession(sid)
        self.controller.changeReview.open(key)
        record = self.controller.changeReview.data
        self.assertFalse(record['canRevert'])
        self.assertEqual(record['files'][0]['kind'], 'deleted')
        self.assertFalse(path.exists())
        backup = Path(record['files'][0]['backupPath'])
        with backup.open('rb') as source, path.open('xb') as destination:
            shutil.copyfileobj(source, destination)
        self.assertEqual(path.read_bytes(), original)

    def test_withdrawal_retains_file_receipt_without_model_history(self):
        key = self.generate()
        sid = self.controller.sessionId
        modified = (self.ws / 'sample.py').read_bytes()
        self.assertTrue(self.controller.withdrawMessage(sid, 0))
        self.assertEqual((self.ws / 'sample.py').read_bytes(), modified)
        self.controller.newSession()
        self.controller.selectSession(sid)
        self.assertEqual(self.controller._history, [])
        self.assertEqual(self.controller.messages.rows[0]['changeKey'], key)
        self.controller.changeReview.open(key)
        until(lambda: not self.controller.busy)
        self.controller.changeReview.revert()
        until(lambda: not self.controller.busy)
        self.assertEqual((self.ws / 'sample.py').read_bytes(), b'# user draft\r\nvalue = 1\r\n')
        self.assertTrue(self.controller.store.sessions()[0]['changes'][key]['restored'])

    def test_failed_reply_keeps_changes_on_reload(self):
        key = self.generate('failure')
        self.assertEqual(self.controller.messages.rows[-1]['state'], 'error')
        sid = self.controller.sessionId
        self.controller.newSession()
        self.controller.selectSession(sid)
        self.assertEqual(self.controller.messages.rows[-1]['changeKey'], key)

    def test_cancelled_reply_keeps_changes_and_can_restore(self):
        key = self.generate('cancel')
        self.assertEqual(self.controller.messages.rows[-1]['state'], 'stopped')
        self.controller.changeReview.open(key)
        until(lambda: not self.controller.busy)
        self.controller.changeReview.revert()
        until(lambda: not self.controller.busy)
        self.assertTrue(self.controller.changeReview.data['restored'])


if __name__ == '__main__':
    unittest.main()

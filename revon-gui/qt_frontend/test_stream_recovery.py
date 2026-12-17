"""Stream recovery uses the same model history and never dispatches a partial tool call."""
from http.client import IncompleteRead
import io
import json
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from revon.request_timing import transient_disconnect
from revon_client import ChatMessage, GatewayError, GenerationCancelled, RevonGatewayClient, ModelStreamInterrupted
from .conversation import run
from .productivity_tools import with_productivity


def frame(delta, finish=None):
    event = {'choices': [{'delta': delta, 'finish_reason': finish}]}
    return io.BytesIO(('data: ' + json.dumps(event) + '\n\n').encode())


def document(identifier, reverse=False):
    args = {'title': '周报', 'sections': [{'paragraphs': ['正文']}]}
    if reverse:
        args = dict(reversed(args.items()))
    return {'id': identifier, 'type': 'function', 'index': 0,
            'function': {'name': 'keystone_create_document', 'arguments': json.dumps(args)}}


class StreamRecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.messages = [ChatMessage('user', '生成周报')]
        self.status = []
        self.cancel = threading.Event()
        self.client = RevonGatewayClient()
        self.tools = with_productivity(({}, None), self.folder)
        self.text = []
        self.checkpoints = []
        self.options = dict(model='test', effort=None, cancel=self.cancel, authorize=lambda *_: None,
                            chunk=self.text.append, next_round=self.text.clear, status=self.status.append,
                            attachment_folder=self.folder, checkpoint=self.checkpoints.append,
                            chat_mcp=self.tools, mcp=self.tools)
        throttle = patch('qt_frontend.conversation.MODEL_RETRY_DELAYS', (0, 0))
        throttle.start()
        self.addCleanup(throttle.stop)

    def drive(self):
        return run(self.client, self.messages, **self.options)

    def test_step_plan_interrupted_followup_keeps_receipt_and_only_retries_the_model(self):
        name = 'keystone_read_file'
        call = {'id': 'read-once', 'index': 0, 'type': 'function',
                'function': {'name': name, 'arguments': '{"path":"ticket.txt"}'}}
        first = frame({'tool_calls': [call]}, 'tool_calls')
        first.headers = {'Server-Timing': 'step_connect;dur=505, step_send;dur=1, step_headers;dur=875, step_redial'}
        final = frame({'content': 'ticket-123'}, 'stop')
        final.headers = {'Server-Timing': 'step_reuse;dur=0, step_send;dur=0, step_headers;dur=554'}
        receipt = {'ok': True, 'content': 'ticket-123', 'meta': {'execution_state': 'completed'}}
        progress = []
        self.messages = [ChatMessage('user', 'Read ticket.txt once and return its ID.')]
        self.options.update(model='step-3.7-flash', effort='low', step_plan=True, chat_mcp=None, mcp=None,
                            progress=lambda key, detail: progress.append((key, detail)))
        with (patch.object(self.client, 'list_tools', return_value=[{'function': {'name': name}}]),
              patch.object(self.client, 'call_tool', return_value=receipt) as dispatch,
              patch('revon_client.open_response', side_effect=[first, ConnectionResetError(), final]) as sent):
            self.assertEqual(self.drive().text, 'ticket-123')
        dispatch.assert_called_once()
        self.assertEqual(len(self.checkpoints), 1)
        self.assertEqual(sent.call_count, 3)
        self.assertEqual([r.args[0].get_header('X-revon-stream-wait') for r in sent.call_args_list],
                         ['step-work', 'step-work', 'step-work'])
        self.assertEqual(sent.call_args_list[1].args[0].data, sent.call_args_list[2].args[0].data)
        last = json.loads(sent.call_args_list[-1].args[0].data)['messages'][-1]
        self.assertEqual((last['role'], last['tool_call_id']), ('tool', call['id']))
        self.assertIn('ticket-123', last['content'])
        self.assertEqual([k for k, _ in progress].count('retry'), 1)
        packets = [detail for k, detail in progress if k == 'packet']
        self.assertIn('重连一次', packets[0])
        self.assertIn('875 毫秒', packets[0])
        self.assertIn('已复用连接', packets[1])

    def test_step_timeline_rejects_untrusted_or_malformed_diagnostics(self):
        from revon_client import _connection_detail
        for value in ('step_connect;dur=999999999, step_send;dur=0, step_headers;dur=50',
                      'step_connect;dur=1, step_send;dur=0, step_headers;dur=12, hidden',
                      'step_reuse;dur=-1', 'step_reuse;dur=0, step_send;dur=0, step_headers;dur=1\nsecret'):
            self.assertEqual(_connection_detail(value), '')
        self.assertEqual(_connection_detail('seed_reuse;dur=0'), '已复用连接')
        self.assertEqual(_connection_detail('seed_connect;dur=1300'), '建连 1.3 秒')

    def test_step_packet_excludes_role_keepalives_empty_deltas_and_usage(self):
        phases = []
        timing = 'step_reuse;dur=0, step_send;dur=2, step_headers;dur=630'
        body = (b': heartbeat\n\n' + frame({'role': 'assistant'}).read()
                + b'data: {"choices":[],"usage":{"prompt_tokens":123}}\n\n'
                + frame({'content': ''}).read())

        class Frames(io.BytesIO):
            headers = {'Server-Timing': timing}

            def readline(self, *args, **kw):
                if self.tell() == len(body):
                    phases.append(('boundary', ''))
                return super().readline(*args, **kw)

        response = Frames(body + frame({'reasoning_content': 'thinking'}).read() +
                          frame({'content': 'answer'}, 'stop').read())
        with patch('revon_client.open_response', return_value=response):
            result = self.client.stream_chat(self.messages, model='step-3.7-flash',
                                             on_progress=lambda k, v: phases.append((k, v)))
        self.assertEqual(result.text, 'answer')
        self.assertEqual([k for k, _ in phases], ['boundary', 'packet', 'reasoning'])
        self.assertIn('等待响应头 630 毫秒', phases[1][1])
        self.assertIn('响应头后首个有效事件', phases[1][1])

    def test_empty_first_answer_is_repaired_and_both_requests_are_counted(self):
        usage = {'prompt_tokens': 4512, 'completion_tokens': 82}
        packet = b'data: ' + json.dumps({'choices': [], 'usage': usage}).encode() + b'\n\n'
        empty = frame({'reasoning_content': 'private analysis', 'content': ' '}, 'stop')
        responses = [io.BytesIO(empty.getvalue() + packet), frame({'content': '可见答复'}, 'stop')]
        reports = []
        self.options['on_usage'] = reports.append
        with patch('revon_client.open_response', side_effect=responses) as opened:
            self.assertEqual(self.drive().text, '可见答复')
        self.assertEqual(opened.call_count, 2)
        self.assertEqual(reports, [usage, None])
        self.assertEqual(self.text, ['可见答复'])
        self.assertEqual(len(self.messages), 1)
        self.assertTrue(any('正在为同一条消息补答' in s for s in self.status))

    def test_persistent_empty_answer_stops_after_one_repair(self):
        with patch('revon_client.open_response', side_effect=[frame({}, 'stop'), frame({}, 'stop')]) as opened:
            with self.assertRaisesRegex(ModelStreamInterrupted, '没有返回可显示的正文'):
                self.drive()
        self.assertEqual(opened.call_count, 2)

    def test_disconnected_empty_answer_repair_does_not_make_a_third_request(self):
        with patch('revon_client.open_response', side_effect=[frame({}, 'stop'), ConnectionResetError()]) as opened:
            with self.assertRaises(ModelStreamInterrupted):
                self.drive()
        self.assertEqual(opened.call_count, 2)

    def test_filtered_results_never_retry_or_dispatch_partial_tool_calls(self):
        for reason, delta in [('content_filter', {}), ('repetition_truncation', {}), ('stop', {'refusal':'declined'})]:
            delta['tool_calls'] = [document('not-executable')]
            with self.subTest(reason=reason), patch('revon_client.open_response', return_value=frame(delta, reason)) as opened:
                with self.assertRaisesRegex(GatewayError, '拦截|截断|拒绝'):
                    self.drive()
                opened.assert_called_once()
        self.assertFalse(list(self.folder.rglob('*.docx')))

    def test_empty_reply_after_tool_cannot_repeat_the_write(self):
        responses = [frame({'tool_calls': [document('original')]}, 'tool_calls'), frame({}, 'stop'),
                     frame({'tool_calls': [document('again')]}, 'tool_calls')]
        with patch('revon_client.open_response', side_effect=responses):
            with self.assertRaisesRegex(ModelStreamInterrupted, '本次补答未执行工具'):
                self.drive()
        self.assertEqual(len([m for m in self.messages if m.role == 'tool']), 1)
        self.assertEqual(len(list(self.folder.rglob('*.docx'))), 1)

    def test_explicit_credit_refusals_stop_after_one_request(self):
        cases = [(400, {'message': 'Your credit balance is too low to access the API.'}),
                 (429, {'code': 'insufficient_quota'}), (402, {}), (502, {'code': 'insufficient_balance'})]
        for status, error in cases:
            detail = io.BytesIO(json.dumps({'error': error}).encode())
            with self.subTest(status=status), patch('revon_client.open_response', side_effect=HTTPError(
                    'http://localhost', status, 'failure', {}, detail)) as opened:
                with self.assertRaisesRegex(GatewayError, '余额或可用额度不足'):
                    self.drive()
                opened.assert_called_once()
        event = {'error': {'code': 'keystone_upstream_failure', 'retryable': True, 'message': 'Insufficient credits'}}
        with patch('revon_client.open_response', return_value=io.BytesIO(('data: ' + json.dumps(event) + '\n\n').encode())) as opened:
            with self.assertRaisesRegex(GatewayError, '可用额度不足'):
                self.drive()
            opened.assert_called_once()
        with patch('revon_client.open_response', side_effect=HTTPError(
                'http://localhost', 429, 'failure', {}, io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))):
            with self.assertRaisesRegex(GatewayError, 'rate_limit_exceeded'):
                self.drive()

    def test_partial_tool_arguments_then_502_after_file_publication(self):
        partial = document('discarded')
        partial['function']['arguments'] = '{"title":'
        reply = [frame({'content': '中断的回复', 'tool_calls': [partial]}),
                 frame({'tool_calls': [document('original')]}, 'tool_calls'),
                 HTTPError('http://localhost', 502, 'bad gateway', {}, io.BytesIO(b'{}')),
                 frame({'tool_calls': [document('new-id', reverse=True)]}, 'tool_calls'),
                 frame({'content': '已生成'}, 'stop')]
        with patch('revon_client.open_response', side_effect=reply) as opened:
            result = self.drive()
        bodies = [json.loads(call.args[0].data) for call in opened.call_args_list]
        markers = [call.args[0].get_header('X-revon-stream-wait') for call in opened.call_args_list]
        self.assertEqual(markers, ['initial', 'idle', 'continuation', 'idle', 'continuation'])
        self.assertEqual(bodies[0], bodies[1])
        self.assertEqual(bodies[2], bodies[3])
        self.assertEqual(result.text, ''.join(self.text))
        self.assertEqual(result.text, '已生成')
        self.assertEqual(len([s for s in self.status if '自动重试' in s]), 2)
        self.assertEqual(len(self.checkpoints), 2)
        receipts = [json.loads(m.content) for m in self.messages if m.role == 'tool']
        self.assertEqual(receipts[0]['meta']['attachment'], receipts[1]['meta']['attachment'])
        self.assertTrue(receipts[1]['meta']['reused_attachment'])
        self.assertEqual(len(list(self.folder.rglob('*.docx'))), 1)

        # A manual retry from the saved checkpoint can use the same receipt too.
        self.messages = [ChatMessage.from_session_dict(m.to_session_dict()) for m in self.checkpoints[0]]
        def repeat():
            with patch('revon_client.open_response', side_effect=[
                    frame({'tool_calls': [document('another-id')]}, 'tool_calls'),
                    frame({'content': '好了'}, 'stop')]):
                self.drive()
        repeat()
        self.assertEqual(len(list(self.folder.rglob('*.docx'))), 1)
        self.messages.append(ChatMessage('user', '再生成一份完全相同的周报'))
        repeat()
        self.assertEqual(len(list(self.folder.rglob('*.docx'))), 2)

    def test_recovered_write_batch_reuses_only_matching_completed_appends(self):
        self.options.pop('chat_mcp')
        schema = {'type': 'function', 'function': {'name': 'keystone_write_file'}}
        def append_call(call_id, path, content, index):
            args = {'path': path, 'append': True, 'content': content}
            return {'id': call_id, 'type': 'function', 'index': index,
                    'function': {'name': 'keystone_write_file', 'arguments': json.dumps(args)}}
        def write(_name, args):
            with (self.folder / args['path']).open('a', encoding='utf-8') as out:
                out.write(args['content'])
            return {'ok': True, 'content': 'written', 'meta': {'execution_state': 'completed'}}

        first = [append_call('a', 'a.txt', 'A', 0), append_call('b', 'b.txt', 'B', 1)]
        retry = [append_call('new-a', 'a.txt', 'A', 0), append_call('new-b', 'b.txt', 'C', 1)]
        replies = [frame({'tool_calls': first}, 'tool_calls'), ConnectionResetError(),
                   frame({'tool_calls': retry}, 'tool_calls'), frame({'content': 'done'}, 'stop')]
        with (patch.object(self.client, 'list_tools', return_value=[schema]),
              patch.object(self.client, 'call_tool', side_effect=write) as dispatched,
              patch('revon_client.open_response', side_effect=replies)):
            self.assertEqual(self.drive().text, 'done')
            self.assertEqual(dispatched.call_count, 3)
        receipts = {m.tool_call_id: json.loads(m.content) for m in self.messages if m.role == 'tool'}
        self.assertTrue(receipts['new-a']['meta']['reused_write'])
        self.assertNotIn('reused_write', receipts['new-b']['meta'])
        self.assertEqual((self.folder / 'a.txt').read_text(), 'A')
        self.assertEqual((self.folder / 'b.txt').read_text(), 'BC')

    def test_resume_reuses_audited_write_only_in_its_original_workspace(self):
        self.options.pop('chat_mcp')
        self.options['resuming'] = True
        schema = {'type': 'function', 'function': {'name': 'keystone_write_file'}}
        args = {'path': 'report.txt', 'content': 'A', 'append': True}
        original = {'id': 'original', 'index': 0, 'type': 'function',
                    'function': {'name': 'keystone_write_file', 'arguments': json.dumps(args)}}
        saved = {'ok': True, 'content': 'appended', 'meta': {
            'execution_state': 'completed', 'authorization': 'allow', 'action_id': 'action-1',
            'request_digest': 'digest-1', 'file_changes': [{'path': str(self.folder / 'report.txt')}]}}
        for workspace, audited, expected in ((self.folder, True, 0), (self.folder / 'other', True, 1),
                                             (self.folder, False, 1)):
            with self.subTest(workspace=workspace, audited=audited):
                self.options['workspace'] = workspace
                receipt = saved if audited else {**saved, 'meta': {**saved['meta'], 'authorization': 'deny'}}
                self.messages = [ChatMessage('user', 'append A'), ChatMessage('assistant', '', tool_calls=[original]),
                                 ChatMessage('tool', json.dumps(receipt), tool_call_id='original')]
                replies = [frame({'tool_calls': [{**original, 'id': 'new'}]}, 'tool_calls'),
                           frame({'content': 'done'}, 'stop')]
                with (patch.object(self.client, 'list_tools', return_value=[schema]),
                      patch.object(self.client, 'call_tool', return_value=saved) as dispatched,
                      patch('revon_client.open_response', side_effect=replies)):
                    self.assertEqual(self.drive().text, 'done')
                    self.assertEqual(dispatched.call_count, expected)
                self.assertEqual(sum(m.role == 'user' for m in self.messages), 1)

    def test_exhaustion_cancel_and_fatal_errors(self):
        with patch.object(self.client, 'stream_chat', side_effect=ModelStreamInterrupted('EOF')) as model:
            with self.assertRaises(ModelStreamInterrupted):
                self.drive()
            self.assertEqual(model.call_count, 3)
            self.assertEqual([c.kwargs.get('stream_wait') for c in model.call_args_list], ['initial', 'idle', None])

        self.options['status'] = lambda _: self.cancel.set()
        with patch.object(self.client, 'stream_chat', side_effect=ModelStreamInterrupted('EOF')) as model:
            with self.assertRaises(GenerationCancelled):
                self.drive()
            model.assert_called_once()

        self.cancel.clear()
        for code, headers in [(400, {}), (401, {}), (502, {'X-Keystone-Retryable': '0'})]:
            with self.subTest(code=code), patch('revon_client.open_response', side_effect=HTTPError(
                    'http://localhost', code, 'failure', headers, io.BytesIO(b'{}'))) as opened:
                with self.assertRaises(GatewayError) as err:
                    self.drive()
                self.assertNotIsInstance(err.exception, ModelStreamInterrupted)
                opened.assert_called_once()

    def test_retries_across_many_tool_steps_have_a_total_limit(self):
        from .conversation import MAX_GENERATION_RETRIES
        responses = []
        for index in range(MAX_GENERATION_RETRIES):
            tool = {'id': f'math-{index}', 'index': 0, 'type': 'function', 'function': {
                'name': 'keystone_evaluate_math', 'arguments': json.dumps({'expression': str(index)})}}
            responses.extend([ConnectionResetError(), frame({'tool_calls': [tool]}, 'tool_calls')])
        responses.append(ConnectionResetError())
        with patch('revon_client.open_response', side_effect=responses) as opened:
            with self.assertRaises(ModelStreamInterrupted):
                self.drive()
        self.assertEqual(opened.call_count, len(responses))
        self.assertEqual(len(self.checkpoints), MAX_GENERATION_RETRIES)

    def test_gateway_failure_during_stream_and_completed_connection_reset(self):
        self.assertTrue(transient_disconnect(URLError(ssl.SSLEOFError(8, 'unexpected EOF'))))
        self.assertFalse(transient_disconnect(URLError(ssl.SSLCertVerificationError(1, 'cert'))))
        event = {'error': {'type': 'api_error', 'code': 'keystone_upstream_failure', 'retryable': True}}
        error_stream = io.BytesIO(('data: ' + json.dumps(event) + '\n\n').encode())

        class ResetAfterFinish(io.BytesIO):
            def readline(self, limit):
                line = super().readline(limit)
                if not line:
                    raise IncompleteRead(b'')
                return line

        complete = ResetAfterFinish(frame({'content': '答复'}, 'stop').getvalue())
        with patch('revon_client.open_response', side_effect=[error_stream, complete]) as opened:
            self.assertEqual(self.drive().text, '答复')
        self.assertEqual(opened.call_count, 2)

    def test_gateway_marks_transport_eof_before_and_after_headers(self):
        from revon.gateway import GatewayConfig, serve

        class CutStream(io.BytesIO):
            headers = {'content-type': 'text/event-stream'}
            status = 200

            def readline(self, limit):
                line = super().readline(limit)
                if not line:
                    raise IncompleteRead(b'')
                return line

        server = serve(GatewayConfig(upstream='https://example.invalid/v1', api_key='', port=0,
                                     models=['test'], upstream_wire='openai'))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        client = RevonGatewayClient(f'http://127.0.0.1:{server.server_port}', timeout=3)
        try:
            upstream = [URLError(ssl.SSLEOFError(8, 'EOF')), CutStream(frame({'content': 'partial'}).getvalue()),
                        URLError(ssl.SSLCertVerificationError(1, 'certificate'))]
            with patch('revon.gateway.open_upstream', side_effect=upstream):
                for _ in range(2):
                    with self.assertRaises(ModelStreamInterrupted):
                        client.stream_chat(self.messages, model='test')
                with self.assertRaises(GatewayError) as err:
                    client.stream_chat(self.messages, model='test')
                self.assertNotIsInstance(err.exception, ModelStreamInterrupted)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)

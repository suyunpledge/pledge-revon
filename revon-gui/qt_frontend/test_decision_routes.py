"""Exercise decision model selection at the HTTP boundary, with local credentials."""
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import secret_store
from phase_client import planning_key_id, planning_selection
from revon.decisions import DecisionCancelled, decision_mode, resolve_decision
from revon_client import RevonGatewayClient
from .planning_settings import decide_for_task


class DecisionRoutes(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.requests = []
        requests = self.requests

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data":[{"id":"test-executor"}]}' if self.path.endswith('/models') else b'{"tools":[]}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, self.headers.get('Authorization'), body))
                reply = json.dumps({'model': body['model'], 'usage': {'prompt_tokens': 12, 'completion_tokens': 4},
                    'choices': [{'message': {'role': 'assistant', 'content': 'SVG'}, 'finish_reason': 'stop'}]}).encode()
                stream = body.get('stream')
                if stream:
                    if any(row['role'] == 'tool' for row in body['messages']):
                        delta, finish = {'content': '已按决定继续。'}, 'stop'
                    else:
                        delta = {'tool_calls': [{'index': 0, 'type': 'function', 'id': 'format-question',
                            'function': {'name': 'ask_question', 'arguments': '{"question":"Format?","options":["SVG"]}'}}]}
                        finish = 'tool_calls'
                    event = json.dumps({'choices': [{'delta': delta, 'finish_reason': finish}]})
                    reply = ('data: ' + event + '\n\ndata: [DONE]\n\n').encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream' if stream else 'application/json')
                self.send_header('Content-Length', str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Endpoint)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = self.root = f'http://127.0.0.1:{server.server_port}'
        self.client = RevonGatewayClient(root, 'test-executor-only')
        self.pair = ('planner', 'test-planner')
        address = root + '/planner/v1'
        self.rows = [{'id': 'planning', 'config': {'model': self.pair, 'level': 'none'}},
                     {'id': 'planner', 'config': {'model': self.pair[1], 'baseURL': address}}]
        secret_store.save({planning_key_id(self.pair, address): 'test-planner-only'},
                          path=self.home / 'secrets.json')
        self.usage = []
        self.question = {'question': '用哪种格式导出？', 'options': ['PNG', 'SVG']}

    def resolve(self, mode='auto', human=None):
        level, pair = planning_selection(self.rows)
        self.assertEqual(level, 'none')
        return resolve_decision(self.question, task='交付一张可缩放矢量图。', mode=mode,
            ask_user=human or Mock(side_effect=AssertionError),
            ask_model=lambda prompt: decide_for_task(self.home, self.rows, pair, self.client, prompt,
                'test-executor', threading.Event(), self.usage.append))

    def test_planner_then_current_without_preplanning(self):
        for source, path, credential, model in (
                ('planning_model', '/planner/v1/chat/completions', 'test-planner-only', self.pair[1]),
                ('current_model', '/v1/chat/completions', 'test-executor-only', 'test-executor')):
            with self.subTest(source=source):
                result = self.resolve()
                self.assertEqual(json.loads(result['content']), {'source': source, 'model': model, 'answer': 'SVG'})
                actual_path, auth, payload = self.requests[-1]
                self.assertEqual((actual_path, auth, payload['model']), (path, 'Bearer ' + credential, model))
                self.assertFalse(payload.get('tools'))
                self.assertIn('可缩放矢量图', payload['messages'][-1]['content'])
            self.rows[0]['config'].pop('model', None)
        self.assertEqual((len(self.requests), len(self.usage)), (2, 2))

    def test_user_answer_and_cancellation_do_not_call_a_model(self):
        self.rows[0].update(disabled=True, config={'decisionMode': 'user'})
        human = Mock(return_value='请交付 PDF')
        result = self.resolve(decision_mode(self.rows), human)
        human.assert_called_once_with(self.question['question'], self.question['options'])
        self.assertEqual(json.loads(result['content']), {'source': 'user', 'answer': '请交付 PDF'})
        with self.assertRaises(DecisionCancelled):
            self.resolve('user', Mock(return_value=None))
        self.assertEqual(self.requests, [])

    def test_invalid_selection_and_malformed_question_do_not_fall_back(self):
        self.rows[0]['config']['model'] = ['removed', 'test-planner']
        with self.assertRaises(ValueError):
            self.resolve()
        self.question['options'] = ['重复', '重复']
        with self.assertRaises(ValueError):
            self.resolve('user')
        self.assertEqual(self.requests, [])

    def test_only_recent_user_text_goes_to_the_decider(self):
        from revon_client import ChatMessage
        from .planning_settings import recent_user_requests
        past = [ChatMessage('user', '选用矢量'), ChatMessage('tool', '内部工具数据'),
                ChatMessage('user', '附件全文', attachment_names=('a.txt',), user_text='面向打印'),
                ChatMessage('user', '旧附件全文', attachment_names=('b.txt',))]
        self.assertEqual(recent_user_requests(past), ['选用矢量', '面向打印'])

    def test_delegated_choice_rejects_counterquestions_and_pseudo_tool_calls(self):
        for invalid in ('Which option do you prefer?', '<tool_call><function=ask_question>',
                        '{"choice":true}', '{"choice":3}', '{"answer":"请先选择格式？"}'):
            model = Mock(side_effect=[(invalid, 'planning_model', 'local'),
                                      ('{"choice":2}', 'planning_model', 'local')])
            result = resolve_decision(self.question, mode='auto', task='先问再写文件',
                                      ask_user=Mock(side_effect=AssertionError), ask_model=model)
            self.assertEqual(json.loads(result['content'])['answer'], 'SVG')
            self.assertEqual(model.call_count, 2)
        model = Mock(return_value=('请用户回答。', 'current_model', 'local'))
        with self.assertRaisesRegex(ValueError, '连续两次'):
            resolve_decision(self.question, mode='auto', task='选择格式', ask_user=None, ask_model=model)
        self.assertEqual(model.call_count, 2)

    def test_open_question_accepts_a_decision_and_preserves_missing_facts(self):
        question = {'question': '请给出导出格式'}
        model = Mock(return_value=('{"answer":"交付 SVG。"}', 'current_model', 'local'))
        result = resolve_decision(question, mode='auto', task='制图', ask_user=None, ask_model=model)
        self.assertEqual(json.loads(result['content'])['answer'], '交付 SVG。')
        model = Mock(return_value=('{"unresolved":"缺少收件人地址"}', 'current_model', 'local'))
        with self.assertRaisesRegex(RuntimeError, '缺少收件人地址'):
            resolve_decision(question, mode='auto', task='发送邮件', ask_user=None, ask_model=model)
        self.assertEqual(model.call_count, 1)

    def test_rechecks_an_unresolved_choice_once_and_keeps_a_real_fact_unresolved(self):
        no_fact = ('{"unresolved":"未提供原有登记记录"}', 'current_model', 'local')
        model = Mock(side_effect=[no_fact, ('{"choice":1}', 'current_model', 'local')])
        result = resolve_decision(self.question, mode='auto', task='给示例选新格式', ask_user=None, ask_model=model)
        self.assertEqual(json.loads(result['content'])['answer'], 'PNG')
        model = Mock(return_value=no_fact)
        with self.assertRaisesRegex(RuntimeError, '原有登记'):
            resolve_decision(self.question, mode='auto', task='核实登记的旧格式', ask_user=None, ask_model=model)
        self.assertEqual(model.call_count, 2)

    def test_desktop_timeout_supplies_one_completed_empty_receipt_in_chat_and_work(self):
        from .controller import ChatController
        from .decision_dialogs import DecisionDialogs
        from .test_backend import until
        for mode in ('chat', 'work'):
            with self.subTest(mode=mode):
                self.requests.clear()
                chat = ChatController(self.home / mode, client_factory=lambda _: self.client)
                dialogs = DecisionDialogs(chat.store.home, chat)
                try:
                    chat.decisions = dialogs
                    dialogs.setMode('user')
                    dialogs._timer.setInterval(25)
                    dialogs.setContinueUnanswered(mode == 'chat')
                    chat.setGateway(self.root)
                    until(lambda: chat.connected)
                    chat.setConversationMode(mode)
                    chat.draft = '先问要用什么格式。'
                    chat.send()
                    if mode == 'work':
                        until(lambda: dialogs.count == 1)
                        sid = chat.sessionId
                        chat.stop()
                        until(lambda: not chat.busy and not dialogs.count)
                        chat.newSession()
                        chat.selectSession(sid)
                        dialogs.setContinueUnanswered(True)
                        chat.continueWork()
                    until(lambda: not chat.busy)
                    self.assertEqual(chat.error, '')
                    self.assertEqual(len(self.requests), 2)
                    [tool] = [m for m in self.requests[-1][2]['messages'] if m['role'] == 'tool']
                    result = json.loads(tool['content'])
                    self.assertEqual(result['meta']['source'], 'user_timeout')
                    self.assertEqual(json.loads(result['content'])['answer'], '')
                    self.assertTrue(any(m.decision_state == 'answered' for m in chat._history))
                finally:
                    dialogs.shutdown()
                    chat.shutdown()

    def test_desktop_worker_waits_for_free_text_then_resumes_same_chat(self):
        from .controller import ChatController
        from .decision_dialogs import DecisionDialogs
        from .test_backend import until
        chat = ChatController(self.home, client_factory=lambda _: self.client)
        self.addCleanup(chat.shutdown)
        dialogs = DecisionDialogs(self.home, chat)
        self.addCleanup(dialogs.shutdown)
        chat.decisions = dialogs
        self.assertTrue(dialogs.setMode('user'))
        chat.setGateway(self.root)
        until(lambda: chat.connected)
        chat.setConversationMode('chat')
        chat.draft = '创建一张图，先确认格式。'
        chat.send()
        until(lambda: dialogs.count == 1)
        self.assertTrue(chat.busy)
        self.assertEqual(len(self.requests), 1)
        self.assertIn('ask_question', [tool['function']['name'] for tool in self.requests[0][2]['tools']])
        dialogs.answer(dialogs.current['id'], 'PDF')
        until(lambda: not chat.busy)
        self.assertEqual(chat.error, '')
        self.assertEqual(len(self.requests), 2)
        receipt = next(m for m in self.requests[1][2]['messages'] if m['role'] == 'tool')
        self.assertEqual(receipt['tool_call_id'], 'format-question')
        self.assertEqual(json.loads(json.loads(receipt['content'])['content']), {'source': 'user', 'answer': 'PDF'})

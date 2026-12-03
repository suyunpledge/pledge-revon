"""Drive the desktop Code service with local HTTP providers and its real question IPC."""
import json
import tempfile
import threading
import unittest
from copy import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import secret_store
from config_model import save_user_layer
from phase_client import planning_key_id
from revon.compat import desktop_config
from .service_host import ServiceHost
from .store import SessionStore


class CodeDecisionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name)
        self.home, self.project = path / 'home', path / 'project'
        self.project.mkdir()
        self.home.mkdir()
        SessionStore.atomic(desktop_config(self.home), {'project_workspace': str(self.project)})
        self.requests = []
        fixture = self

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['content-length'])))
                fixture.requests.append((self.path, self.headers.get('Authorization'), body))
                if not body.get('tools'):
                    answer = {'content': '{"choice":2}'}
                elif len(fixture.requests) == 1 or 'Call ask_question alone' in str(body['messages'][-1]):
                    answer = {'content': '', 'tool_calls': [{'id': 'pick_1', 'type': 'function', 'function': {
                        'name': 'ask_question', 'arguments': json.dumps({'question': 'Which color?',
                                                                         'options': ['red', 'green']})}}]}
                    if len(fixture.requests) == 1 and fixture.write_slot is not None:
                        answer['tool_calls'].insert(fixture.write_slot, {'id': 'write_1', 'type': 'function',
                            'function': {'name': 'write_file', 'arguments': json.dumps({
                                'path': 'premature.txt', 'content': 'red'})}})
                else:
                    answer = {'content': 'Decision received.'}
                payload = json.dumps({'choices': [{'message': {'role': 'assistant', **answer}}],
                                      'usage': {'prompt_tokens': 43, 'completion_tokens': 9}}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
        self.url = f'http://127.0.0.1:{server.server_port}'
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(setattr, secret_store, 'SECRETS_FILE', secret_store.SECRETS_FILE)
        self.events, self.received = [], threading.Event()
        self.write_slot = None

    def start(self, mode, planner, *, disabled=False):
        rows = [{'id': name, 'name': 'provider:' + name, 'config': {
            'baseURL': f'{self.url}/{name}/v1', 'model': 'paint-v1'}} for name in ('writer', 'planner')]
        rows.append({'id': 'planning', 'name': 'phase:planning', 'disabled': disabled,
                     'config': {'decisionMode': mode, 'level': 'none', 'model': planner}})
        save_user_layer(self.home, rows)
        key_slot = planning_key_id(('planner', 'paint-v1'), f'{self.url}/planner/v1')
        secret_store.save({key_slot: 'decision-fixture-planner-key'}, path=self.home / 'secrets.json')

        def observe(event, **data):
            self.events.append((event, data))
            if event == 'decision_question':
                self.received.set()

        self.host = ServiceHost(self.home, demo=True, emit=observe)
        self.addCleanup(self.host.close)
        self.host.demo = False
        self.host.coding.initialize()
        self.host.coding.command({'action': 'model', 'value': 'writer / paint-v1'})
        self.host.coding.command({'action': 'draft', 'value': 'Choose a color for the label.'})
        self.host.coding.command({'action': 'send'})

    def finish(self):
        self.host.worker.join(12)
        self.assertFalse(self.host.running)
        self.assertFalse([row for event, row in self.events if event == 'error'])
        agent = self.host.coding.runtime.bridge.agent
        self.assertIsNone(agent.decision_handler)
        self.assertNotIn('ask_question', [s.name for s in agent._execution_specs()])
        return agent

    def test_planning_route_works_without_preplanning_and_accounts_usage(self):
        self.start('auto', ['planner', 'paint-v1'])
        self.finish()
        self.assertEqual([p.split('/')[1] for p, _, _ in self.requests], ['writer', 'planner', 'writer'])
        self.assertEqual(self.requests[1][1], 'Bearer decision-fixture-planner-key')
        self.assertNotEqual(self.requests[0][1], self.requests[1][1])
        self.assertFalse(self.requests[1][2].get('tools'))
        self.assertEqual(self.requests[1][2].get('max_tokens'), 1024)
        result = self.host.coding.runtime.tasks[self.host.coding.runtime.last_task_id]['result']
        self.assertEqual(sum(row.get('phase') == 'decision' for row in result['usage']['requests']), 1)
        self.assertIn('planning_model', str(self.requests[-1][2]['messages'][-1]))
        self.assertFalse(self.received.is_set())

    def test_current_executor_without_planning_model(self):
        self.start('auto', None)
        self.finish()
        self.assertEqual([p.split('/')[1] for p, _, _ in self.requests], ['writer'] * 3)
        self.assertIn('current_model', str(self.requests[-1][2]['messages'][-1]))

    def test_user_answer_stays_separate_from_approval_and_continues_once(self):
        self.start('user', ['planner', 'paint-v1'], disabled=True)
        self.assertTrue(self.received.wait(8))
        [question] = [row for event, row in self.events if event == 'decision_question']
        identifier = question['id']
        self.assertEqual(question['options'], ['red', 'green'])
        self.assertIn('ask_question', [t['function']['name'] for t in self.requests[0][2]['tools']])
        child = copy(self.host.coding.runtime.bridge.agent)
        child.depth = 1
        self.assertNotIn('ask_question', [s.name for s in child._execution_specs()])
        denied = child.registry.invoke('ask_question', {'question': 'Another?'}, child._tool_context())
        self.assertFalse(denied.ok)
        self.host.command({'command': 'approval', 'id': identifier, 'approved': True})
        self.host.command({'command': 'decision_answer', 'id': 'stale-id', 'answer': 'red'})
        self.assertFalse(self.host.decision_waiters[identifier]['done'].is_set())
        for answer in ('teal', 'replacement'):
            self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': answer})
        self.finish()
        self.assertEqual(len(self.requests), 2)
        self.assertIn('teal', str(self.requests[-1][2]['messages'][-1]))
        self.assertEqual([row['id'] for event, row in self.events if event == 'decision_finished'], [identifier])

    def test_timeout_resumes_original_task_once_with_an_empty_answer(self):
        self.start('user', None)
        self.assertTrue(self.received.wait(8))
        identifier = next(row['id'] for event, row in self.events if event == 'decision_question')
        self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': ''})
        self.assertFalse(self.host.decision_waiters[identifier]['done'].is_set())
        for _ in range(2):
            self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': '', 'timed_out': True})
        self.finish()
        self.assertEqual(len(self.requests), 2)
        self.assertIn('user_timeout', str(self.requests[-1][2]['messages'][-1]))
        self.assertFalse(self.host.waiters)

    def test_dismissal_stops_without_another_request(self):
        self.start('user', None)
        self.assertTrue(self.received.wait(8))
        identifier = next(row['id'] for event, row in self.events if event == 'decision_question')
        self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': None})
        self.finish()
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.host.coding.status, '已停止')
        self.assertFalse(self.host.decision_waiters)

    def test_task_stop_retires_pending_question(self):
        self.start('user', None)
        self.assertTrue(self.received.wait(8))
        identifier = next(row['id'] for event, row in self.events if event == 'decision_question')
        self.host.coding.command({'action': 'cancel'})
        self.finish()
        self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': 'late answer'})
        self.assertEqual([row['id'] for event, row in self.events if event == 'decision_finished'], [identifier])
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.host.decision_waiters)

    def check_mixed_batch(self, write_slot):
        self.write_slot = write_slot
        self.start('user', None)
        self.assertTrue(self.received.wait(8))
        self.assertEqual(len(self.requests), 2)
        self.assertIn('Call ask_question alone', self.requests[1][2]['messages'][-1]['content'])
        self.assertFalse((self.project / 'premature.txt').exists())
        identifier = next(row['id'] for event, row in self.events if event == 'decision_question')
        self.host.command({'command': 'decision_answer', 'id': identifier, 'answer': 'green'})
        self.finish()
        self.assertEqual(len(self.requests), 3)
        self.assertIn('green', self.requests[-1][2]['messages'][-1]['content'])
        self.assertFalse((self.project / 'premature.txt').exists())

    def test_write_before_question_waits_for_a_separate_question(self):
        self.check_mixed_batch(0)

    def test_write_after_question_waits_for_a_separate_question(self):
        self.check_mixed_batch(1)

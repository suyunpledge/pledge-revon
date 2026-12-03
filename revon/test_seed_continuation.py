"""Exercise first-progress deadlines with a real gateway and a loopback SSE upstream."""
import json
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

from .gateway import GatewayConfig, serve
from .seed_transport import AGENT_PLAN_CHAT_URL


MODEL = 'doubao-seed-2.1-pro'
MARKER = 'X-Revon-Stream-Wait'
PROBE = .15
IDLE = .3
DONE = b'data: [DONE]\n\n'


def delta(**fields):
    event = {'choices': [{'index': 0, 'delta': fields}]}
    return b'data: ' + json.dumps(event).encode() + b'\n\n'


def reply_text(body):
    parts = []
    for line in body.splitlines():
        if line.startswith(b'data:') and line[5:].strip() != b'[DONE]':
            for choice in json.loads(line[5:]).get('choices', []):
                parts.append(choice.get('delta', {}).get('content', ''))
    return ''.join(parts)


class SeedContinuationTests(unittest.TestCase):
    def setUp(self):
        resources = ExitStack()
        self.addCleanup(resources.close)
        home = resources.enter_context(tempfile.TemporaryDirectory())
        resources.enter_context(patch('revon.request_timing.SEED_CONTINUATION_FIRST_PROGRESS_TIMEOUT', PROBE))
        resources.enter_context(patch('revon.request_timing.SEED_STREAM_IDLE_TIMEOUT', IDLE))
        self.opener = build_opener(ProxyHandler({}))
        self.header_limits = []
        self.upstream_headers = []
        self.reply = lambda handler: self.emit(handler, delta(content='done'), DONE)
        owner = self

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                owner.upstream_headers.append(self.headers)
                try:
                    owner.reply(self)
                except OSError:
                    pass  # The gateway intentionally abandoned this fixture connection.

        self.upstream = ThreadingHTTPServer(('127.0.0.1', 0), Upstream)
        self.run_server(self.upstream)
        self.cfg = GatewayConfig(upstream=AGENT_PLAN_CHAT_URL.rsplit('/chat/completions', 1)[0],
                                 models=[MODEL], port=0, home=Path(home), wire='openai', upstream_wire='openai',
                                 provider_options={'requestTimeout': 2})
        self.gateway = serve(self.cfg)
        self.run_server(self.gateway)
        resources.enter_context(patch('revon.gateway.open_upstream', self.open_loopback))

    def run_server(self, server):
        worker = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def open_loopback(self, request, *, timeout, proxy='', first_progress_deadline=None, timings=None):
        self.header_limits.append(timeout)
        local = Request(f'http://127.0.0.1:{self.upstream.server_port}/upstream',
                        data=request.data, headers=dict(request.header_items()))
        return self.opener.open(local, timeout=timeout)

    @staticmethod
    def emit(handler, *frames):
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.end_headers()
        for frame in frames:
            handler.wfile.write(frame)
            handler.wfile.flush()

    def request(self, *, marker='continuation', role='tool', model=MODEL, stream=True, tools=None):
        messages = [{'role': 'user', 'content': 'test'}]
        if role == 'tool':
            messages.extend([
                {'role': 'assistant', 'tool_calls': [{'id': 'c1', 'type': 'function',
                    'function': {'name': 'ask_question', 'arguments': '{}'}}]},
                {'role': 'tool', 'tool_call_id': 'c1', 'content': 'done'}])
        payload = {'model': model, 'stream': stream, 'messages': messages}
        if tools:
            payload['tools'] = tools
        headers = {'Content-Type': 'application/json'}
        if marker:
            headers[MARKER] = marker
        req = Request(f'http://127.0.0.1:{self.gateway.server_port}/v1/chat/completions',
                      data=json.dumps(payload).encode(), headers=headers)
        try:
            response = self.opener.open(req, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            return response.status, response.read()

    def test_no_headers_expires_once_then_unmarked_retry_gets_full_timeout(self):
        release = threading.Event()
        def no_headers(handler):
            release.wait(1)
            self.emit(handler, delta(content='first'), DONE)
        self.reply = no_headers
        try:
            status, body = self.request()
            self.assertGreaterEqual(status, 500)
            self.assertTrue(json.loads(body)['error']['retryable'])
        finally:
            release.set()
        self.reply = lambda handler: self.emit(handler, delta(content='second'), DONE)
        status, body = self.request(marker=False)
        self.assertEqual(status, 200)
        self.assertEqual(reply_text(body), 'second')
        self.assertEqual(self.header_limits, [PROBE, 2])
        self.assertEqual(len(self.upstream_headers), 2)
        self.assertTrue(all(MARKER not in headers for headers in self.upstream_headers))

    def test_role_and_periodic_keepalives_do_not_renew_first_progress_budget(self):
        def role_and_pings(handler):
            self.emit(handler, delta(role='assistant'))
            for _ in range(12):
                time.sleep(PROBE / 4)
                handler.wfile.write(b': heartbeat\n\n')
                handler.wfile.flush()
            handler.wfile.write(delta(content='too late') + DONE)
        self.reply = role_and_pings
        status, body = self.request()
        self.assertEqual(status, 200)  # Response headers had already reached the client.
        self.assertIn(b'keystone_upstream_failure', body)
        self.assertEqual(reply_text(body), '')
        self.assertEqual(self.header_limits, [PROBE])

    def test_reasoning_text_and_tool_arguments_keep_long_streams_alive(self):
        for fields in ({'reasoning_content': 'thinking'}, {'content': 'hello'},
                       {'tool_calls': [{'index': 0, 'function': {'arguments': '{'}}]}):
            with self.subTest(fields=fields):
                def active(handler):
                    self.emit(handler, delta(**fields))
                    for _ in range(4):
                        time.sleep(.18)  # Beyond the first deadline, within the productive idle limit.
                        handler.wfile.write(delta(**fields))
                        handler.wfile.flush()
                    handler.wfile.write(DONE)
                self.reply = active
                status, body = self.request()
                self.assertEqual(status, 200)
                self.assertIn(DONE.strip(), body)
                self.assertNotIn(b'keystone_upstream_failure', body)

    def test_idle_policy_waits_for_real_progress_before_starting_the_idle_clock(self):
        def late_first_text(handler):
            time.sleep(PROBE * 1.5)
            self.emit(handler, delta(role='assistant'))
            time.sleep(IDLE * 1.5)
            handler.wfile.write(delta(content='later') + DONE)
        self.reply = late_first_text
        status, body = self.request(marker='idle', role='user')
        self.assertEqual(status, 200)
        self.assertEqual(reply_text(body), 'later')
        self.assertNotIn(b'keystone_upstream_failure', body)
        self.assertEqual(self.header_limits, [2])

    def test_initial_user_prompt_caps_first_progress_separately_from_continuations(self):
        def no_content(handler):
            self.emit(handler, delta(role='assistant'))
            time.sleep(.5)
            handler.wfile.write(delta(content='late') + DONE)
        self.reply = no_content
        with patch('revon.request_timing.SEED_INITIAL_FIRST_PROGRESS_TIMEOUT', .25):
            status, body = self.request(marker='initial', role='user')
        self.assertEqual(status, 200)
        self.assertEqual(self.header_limits, [.25])
        self.assertIn(b'keystone_upstream_failure', body)
        self.assertEqual(reply_text(body), '')

    def test_stalled_tool_arguments_cannot_be_kept_alive_by_role_or_ping(self):
        def stall(handler):
            self.emit(handler, delta(tool_calls=[{'index': 0, 'function': {'arguments': '{'}}]))
            for _ in range(8):
                time.sleep(IDLE / 4)
                handler.wfile.write(b': heartbeat\n\n' + delta(role='assistant'))
                handler.wfile.flush()
            handler.wfile.write(DONE)
        self.reply = stall
        for policy in ('continuation', 'idle'):
            with self.subTest(policy=policy):
                status, body = self.request(marker=policy)
                self.assertEqual(status, 200)
                self.assertIn(b'keystone_upstream_failure', body)
                self.assertNotIn(DONE.strip(), body)

    def test_finished_choice_can_drain_late_usage_past_the_idle_window(self):
        def completed(handler):
            self.emit(handler, delta(content='ok'), b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n')
            time.sleep(IDLE * 1.5)
            handler.wfile.write(b'data: {"choices":[],"usage":{"completion_tokens":2}}\n\n' + DONE)
        self.reply = completed
        status, body = self.request(marker='idle')
        self.assertEqual(status, 200)
        self.assertEqual(reply_text(body), 'ok')
        self.assertIn(b'completion_tokens', body)
        self.assertIn(DONE.strip(), body)
        self.assertNotIn(b'keystone_upstream_failure', body)

    def test_unmarked_hosted_tool_and_other_model_keep_full_read_timeout(self):
        def slow(handler):
            self.emit(handler, delta(content='one'))
            time.sleep(IDLE * 1.5)
            handler.wfile.write(delta(content='two') + DONE)
        self.reply = slow
        for options in ({'marker': None}, {'model': 'plain-model'},
                        {'tools': [{'type': 'web_search'}]}):
            with self.subTest(options=options):
                status, body = self.request(**options)
                self.assertEqual(status, 200)
                self.assertEqual(self.header_limits[-1], 2)
                self.assertEqual(reply_text(body), 'onetwo')
                self.assertNotIn(b'keystone_upstream_failure', body)

    def test_routes_initial_prompts_and_operator_timeout_keep_their_own_limits(self):
        for kwargs in ({'marker': False}, {'role': 'user'}, {'model': 'plain-model'}, {'stream': False}):
            with self.subTest(options=kwargs):
                self.assertEqual(self.request(**kwargs)[0], 200)
                self.assertEqual(self.header_limits[-1], 2)
        original = self.cfg.api_base
        self.cfg.api_base = original.replace('/api/plan/v3', '/api/v3')
        self.assertEqual(self.request()[0], 200)
        self.assertEqual(self.header_limits[-1], 2)
        self.cfg.api_base = original
        self.cfg.provider_options['requestTimeout'] = .075
        self.assertEqual(self.request()[0], 200)
        self.assertEqual(self.header_limits[-1], .075)

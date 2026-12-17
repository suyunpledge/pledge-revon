"""Exercise Step's real gateway and socket ownership with an offline HTTP/1.1 peer."""
import json
import socket
import ssl
import threading
import unittest
from http.client import RemoteDisconnected
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from .gateway import GatewayConfig, serve
from .seed_transport import StepPlanTransport
from .stepfun import PLAN_URL
from .test_seed_transport import Handler


class StepTransportTests(unittest.TestCase):
    def setUp(self):
        peer = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        peer.bodies = []
        self.peer = peer
        self.start_server(peer)
        self.pool = StepPlanTransport()
        self.addCleanup(self.pool.close)
        self.request = Request(self.pool.url, data=b'200')
        self.handshakes = []
        self.failures = []
        resolve = socket.getaddrinfo

        def loopback(host, port, *a, **kw):
            if host == 'api.stepfun.com':
                self.assertEqual(port, 443)
                host, port = peer.server_address
            if host != '127.0.0.1':
                raise AssertionError('Test must not use external DNS')
            return resolve(host, port, *a, **kw)

        def handshake(context, sock, *, server_hostname):
            self.assertEqual(server_hostname, 'api.stepfun.com')
            self.assertTrue(context.check_hostname)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.handshakes.append(sock.gettimeout())
            if self.failures:
                raise self.failures.pop(0)
            return sock

        for mock in (patch('socket.getaddrinfo', side_effect=loopback),
                     patch.object(ssl.SSLContext, 'wrap_socket', handshake)):
            mock.start()
            self.addCleanup(mock.stop)

    def start_server(self, server):
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def test_one_redial_before_post_and_body_keeps_its_long_timeout(self):
        timings = {}
        self.failures = [TimeoutError()]
        with self.pool.open(self.request, timeout=80, timings=timings) as response:
            self.assertEqual(response.fp.raw._sock.gettimeout(), 80)
            self.assertIn(b'[DONE]', response.read())
        self.assertEqual(timings['step_connect_attempts'], 2)
        self.assertIn('step_redial', self.pool.server_timing(timings))
        self.assertLessEqual(self.handshakes[0], 4.5)
        self.assertLessEqual(self.handshakes[1], 8)
        self.assertEqual(self.peer.bodies, [b'200'])

    def test_dial_budget_is_shared_without_shortening_model_generation(self):
        clock = [100.]
        budgets = []
        def stall(context, sock, *, server_hostname):
            budgets.append(sock.gettimeout())
            if len(budgets) == 1:
                clock[0] += budgets[0]
                raise TimeoutError()
            return sock
        timings = {}
        with (patch('revon.seed_transport.monotonic', side_effect=lambda: clock[0]),
              patch.object(ssl.SSLContext, 'wrap_socket', stall),
              self.pool.open(self.request, timeout=6, timings=timings) as response):
            self.assertEqual(response.fp.raw._sock.gettimeout(), 6)
            response.read()
        self.assertEqual(budgets, [4.5, 1.5])
        self.assertEqual(timings['step_connection'], 'step_connect;dur=4500')
        self.assertEqual(self.peer.bodies, [b'200'])

    def test_account_change_and_idle_expiry_force_fresh_connections(self):
        for account, now, expected in [('a', 1, 1), ('a', 2, 1), ('b', 3, 2), ('b', 40, 3)]:
            with (patch('revon.seed_transport.monotonic', return_value=now),
                  self.pool.open(self.request, timeout=3, route=('', account)) as response):
                response.read()
            self.assertEqual(len(self.handshakes), expected)
        self.assertEqual(self.peer.bodies, [b'200'] * 4)

    def test_no_downgrade_or_retry_on_certificate_failure_and_no_third_dial(self):
        self.failures = [ssl.SSLCertVerificationError()]
        with self.assertRaises(URLError), self.pool.open(self.request, timeout=2):
            self.fail('bad certificate')
        self.assertEqual(len(self.handshakes), 1)
        self.failures = [ssl.SSLEOFError(), ConnectionResetError()]
        with self.assertRaises(URLError), self.pool.open(self.request, timeout=2):
            self.fail('broken connection')
        self.assertEqual(len(self.handshakes), 3)
        self.assertLessEqual(max(self.handshakes), 2)
        self.assertEqual(self.peer.bodies, [])

    def test_never_replay_after_post_or_follow_redirect(self):
        def drop(handler):
            self.peer.bodies.append(handler.rfile.read(int(handler.headers['Content-Length'])))
            handler.close_connection = True
        with (patch.object(Handler, 'do_POST', drop), self.assertRaises(RemoteDisconnected),
              self.pool.open(self.request, timeout=2)):
            self.fail('connection lost')
        with (self.assertRaises(PermissionError),
              self.pool.open(Request(self.pool.url, data=b'302'), timeout=2)):
            self.fail('no redirect')
        self.assertIsNone(self.pool.idle)
        self.assertEqual(self.peer.bodies, [b'200', b'302'])

    def test_gateway_only_reuses_a_terminated_stream_and_never_relays_peer_diagnostics(self):
        model = 'step-3.7-flash'
        cfg = GatewayConfig(upstream=PLAN_URL, api_key='test-only', models=[model], port=0,
                            wire='openai', upstream_wire='openai')
        server = serve(cfg)
        self.start_server(server)
        opener = build_opener(ProxyHandler({}))
        base = f'http://127.0.0.1:{server.server_port}/v1/chat/completions'
        body = json.dumps({'model': model, 'stream': True,
                           'messages': [{'role': 'user', 'content': 'test'}]}).encode()
        req = Request(base, data=body, headers={'Content-Type': 'application/json'})

        def answer(handler):
            self.peer.bodies.append(json.loads(handler.rfile.read(int(handler.headers['Content-Length']))))
            data = b'data: {"choices":[{"delta":{"reasoning":"r"},"finish_reason":"stop"}]}\n\n'
            if len(self.peer.bodies) != 2:
                data += b'data: [DONE]\n\n'
            handler.send_response(200)
            handler.send_header('Content-Type', 'text/event-stream')
            handler.send_header('Content-Length', str(len(data)))
            handler.send_header('Server-Timing', 'untrusted')
            handler.end_headers()
            handler.wfile.write(data)

        with patch.object(Handler, 'do_POST', answer):
            for connection in ('connect', 'reuse', 'connect'):
                with opener.open(req, timeout=3) as response:
                    timing = response.headers['Server-Timing']
                    self.assertRegex(timing, '^step_' + connection + r';dur=\d+, step_send;dur=\d+, step_headers;dur=\d+$')
                    self.assertIn(b'reasoning_content', response.read())
        self.assertEqual(len(self.handshakes), 2)
        self.assertEqual(len(self.peer.bodies), 3)
        self.assertTrue(all(p['stream_options']['include_usage'] for p in self.peer.bodies))
        for proxy, adapt in (('http://localhost:8000', True), ('', False)):
            cfg.proxy = proxy
            cfg.provider_options['adapt'] = adapt
            with patch('revon.gateway.open_upstream', side_effect=TimeoutError()) as fallback:
                with self.assertRaises(HTTPError) as err:
                    opener.open(req, timeout=3)
                err.exception.close()
                self.assertEqual(fallback.call_args.kwargs['proxy'], proxy)
        self.assertEqual(len(self.handshakes), 2)

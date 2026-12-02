"""Regression coverage for MiMo's scoped HTTP connection and timing metadata."""
import http.client
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from time import monotonic
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .cache_state import CacheWarmth
from .http_transport import RequestCancelled
from .model import HttpTransport, Provider
from .request_timing import coding_requests
from .seed_transport import MIMO_CHAT_URL, MimoTransport
from .test_seed_transport import Handler


class MimoTransportTests(unittest.TestCase):
    def test_resolves_each_proxy_route_without_retargeting_credentials(self):
        with patch('revon.seed_transport.proxy_bypass', return_value=False):
            with patch('revon.seed_transport.getproxies', return_value={'https': 'http://[::1]:18080'}):
                self.assertEqual(MimoTransport.route('account'), ('[::1]:18080', 'account'))
                self.assertEqual(MimoTransport.route('account', ''), ('', 'account'))
            for proxy in ('https://localhost', 'http://user:pass@localhost', 'http://localhost/a'):
                self.assertIsNone(MimoTransport.route('account', proxy))
        with patch('revon.seed_transport.proxy_bypass', return_value=True):
            self.assertEqual(MimoTransport.route('account', 'http://localhost'), ('', 'account'))
        pool = MimoTransport()
        self.addCleanup(pool.close)
        with patch('revon.seed_transport.HTTPSConnection') as factory:
            conn = pool._take(45, None, ('127.0.0.1:80', 'account'))
            factory.assert_called_once_with('127.0.0.1:80', timeout=45)
            conn.set_tunnel.assert_called_once_with('token-plan-cn.xiaomimimo.com', 443)
            with self.assertRaises(ValueError), pool.open(Request('https://elsewhere.invalid/', data=b'x'), timeout=1):
                self.fail('unexpected origin')
            factory.assert_called_once()

    def test_discards_idle_socket_after_route_change_or_buffered_tls_plaintext(self):
        pool = MimoTransport()
        self.addCleanup(pool.close)
        for old, new, pending in [(('proxy-a', 'same'), ('proxy-b', 'same'), 0),
                                  (('proxy-a', 'a'), ('proxy-a', 'b'), 0),
                                  (('', 'same'), ('', 'same'), 1)]:
            with self.subTest(old=old, new=new, pending=pending):
                idle = Mock()
                idle.sock.pending.return_value = pending
                pool.idle, pool.saved_at, pool.idle_route = idle, monotonic(), old
                with patch('revon.seed_transport.HTTPSConnection') as factory:
                    self.assertIs(pool._take(10, None, new), factory.return_value)
                idle.close.assert_called_once()

    def loopback(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.bodies = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        factory = patch('revon.seed_transport.HTTPSConnection', side_effect=lambda host, timeout:
                        http.client.HTTPConnection(*server.server_address, timeout=timeout))
        self.addCleanup(factory.stop)
        return server, factory.start()

    def test_scoped_desktop_reuses_connection_and_records_first_response_byte(self):
        server, factory = self.loopback()
        def answer(handler):
            server.bodies.append(handler.rfile.read(int(handler.headers['Content-Length'])))
            data = b'{"choices":[{"message":{"content":"ok"}}]}'
            handler.send_response(200)
            handler.send_header('Content-Length', str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
        events = []
        model = 'mimo-v2.6-flash'
        provider = Provider('mimo', MIMO_CHAT_URL.removesuffix('/chat/completions'), default_model=model)
        with (patch.object(Handler, 'do_POST', answer),
              patch('revon.model.warmth_store', return_value=CacheWarmth()),
              patch('revon.seed_transport.getproxies', return_value={}),
              coding_requests(lambda **event: events.append(event))):
            for _ in range(2):
                HttpTransport().complete(provider, model, [{'role': 'user', 'content': 'test'}])
        factory.assert_called_once()
        self.assertEqual(len(server.bodies), 2)
        self.assertEqual(server.bodies[0], server.bodies[1])
        self.assertTrue(events[0]['connection'].startswith('mimo_connect;'))
        self.assertEqual(events[1]['connection'], 'mimo_reuse;dur=0')
        for event in events:
            self.assertGreaterEqual(event['first_body_ms'], event['headers_ms'])
            self.assertGreaterEqual(event['elapsed_ms'], event['first_body_ms'])
            for key in ('connect_ms', 'send_ms', 'header_wait_ms', 'body_ms'):
                self.assertGreaterEqual(event[key], 0)

    def test_cancellation_and_peer_disconnect_never_replay_post(self):
        server, factory = self.loopback()
        pool = MimoTransport()
        self.addCleanup(pool.close)
        request = Request(MIMO_CHAT_URL, data=b'200')
        with pool.open(request, timeout=2) as response:
            response.read()
        received, release, cancel = threading.Event(), threading.Event(), threading.Event()
        def interrupt(handler):
            server.bodies.append(handler.rfile.read(int(handler.headers['Content-Length'])))
            received.set()
            release.wait(3)
            handler.close_connection = True
        errors = []
        def send():
            try:
                with pool.open(request, timeout=3, cancel_event=cancel):
                    pass
            except Exception as exc:
                errors.append(exc)
        with patch.object(Handler, 'do_POST', interrupt):
            worker = threading.Thread(target=send)
            worker.start()
            try:
                self.assertTrue(received.wait(2))
                cancel.set()
                worker.join(2)
            finally:
                release.set()
            self.assertFalse(worker.is_alive())
            self.assertIsInstance(errors[0], RequestCancelled)
            self.assertIsNone(pool.idle)
            with self.assertRaises(http.client.RemoteDisconnected), pool.open(request, timeout=2):
                self.fail('peer disconnected')
        self.assertEqual(factory.call_count, 2)
        self.assertEqual(server.bodies, [b'200'] * 3)
        self.assertIsNone(pool.idle)

    def test_overlapping_leases_have_independent_sockets_and_keep_one_idle(self):
        server, factory = self.loopback()
        pool = MimoTransport()
        self.addCleanup(pool.close)
        request = Request(MIMO_CHAT_URL, data=b'200')
        with pool.open(request, timeout=2) as first:
            with pool.open(request, timeout=2) as second:
                self.assertIsNot(first.fp.raw._sock, second.fp.raw._sock)
                second.read()
            held_idle = pool.idle
            first.read()
        self.assertIs(pool.idle, held_idle)
        with pool.open(request, timeout=2) as third:
            third.read()
        self.assertEqual(factory.call_count, 2)
        self.assertEqual(server.bodies, [b'200'] * 3)

    def test_request_ledger_classifies_and_preserves_provider_error_body(self):
        from .provider_requests import open_recorded
        self.loopback()
        pool = MimoTransport()
        self.addCleanup(pool.close)
        body = json.dumps({'error': {'message': 'x' * 1500, 'code': 'insufficient_quota'}}).encode()
        def reject(handler):
            handler.rfile.read(int(handler.headers['Content-Length']))
            handler.send_response(403)
            handler.send_header('Content-Length', str(len(body)))
            handler.end_headers()
            handler.wfile.write(body)
        req = Request(MIMO_CHAT_URL, data=b'200')
        with (patch.object(Handler, 'do_POST', reject),
              patch('revon.provider_requests._record') as record, self.assertRaises(HTTPError) as err,
              open_recorded(pool.open, req, home='test', provider_id='mimo',
                            base_url=MIMO_CHAT_URL, source='direct', timeout=2)):
            self.fail('budget exhausted')
        self.assertEqual(record.call_args.args[-1], 'balance')
        self.assertEqual(err.exception.read(), body)
        err.exception.close()
        self.assertIsNone(pool.idle)

    def test_gateway_reuses_configured_upstream_and_falls_back_for_unsupported_proxy(self):
        from .gateway import GatewayConfig, serve
        upstream, factory = self.loopback()
        seen = []
        def answer(handler):
            seen.append((handler.headers.get('Authorization'), handler.path))
            handler.rfile.read(int(handler.headers['Content-Length']))
            data = b'{"choices":[{"message":{"content":"ok"}}]}'
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/json')
            handler.send_header('Content-Length', str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
        model = 'mimo-v2.6-flash'
        cfg = GatewayConfig(upstream=MIMO_CHAT_URL.removesuffix('/chat/completions'),
                            port=0, api_key='loopback-test', models=[model], upstream_wire='openai')
        gateway = serve(cfg)
        self.addCleanup(gateway.server_close)
        self.addCleanup(gateway.shutdown)
        threading.Thread(target=gateway.serve_forever, daemon=True).start()
        body = json.dumps({'model': model, 'messages': [{'role': 'user', 'content': 'test'}]}).encode()
        request = Request(f'http://127.0.0.1:{gateway.server_port}/v1/chat/completions', data=body,
                          headers={'Content-Type': 'application/json', 'Authorization': 'Bearer client-test'})
        with patch.object(Handler, 'do_POST', answer):
            for _ in range(2):
                with urlopen(request, timeout=2) as response:
                    self.assertIn(b'"ok"', response.read())
            self.assertEqual(factory.call_count, 1)
            cfg.proxy = 'http://user:pass@localhost:8000'
            def fallback(req, *, timeout, proxy):
                self.assertEqual(proxy, cfg.proxy)
                self.assertEqual(req.full_url, MIMO_CHAT_URL)
                return urlopen(Request(f'http://127.0.0.1:{upstream.server_port}{req.selector}', data=req.data,
                                       headers=dict(req.header_items())), timeout=timeout)
            with (patch('revon.seed_transport.proxy_bypass', return_value=False),
                  patch('revon.gateway.open_upstream', side_effect=fallback) as called,
                  urlopen(request, timeout=2) as response):
                response.read()
                called.assert_called_once()
        self.assertEqual(seen, [('Bearer loopback-test', '/v1/chat/completions')] * 3)


if __name__ == '__main__':
    unittest.main()

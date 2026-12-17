"""Loopback-only HTTP shortcut in the desktop-to-gateway transport."""
import ssl
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPHandler, Request

from .http_transport import RequestCancelled, open_response
from .secret_http import loopback_opener


class LoopbackHTTPTests(unittest.TestCase):
    def test_only_plain_unproxied_loopback_is_selected(self):
        for host in ('127.0.0.1', 'localhost:1843', '[::1]:80'):
            self.assertIsNotNone(loopback_opener(Request('http://' + host + '/'), HTTPHandler()))
        for url in ('https://127.0.0.1', 'http://localhost.invalid/', 'http://127.0.0.1@example.invalid/',
                    'http://192.0.2.1', 'http://user@127.0.0.1', 'http://localhost:123456'):
            self.assertIsNone(loopback_opener(Request(url), HTTPHandler()))
        req = Request('http://example.invalid/test')
        req.set_proxy('127.0.0.1:8800', 'http')
        self.assertIsNone(loopback_opener(req, HTTPHandler()))

    def test_local_requests_skip_tls_keep_errors_cancel_and_never_follow_redirects(self):
        calls = []
        class Peer(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append(self.path)
                self.send_response(int(self.path[1:]))
                if self.path == '/302':
                    self.send_header('Location', '/200')
                self.end_headers()
                self.wfile.write(b'ok')

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(('127.0.0.1', 0), Peer) as peer:
            thread = threading.Thread(target=peer.serve_forever, args=(.02,), daemon=True)
            thread.start()
            url = 'http://127.0.0.1:%s/' % peer.server_port
            try:
                with patch.object(ssl.SSLContext, 'load_default_certs', side_effect=AssertionError('unexpected TLS')):
                    for event in (None, threading.Event()):
                        with open_response(Request(url+'200'), timeout=2, cancel_event=event) as response:
                            self.assertEqual(response.read(), b'ok')
                        with self.assertRaises(HTTPError) as caught:
                            with open_response(Request(url+'429'), timeout=2, cancel_event=event):
                                self.fail('expected a non-2xx error')
                        caught.exception.close()
                        self.assertEqual(caught.exception.code, 429)
                        with self.assertRaises(PermissionError):
                            with open_response(Request(url+'302'), timeout=2, cancel_event=event):
                                self.fail('redirect followed')
                    stopped = threading.Event()
                    stopped.set()
                    with self.assertRaises(RequestCancelled), open_response(
                            Request(url+'200'), timeout=2, cancel_event=stopped):
                        self.fail('cancelled request was sent')
            finally:
                peer.shutdown()
                thread.join(2)
        self.assertEqual(calls, ['/200', '/429', '/302'] * 2)

"""Exercise gateway admission, cancellation and shutdown over actual HTTP connections."""
import http.client
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from revon.gateway import GatewayConfig, serve
from revon.policy import Mode, Policy, ToolEffect
from revon.tools import ToolResult, ToolSpec, build_builtin_registry


class GatewayLoadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ws = Path(temp.name) / 'project'
        ws.mkdir()
        self.entered, self.release = threading.Event(), threading.Event()
        self.calls = 0

        def wait(args, ctx):
            self.calls += 1
            self.entered.set()
            self.release.wait(8)
            return ToolResult(True, 'finished')

        registry = build_builtin_registry()
        registry.register(ToolSpec('hold', '', wait), trusted=True, effect=ToolEffect.READ)
        self.cfg = GatewayConfig(port=0, upstream='http://127.0.0.1:1', gateway_token='local-test',
            workspace=str(ws), home=Path(temp.name) / 'home', registry=registry,
            policy=Policy(mode=Mode.ACCEPT_EDITS, workspace=ws, non_interactive=True))
        self.action = json.dumps({'run_id': 'holding', 'action_id': 'one', 'name': 'hold', 'arguments': {}}).encode()

    def start(self):
        self.server = serve(self.cfg)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.release.set)

    def request(self, path, body=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=5)
        try:
            connection.request('GET' if body is None else 'POST', path, body,
                               headers={'Authorization': 'Bearer local-test', 'Content-Type': 'application/json'})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), json.loads(response.read())
        finally:
            connection.close()

    def test_saturated_workers_preserve_health_cancellation_and_future_requests(self):
        self.cfg.MAX_HTTP_REQUESTS = 1
        self.start()
        with ThreadPoolExecutor(1) as workers:
            accepted = workers.submit(self.request, '/v1/tools/call', self.action)
            try:
                self.assertTrue(self.entered.wait(4))
                status, headers, body = self.request('/v1/models')
                self.assertEqual((status, headers.get('Retry-After'), body['execution_state']), (503, '1', 'not_started'))
                self.assertEqual(self.request('/health')[0], 200)
                status, _, receipt = self.request('/v1/runs/holding/actions/one')
                self.assertEqual((status, receipt['meta']['execution_state']), (200, 'running'))
                self.assertEqual(self.request('/v1/runs/holding/cancel', b'{}')[0], 200)
            finally:
                self.release.set()
            self.assertTrue(accepted.result(timeout=5)[2]['ok'])
        self.assertEqual(self.request('/v1/models')[0], 200)
        self.assertEqual(self.calls, 1)

    def test_body_budget_is_released_after_dispatch_and_size_rejection(self):
        self.cfg.MAX_BODY_BYTES = self.cfg.MAX_INFLIGHT_BODY_BYTES = len(self.action)
        self.start()
        with ThreadPoolExecutor(1) as workers:
            accepted = workers.submit(self.request, '/v1/tools/call', self.action)
            try:
                self.assertTrue(self.entered.wait(4))
                status, _, body = self.request('/v1/tools/call', self.action)
                self.assertEqual((status, body['execution_state']), (503, 'not_started'))
                self.assertEqual(self.request('/v1/runs/holding/cancel', b'{}')[0], 200)
                self.assertEqual(self.request('/v1/tools/call', self.action + b' ')[0], 413)
            finally:
                self.release.set()
            self.assertTrue(accepted.result(timeout=5)[2]['ok'])
        status, _, receipt = self.request('/v1/tools/call', self.action)
        self.assertEqual(status, 200)
        self.assertTrue(receipt['meta']['deduplicated'])
        self.assertEqual(self.calls, 1)

    def test_close_drains_an_accepted_action_before_closing_runtime(self):
        self.start()
        with patch.object(self.cfg, 'close_runtime', wraps=self.cfg.close_runtime) as cleanup, ThreadPoolExecutor(2) as workers:
            accepted = workers.submit(self.request, '/v1/tools/call', self.action)
            try:
                self.assertTrue(self.entered.wait(4))
                self.server.shutdown()
                closing = workers.submit(self.server.server_close)
                deadline = time.monotonic() + 2
                while self.server.socket.fileno() != -1 and time.monotonic() < deadline:
                    time.sleep(.005)
                self.assertEqual(self.server.socket.fileno(), -1)
                cleanup.assert_not_called()
            finally:
                self.release.set()
            self.assertTrue(accepted.result(timeout=5)[2]['ok'])
            closing.result(timeout=5)
            cleanup.assert_called_once()
        self.assertEqual(self.calls, 1)

    def test_open_keepalive_connections_bound_workers_and_are_closed_on_shutdown(self):
        self.cfg.MAX_HTTP_REQUESTS = self.cfg.CONTROL_CONNECTIONS = 1
        self.start()
        with ThreadPoolExecutor(1) as workers, ExitStack() as clients:
            for _ in range(2):
                client = http.client.HTTPConnection(*self.server.server_address, timeout=3)
                clients.callback(client.close)
                client.request('GET', '/health')
                reply = client.getresponse()
                self.assertEqual(reply.status, 200)
                reply.read()
            status, headers, body = self.request('/v1/tools/call', self.action)
            self.assertEqual((status, headers.get('Retry-After'), body['execution_state']), (503, '1', 'not_started'))
            self.assertEqual(self.calls, 0)
            self.server.shutdown()
            workers.submit(self.server.server_close).result(timeout=2)


if __name__ == '__main__':
    unittest.main()

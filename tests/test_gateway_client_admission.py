"""The desktop retries only a definite pre-dispatch refusal by its own local gateway."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.error

import test_gateway_load as fixtures


class ClientAdmissionTests(unittest.TestCase):
    setUp = fixtures.GatewayLoadTests.setUp
    start = fixtures.GatewayLoadTests.start
    request = fixtures.GatewayLoadTests.request

    def client(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'revon-gui'))
        self.addCleanup(sys.path.pop, 0)
        from revon_client import RevonGatewayClient
        self.cfg.MAX_HTTP_REQUESTS = 1
        self.start()
        return RevonGatewayClient('http://127.0.0.1:' + str(self.server.server_port), 'local-test')

    def busy_write(self, *, stop):
        client = self.client()
        from revon_client import open_response
        body = {'path': 'result.txt', 'content': 'once', 'append': True}
        waiting = threading.Event()

        class Signal(threading.Event):
            def wait(self, timeout=None):
                waiting.set()
                return super().wait(timeout)

        signal = Signal()
        with ThreadPoolExecutor(2) as pool, patch('revon_client.open_response', wraps=open_response) as sent:
            held = pool.submit(self.request, '/v1/tools/call', self.action)
            try:
                self.assertTrue(self.entered.wait(3))
                queued = pool.submit(client.call_tool, 'write_file', body, timeout=6, cancel_event=signal)
                self.assertTrue(waiting.wait(3))
                (signal if stop else self.release).set()
                result = queued.result(timeout=4)
            finally:
                self.release.set()
            self.assertTrue(held.result(timeout=3)[2]['ok'])
        target = Path(self.cfg.workspace) / 'result.txt'
        packets = [json.loads(call.args[0].data) for call in sent.call_args_list]
        if stop:
            self.assertEqual(len(packets), 1)
            self.assertFalse(target.exists())
            self.assertEqual(result['meta']['error_code'], 'cancelled')
            self.assertEqual(result['meta']['execution_state'], 'not_started')
        else:
            self.assertEqual(packets, [packets[0]] * 2)
            self.assertEqual(target.read_text(), 'once')
            self.assertTrue(result['ok'])
            for key in ('run_id', 'action_id'):
                self.assertEqual(result['meta'][key], packets[0][key])

    def test_capacity_becomes_available(self):
        self.busy_write(stop=False)

    def test_cancel_during_wait_never_resubmits(self):
        self.busy_write(stop=True)

    def test_desktop_forwards_frozen_plugin_context_and_keeps_older_client_signature(self):
        client = self.client()
        from revon_client import call_gateway_tool
        client.plugin_policy_version = 1
        scope = {'id': 'reader', 'tool': 'read', 'capability': 'workspace.read'}
        url = client.base_url + '/v1/tools/call'
        refusal = urllib.error.HTTPError(url, 503, 'busy',
            {'X-Keystone-Retryable': '1', 'Retry-After': '0'},
            io.BytesIO(b'{"error":{"type":"gateway_busy"},"execution_state":"not_started"}'))
        stop = threading.Event()
        with patch('revon_client.open_response', side_effect=[refusal, io.BytesIO(b'{"ok":true}')]) as opened:
            self.assertTrue(call_gateway_tool(client, 'read_file', {}, stop, plugin_context=scope)['ok'])
        first, retry = [json.loads(call.args[0].data) for call in opened.call_args_list]
        self.assertEqual(first, retry)
        self.assertEqual(first['plugin_context'], scope)

        class OlderClient:
            def call_tool(self, name, args, *, plugin_context):
                return plugin_context

        self.assertEqual(call_gateway_tool(OlderClient(), 'read_file', {}, stop, plugin_context=scope), scope)

    def test_only_confirmed_refusals_are_retried_within_deadline(self):
        client = self.client()
        from work_tools import invoke
        url = client.base_url + '/v1/tools/call'
        cases = [
            (503, 'gateway_busy', 'not_started', '1', '1', .2, 1, 'not_started'),
            (503, 'gateway_busy', 'not_started', '1', '0', 5, 3, 'not_started'),
            (503, 'upstream_error', 'not_started', '1', '0', 5, 1, 'unknown'),
            (503, 'gateway_busy', 'unknown', '1', '0', 5, 1, 'unknown'),
            (503, 'gateway_busy', 'not_started', '0', '0', 5, 1, 'unknown'),
            (500, 'gateway_busy', 'not_started', '1', '0', 5, 1, 'unknown'),
        ]
        for status, kind, state, retryable, wait, timeout, count, expected in cases:
            with self.subTest(case=(status, kind, state, retryable, wait, timeout)):
                def refuse(*args, **kwargs):
                    payload = json.dumps({'error': {'type': kind}, 'execution_state': state}).encode()
                    raise urllib.error.HTTPError(url, status, 'busy', {'X-Keystone-Retryable': retryable,
                        'Retry-After': wait}, io.BytesIO(payload))
                with patch('revon_client.open_response', side_effect=refuse) as sent:
                    result = invoke({}, lambda: client.call_tool('write_file', {}, timeout=timeout))
                self.assertEqual(sent.call_count, count)
                self.assertEqual(result['meta']['execution_state'], expected)
                self.assertTrue(result['meta']['action_id'])
                if expected == 'not_started':
                    self.assertEqual(result['meta']['error_code'], 'gateway_busy')
                    self.assertIs(result['meta']['retryable'], True)

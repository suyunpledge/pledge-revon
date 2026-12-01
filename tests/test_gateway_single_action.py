"""Long-running desktop tool bridges keep active grants and durable, scoped one-action receipts."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import threading
import unittest

import test_runtime_convergence as fixtures
from revon.policy import Mode, Policy, ToolEffect
from revon.tools import ToolResult, ToolSpec, build_builtin_registry


class SingleActionTests(unittest.TestCase):
    setUp = fixtures.RuntimeConvergenceTests.setUp
    gateway = fixtures.RuntimeConvergenceTests.gateway
    http = fixtures.RuntimeConvergenceTests.http

    def test_desktop_calls_pass_the_limit_without_evicting_multi_action_grants(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'revon-gui'))
        self.addCleanup(sys.path.pop, 0)
        from revon_client import RevonGatewayClient
        cfg, base = self.gateway(policy=Policy(mode=Mode.READ_ONLY, workspace=self.ws))
        cfg.MAX_ACTIVE_RUNS = 3
        client = RevonGatewayClient(base, self.gateway_key)
        self.addCleanup(client.secret_scope.close)
        multi = {'run_id': 'several', 'action_id': 'first', 'name': 'read_file', 'arguments': {'path': 'value.txt'}}
        self.assertTrue(self.http(base, '/v1/tools/call', multi)[1]['ok'])
        cfg.policy = Policy(mode=Mode.ACCEPT_EDITS, workspace=self.ws)
        first = client.call_tool('write_file', {'path': 'first.txt', 'content': 'once'})
        self.assertTrue(first['ok'], first)
        for _ in range(8):
            self.assertTrue(client.call_tool('read_file', {'path': 'value.txt'})['ok'])
        after = self.http(base, '/v1/tools/call', {**multi, 'action_id': 'next', 'name': 'write_file',
                          'arguments': {'path': 'value.txt', 'content': 'wrong'}})[1]
        self.assertFalse(after['ok'])
        self.assertEqual(self.path.read_text(), 'old')
        meta = first['meta']
        scope = client.secret_session
        receipt = f"/v1/runs/{meta['run_id']}/actions/{meta['action_id']}"
        body = {'name': 'write_file', 'arguments': {'path': 'first.txt', 'content': 'once'},
                'action_id': meta['action_id'], 'run_id': meta['run_id'], 'single_action': True}
        self.assertEqual(set(cfg._contexts), {'several'})
        # Recovery also works when there is no free live slot, including after a restart.
        for restart in (False, True):
            if restart:
                cfg.close_runtime()
            cfg.MAX_ACTIVE_RUNS = len(cfg._contexts)
            with self.subTest(restart=restart):
                self.assertEqual(self.http(base, receipt, scope=scope)[1]['meta']['event_id'], meta['event_id'])
                for bad in (None, 'f' * 32):
                    self.assertEqual(self.http(base, receipt, scope=bad)[0], 400)
                    self.assertEqual(self.http(base, '/v1/tools/call', body, scope=bad)[0], 400)
                self.assertEqual(self.http(base, '/v1/tools/call', {**body, 'action_id': 'another',
                                                                    'single_action': False}, scope=scope)[0], 400)
                code, duplicate = self.http(base, '/v1/tools/call', body, scope=scope)
                self.assertEqual(code, 200, duplicate)
                self.assertTrue(duplicate['meta']['deduplicated'])
                self.assertEqual(duplicate['meta']['event_id'], meta['event_id'])
                altered = {**body, 'arguments': {'path': 'first.txt', 'content': 'twice'}}
                self.assertEqual(self.http(base, '/v1/tools/call', altered, scope=scope)[1]['meta']['error_code'],
                                 'action_id_conflict')
        self.assertEqual((self.ws / 'first.txt').read_text(), 'once')

    def test_live_single_action_keeps_its_slot_and_its_cancellation(self):
        entered, release = threading.Event(), threading.Event()
        def wait(args, ctx):
            entered.set()
            if not ctx.cancellation.wait(5):
                raise RuntimeError('cancellation missed')
            release.wait(5)
            return ToolResult(True, 'observed cancellation')
        registry = build_builtin_registry()
        registry.register(ToolSpec('wait_control', '', wait), trusted=True, effect=ToolEffect.READ)
        cfg, base = self.gateway(registry=registry)
        cfg.MAX_ACTIVE_RUNS = 1
        scope = 'a' * 32
        body = {'name': 'wait_control', 'arguments': {}, 'run_id': 'holding',
                'action_id': 'one', 'single_action': True}
        with ThreadPoolExecutor(2) as pool:
            running = pool.submit(self.http, base, '/v1/tools/call', body, scope=scope)
            try:
                self.assertTrue(entered.wait(5))
                other = {**body, 'run_id': 'new', 'name': 'read_file', 'arguments': {'path': 'value.txt'}}
                self.assertEqual(self.http(base, '/v1/tools/call', other, scope=scope)[0], 400)
                self.assertEqual(self.http(base, '/v1/runs/holding/cancel', {}, scope='c' * 32)[0], 400)
                self.assertFalse(running.done())
                self.assertEqual(self.http(base, '/v1/runs/holding/cancel', {}, scope=scope)[0], 200)
                self.assertIn('holding', cfg._contexts)
            finally:
                release.set()
            self.assertEqual(running.result(timeout=5)[1]['content'], 'observed cancellation')
        self.assertTrue(self.http(base, '/v1/tools/call', other, scope=scope)[1]['ok'])

    def test_invalid_preflight_releases_slot_without_reassigning_its_identity(self):
        cfg, base = self.gateway()
        cfg.MAX_ACTIVE_RUNS = 1
        body = {'name': 'read_file', 'arguments': {'path': 'value.txt'}, 'run_id': 'reserved',
                'action_id': 'seen', 'single_action': True}
        scope = 'e' * 32
        self.assertEqual(self.http(base, '/v1/tools/call', {**body, 'plugin_context': {}}, scope=scope)[0], 400)
        self.assertEqual(self.http(base, '/v1/tools/call', body, scope=scope)[0], 409)
        self.assertTrue(self.http(base, '/v1/tools/call', {**body, 'run_id': 'fresh'}, scope=scope)[1]['ok'])

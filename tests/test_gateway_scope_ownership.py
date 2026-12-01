"""A protected run has the same owner for execution, observation and cancellation."""
from concurrent.futures import ThreadPoolExecutor
import threading
import unittest

import test_runtime_convergence as fixtures
from revon.policy import ToolEffect
from revon.tools import ToolResult, ToolSpec, build_builtin_registry


class RunOwnershipTests(unittest.TestCase):
    setUp = fixtures.RuntimeConvergenceTests.setUp
    gateway = fixtures.RuntimeConvergenceTests.gateway
    http = fixtures.RuntimeConvergenceTests.http

    def test_live_long_run_control_requires_its_scope_and_does_not_cancel_a_peer(self):
        started = {name: threading.Event() for name in ('first', 'second')}
        release = threading.Event()

        def wait(args, ctx):
            started[args['lane']].set()
            release.wait(8)
            return ToolResult(True, 'stopped' if ctx.cancellation.is_set() else 'finished')

        registry = build_builtin_registry()
        registry.register(ToolSpec('observe_lane', '', wait), trusted=True, effect=ToolEffect.READ)
        cfg, base = self.gateway(registry=registry)
        first, second = 'a' * 32, 'b' * 32
        body = {'name': 'observe_lane', 'action_id': 'observe'}
        with ThreadPoolExecutor(2) as pool:
            def submit(name, scope):
                return pool.submit(self.http, base, '/v1/tools/call',
                    {**body, 'arguments': {'lane': name}, 'run_id': name}, scope=scope)
            one, two = submit('first', first), submit('second', second)
            try:
                self.assertTrue(all(event.wait(5) for event in started.values()))
                for foreign in (second, None):
                    for path, data in [('actions/observe', None), ('events', None), ('cancel', {})]:
                        code, result = self.http(base, '/v1/runs/first/' + path, data, scope=foreign)
                        self.assertEqual(code, 400, result)
                self.assertFalse(cfg._contexts['first'].cancellation.is_set())
                self.assertEqual(self.http(base, '/v1/runs/first/actions/observe', scope=first)[0], 200)
                for _ in range(2):
                    self.assertEqual(self.http(base, '/v1/runs/first/cancel', {}, scope=first)[0], 200)
                code, events = self.http(base, '/v1/runs/first/events', scope=first)
                self.assertEqual(code, 200)
                self.assertEqual(sum(e['type'] == 'run_cancel_requested' for e in events['data']), 1)
            finally:
                release.set()
            self.assertEqual(one.result(timeout=5)[1]['content'], 'stopped')
            self.assertEqual(two.result(timeout=5)[1]['content'], 'finished')

    def test_second_gateway_recovers_only_owner_evidence_without_reserving_future_action_ids(self):
        live, first = self.gateway()
        scope, foreign = '1' * 32, '2' * 32
        body = {'name': 'write_file', 'run_id': 'shared', 'action_id': 'initial',
                'arguments': {'path': 'value.txt', 'content': '1', 'append': True}}
        status, initial = self.http(first, '/v1/tools/call', body, scope=scope)
        self.assertEqual(status, 200, initial)
        journal = live._contexts['shared'].session.path
        before = journal.read_bytes()
        self.assertNotIn(scope.encode(), before)
        recovered, other = self.gateway()
        recovered.MAX_ACTIVE_RUNS = 0
        for bad in (None, foreign):
            self.assertEqual(self.http(other, '/v1/runs/shared/events', scope=bad)[0], 400)
            self.assertEqual(self.http(other, '/v1/runs/shared/actions/initial', scope=bad)[0], 400)
            self.assertEqual(self.http(other, '/v1/tools/call', body, scope=bad)[0], 400)
        self.assertEqual(self.http(other, '/v1/runs/shared/cancel', {}, scope=scope)[0], 400)
        self.assertEqual(self.http(other, '/v1/runs/shared/events', scope=scope)[0], 200)
        _, receipt = self.http(other, '/v1/runs/shared/actions/initial', scope=scope)
        self.assertEqual(receipt['meta']['event_id'], initial['meta']['event_id'])
        _, duplicate = self.http(other, '/v1/tools/call', body, scope=scope)
        self.assertTrue(duplicate['meta']['deduplicated'])
        next_action = {**body, 'action_id': 'next'}
        _, denied = self.http(other, '/v1/tools/call', next_action, scope=scope)
        self.assertEqual(denied['meta']['error_code'], 'recovery_requires_new_run')
        self.assertEqual(journal.read_bytes(), before)
        self.assertEqual(recovered._contexts, {})
        self.assertEqual(recovered._secret_scopes, {})
        self.assertTrue(self.http(first, '/v1/tools/call', next_action, scope=scope)[1]['ok'])
        self.assertEqual(self.path.read_text(), 'old11')
        with journal.open('ab') as stream:
            stream.write(b'{"type":')
        torn = journal.read_bytes()
        self.assertEqual(self.http(other, '/v1/runs/shared/events', scope=foreign)[0], 400)
        self.assertEqual(journal.read_bytes(), torn)

    def test_unseen_scoped_run_control_never_reserves_an_active_slot_or_journal(self):
        cfg, base = self.gateway()
        for i in range(4):
            root = '/v1/runs/missing' + str(i)
            self.assertEqual(self.http(base, root + '/actions/noop', scope='d' * 32)[0], 404)
            self.assertEqual(self.http(base, root + '/events', scope='d' * 32)[1]['data'], [])
            self.assertEqual(self.http(base, root + '/cancel', {}, scope='d' * 32)[0], 400)
        self.assertEqual(cfg._contexts, {})
        self.assertEqual(cfg._secret_scopes, {})
        self.assertEqual(list((self.home / 'sessions' / 'gateway').glob('*.jsonl')), [])

    def test_recovery_of_legacy_unscoped_receipts_requires_gateway_authentication(self):
        owner, first = self.gateway()
        body = {'name': 'read_file', 'run_id': 'legacy', 'action_id': 'one',
                'arguments': {'path': 'value.txt'}}
        self.assertTrue(self.http(first, '/v1/tools/call', body)[1]['ok'])
        self.assertNotIn('scope_digest', owner._contexts['legacy'].session.meta)
        keyless, other = self.gateway(key='')
        self.assertEqual(self.http(other, '/v1/tools/call', body)[0], 503)
        self.assertEqual(keyless._contexts, {})
        self.assertTrue(self.http(other, '/v1/tools/call', {**body, 'run_id': 'fresh'})[1]['ok'])

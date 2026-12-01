"""The host rechecks live grants when a queued action is ready to dispatch."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Condition
import unittest
from unittest.mock import patch

import test_runtime_convergence as fixtures
from revon.execution import ExecutionContext
from revon.policy import Mode, Policy
from revon.runtime_lock import resource_lock


class DispatchPolicyTests(unittest.TestCase):
    setUp = fixtures.RuntimeConvergenceTests.setUp
    gateway = fixtures.RuntimeConvergenceTests.gateway
    http = fixtures.RuntimeConvergenceTests.http

    def queued_calls(self, base, bodies, update):
        arrived = set()
        condition = Condition()
        publish = ExecutionContext.publish

        def observe(ctx, kind, **fields):
            event = publish(ctx, kind, **fields)
            if kind == 'tool_started':
                with condition:
                    arrived.add(fields['action_id'])
                    condition.notify_all()
            return event

        with patch.object(ExecutionContext, 'publish', observe), ThreadPoolExecutor(len(bodies)) as pool:
            with resource_lock('workspace-write', self.ws):
                pending = [pool.submit(self.http, base, '/v1/tools/call', body) for body in bodies]
                with condition:
                    self.assertTrue(condition.wait_for(lambda: len(arrived) == len(bodies), timeout=10))
                update()
            return [job.result(timeout=10) for job in pending]

    def test_revoking_write_while_queued_still_allows_independent_reads(self):
        cfg, base = self.gateway()
        bodies = [{'run_id': f'run-{n}', 'action_id': f'edit-{n}', 'name': 'write_file',
                   'arguments': {'path': 'value.txt', 'content': str(n), 'append': True}} for n in range(8)]
        def revoke():
            cfg.policy = replace(cfg.policy, mode=Mode.READ_ONLY)
            status, result = self.http(base, '/v1/tools/call',
                                       {'name': 'read_file', 'arguments': {'path': 'value.txt'}})
            self.assertEqual(status, 200)
            self.assertTrue(result['ok'])
        for status, result in self.queued_calls(base, bodies, revoke):
            self.assertEqual(status, 200)
            self.assertEqual((result['meta']['authorization'], result['meta']['execution_state']),
                             ('deny', 'not_started'))
        cfg.policy = replace(cfg.policy, mode=Mode.ACCEPT_EDITS)
        replay = self.http(base, '/v1/tools/call', bodies[0])[1]
        self.assertTrue(replay['meta']['deduplicated'])
        self.assertFalse(replay['ok'])
        self.assertEqual(self.path.read_text(), 'old')

    def test_revoking_plugin_while_queued_leaves_other_tools_available(self):
        cfg, base = self.gateway(policy=Policy(mode=Mode.BYPASS, workspace=self.ws))
        plugin = {'id': 'reports', 'tool': 'save_note', 'capability': 'repo.write', 'fingerprint': 'a'*64,
                  'workspace': str(self.ws), 'session': 'report-notes'}
        body = {'run_id': 'notes', 'action_id': 'save', 'name': 'write_file', 'plugin_context': plugin,
                'arguments': {'path': str(self.path), 'content': 'plugin'}}
        ordinary = {'run_id': 'editor', 'action_id': 'edit', 'name': 'write_file',
                    'arguments': {'path': 'separate.txt', 'content': 'editor'}}
        def revoke():
            cfg.policy = replace(cfg.policy, deny=('plugin:reports:save_note',))
        (status, denied), (_, allowed) = self.queued_calls(base, [body, ordinary], revoke)
        self.assertEqual(status, 200)
        self.assertEqual(denied['meta']['execution_state'], 'not_started')
        self.assertTrue(denied['meta']['plugin_policy_checked'])
        self.assertFalse(denied['ok'])
        self.assertTrue(allowed['ok'], allowed)
        self.assertEqual(self.path.read_text(), 'old')
        self.assertEqual((self.ws / 'separate.txt').read_text(), 'editor')

    def test_old_run_cannot_gain_a_plugin_grant_added_after_it_started(self):
        cfg, base = self.gateway(policy=Policy(mode=Mode.BYPASS, workspace=self.ws, deny=('repo.write',)))
        first = {'run_id': 'original', 'name': 'read_file', 'arguments': {'path': 'value.txt'}}
        self.assertTrue(self.http(base, '/v1/tools/call', first)[1]['ok'])
        cfg.policy = replace(cfg.policy, deny=())
        body = {'run_id': 'original', 'name': 'write_file', 'arguments': {'path': str(self.path), 'content': 'new'},
                'plugin_context': {'id': 'reports', 'tool': 'save_note', 'capability': 'repo.write',
                                   'fingerprint': 'b'*64, 'workspace': str(self.ws), 'session': 'notes'}}
        self.assertFalse(self.http(base, '/v1/tools/call', body)[1]['ok'])
        self.assertEqual(self.path.read_text(), 'old')
        self.assertTrue(self.http(base, '/v1/tools/call', {**body, 'run_id': 'updated'})[1]['ok'])
        self.assertEqual(self.path.read_text(), 'new')

    def test_approval_applies_once_and_expires_if_host_policy_changes_while_waiting(self):
        cfg, base = self.gateway(policy=Policy(mode=Mode.DEFAULT, workspace=self.ws, non_interactive=False))
        approvals = []
        def approve(name, args, cancel):
            approvals.append(args['content'])
            if len(approvals) == 2:
                cfg.policy = replace(cfg.policy, mode=Mode.READ_ONLY)
            return True
        cfg.action_executor.approver = approve
        def save(content):
            return self.http(base, '/v1/tools/call', {'run_id': 'manual', 'name': 'write_file',
                'arguments': {'path': 'value.txt', 'content': content}})[1]
        self.assertTrue(save('approved')['ok'])
        denied = save('withdrawn')
        self.assertFalse(denied['ok'])
        self.assertEqual(denied['meta']['execution_state'], 'not_started')
        self.assertEqual(self.path.read_text(), 'approved')
        self.assertEqual(approvals, ['approved', 'withdrawn'])

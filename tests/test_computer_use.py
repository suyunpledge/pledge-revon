"""Observe/act contracts and real native controls in an owned hidden window."""
import copy
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
from revon.gateway import GatewayConfig, serve
from revon.execution import ActionExecutor, ActionRequest, create_execution_context

from revon.computer_use import ComputerSession, register_computer_tools
from revon.computer_win32 import WindowsControlDriver
from revon.tools import ToolRegistry, ToolContext
from revon.policy import Policy, Mode


class Driver:
    target_id = 'fixture-window'
    def __init__(self):
        self.text, self.inputs, self.fail_after, self.fail_observe = '', [], False, False
    def observe(self):
        if self.fail_observe: raise TimeoutError('capture unavailable')
        return {'elements': [{'ref': 'edit', 'text': self.text, 'actions': ['type_text']}]}
    def act(self, ref, action, text):
        self.inputs.append(text); self.text = text
        if self.fail_after: raise TimeoutError('input receipt lost')


class ComputerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.driver = Driver()
        self.session = ComputerSession(self.driver, approve=lambda *a: True)
        self.registry = ToolRegistry(); register_computer_tools(self.registry)
        self.ctx = self.context()

    def context(self, mode=Mode.ACCEPT_EDITS, attached=True):
        ctx = ToolContext(Policy(workspace=Path(self.tmp.name), mode=mode, allow=('computer_observe',)), Path(self.tmp.name),
                          extras={'computer': self.session} if attached else {}, cancellation=threading.Event())
        self.addCleanup(ctx.secret_scope.close)
        return ctx

    def observe(self, ctx=None):
        result = self.registry.invoke('computer_observe', {}, ctx or self.ctx)
        self.assertTrue(result.ok, result.error)
        return json.loads(result.content)

    def act(self, observation, ctx=None, **extra):
        return self.registry.invoke('computer_act', {'observation_id': observation['observation_id'],
            'ref': 'edit', 'action': 'type_text', 'text': 'hello', **extra}, ctx or self.ctx)

    def test_observe_act_returns_fresh_state_and_consumes_ref(self):
        observation = self.observe()
        result = self.act(observation)
        self.assertTrue(result.ok, result.error)
        after = json.loads(result.content)
        self.assertNotEqual(after['observation_id'], observation['observation_id'])
        self.assertEqual(after['state']['elements'][0]['text'], 'hello')
        self.assertFalse(self.act(observation).ok)
        self.assertEqual(self.driver.inputs, ['hello'])

    def test_background_menu_pages_keep_late_save_action_inline_and_single_use(self):
        rows = [{'ref': f'uia:100.{i}.200', 'name': '菜单项' * 9,
                 'class': 'menu_item', 'actions': ['click']} for i in range(60)]
        rows[-1]['name'] = '保存'
        calls = []
        captures = []

        @contextmanager
        def controls():
            captures.append(1)
            def dispatch(ref, action, text, before_input):
                before_input()
                calls.append((ref, action))
            yield {'elements': rows}, dispatch

        self.driver.background_controls = controls
        self.registry = ToolRegistry()
        register_computer_tools(self.registry, background=True)
        self.ctx.extras['artifact_inline_limit'] = 900
        page = self.observe()
        first_id = page['observation_id']
        seen = list(page['state']['elements'])
        while 'next_offset' in page:
            result = self.registry.invoke('computer_observe', {'offset': page['next_offset']}, self.ctx)
            self.assertTrue(result.ok, result.error)
            self.assertLessEqual(len(result.content), 900)
            page = json.loads(result.content)
            self.assertEqual(page['observation_id'], first_id)
            seen.extend(page['state']['elements'])
        self.assertEqual(seen, rows)
        self.assertEqual(len(captures), 1)
        args = {'observation_id': page['observation_id'], 'ref': seen[-1]['ref'], 'action': 'click'}
        receipt = self.registry.invoke('computer_act', args, self.ctx)
        self.assertTrue(receipt.ok, receipt.error)
        self.assertLessEqual(len(receipt.content), 900)
        self.assertIn('next_offset', json.loads(receipt.content))
        self.assertFalse(self.registry.invoke('computer_act', args, self.ctx).ok)
        self.assertEqual(calls, [(rows[-1]['ref'], 'click')])

    def test_background_pages_are_pinned_and_never_extend_approval_lifetime(self):
        from contextlib import nullcontext
        rows = [{'ref': 'row-' + str(i), 'actions': ['click']} for i in range(20)]
        self.driver.background_controls = lambda: nullcontext(({'elements': rows}, None))
        self.registry = ToolRegistry()
        register_computer_tools(self.registry, background=True)
        self.ctx.extras['artifact_inline_limit'] = 600
        self.session.clock = lambda: 0
        # Seed sometimes serializes both optional first-page fields explicitly.
        initial = self.registry.invoke('computer_observe', {'offset': 0, 'observation_id': ''}, self.ctx)
        self.assertTrue(initial.ok, initial.error)
        first = json.loads(initial.content)
        args = {'offset': first['next_offset'], 'observation_id': first['observation_id']}
        rows[args['offset']]['ref'] = 'newly-arrived'
        page = self.registry.invoke('computer_observe', args, self.ctx)
        self.assertTrue(page.ok)
        row = json.loads(page.content)['state']['elements'][0]
        self.assertEqual(row['ref'], 'row-' + str(args['offset']))
        rejected = self.registry.invoke('computer_act', {'observation_id': first['observation_id'],
                                        'ref': row['ref'], 'action': 'click'}, self.ctx)
        self.assertEqual(rejected.meta['error_code'], 'stale_observation')
        self.observe()
        self.assertEqual(self.registry.invoke('computer_observe', args, self.ctx).meta['error_code'], 'stale_observation')
        fresh = self.observe()
        self.session.clock = lambda: self.session.ttl + 1
        args.update(offset=fresh['next_offset'], observation_id=fresh['observation_id'])
        self.assertEqual(self.registry.invoke('computer_observe', args, self.ctx).meta['error_code'], 'stale_observation')

    def test_page_size_accounts_for_unicode_escapes_and_cursor_digit_boundaries(self):
        from types import SimpleNamespace
        rows = [{'ref': str(i), 'name': '会话 "a"\n', 'actions': ['click']} for i in range(105)]
        state = {'state': {'elements': rows}, 'input_mode': 'background'}
        ctx = SimpleNamespace(secret_scope=SimpleNamespace(protect=lambda value: value), extras={})
        def encoded_page(offset, end):
            page = {**state, 'state': {'elements': rows[offset:end]}, 'offset': offset}
            if end < len(rows):
                page['next_offset'] = end
            return json.dumps(page, ensure_ascii=False, separators=(',', ':'))
        for offset, end in ((0, 9), (0, 10), (95, 99), (95, 100), (95, 105)):
            for delta in (0, -1):
                with self.subTest(offset=offset, end=end, delta=delta):
                    ctx.extras['artifact_inline_limit'] = len(encoded_page(offset, end)) + delta
                    receipt = ComputerSession._receipt(ctx, state, offset)
                    self.assertEqual(receipt, encoded_page(offset, end + delta))

    def test_stale_state_and_expiry_do_not_send_input(self):
        observation = self.observe(); self.driver.text = 'external edit'
        self.assertEqual(self.act(observation).meta['error_code'], 'stale_observation')
        self.session.clock = lambda: 0
        observation = self.observe(); self.session.clock = lambda: 100
        self.assertFalse(self.act(observation).ok)
        self.assertFalse(self.driver.inputs)

    def test_background_trace_reports_state_reverted_after_dispatch_without_replay(self):
        @contextmanager
        def controls():
            def dispatch(ref, action, text, before_input):
                before_input()
                self.driver.inputs.append(ref)
                return 'toggle_readback'
            # The provider briefly saw "on"; the application has since toggled it back.
            yield {'elements': [{'ref': 'check', 'class': 'checkbox', 'name': 'private label',
                                'actions': ['click'], 'checked': 0}]}, dispatch

        self.driver.background_controls = controls
        self.registry = ToolRegistry()
        register_computer_tools(self.registry, background=True)
        state = self.observe()
        args = {'ref': 'check', 'action': 'click', 'observation_id': state['observation_id']}
        result = self.registry.invoke('computer_act', args, self.ctx)
        self.assertEqual(result.meta['execution_state'], 'unknown')
        step = result.meta['control_trace']
        self.assertTrue(step['dispatched'])
        self.assertEqual((step['before'], step['after']), ({'checked': 0}, {'checked': 0}))
        self.assertTrue({'queue', 'approval', 'revalidate', 'dispatch_readback', 'observe_after'} <= step['phases_ms'].keys())
        self.assertNotIn('private label', json.dumps(step))
        denied = self.registry.invoke('computer_act', args, self.ctx)
        self.assertEqual(denied.meta['error_code'], 'stale_observation')
        self.assertFalse(denied.meta['control_trace']['dispatched'])
        self.assertEqual(self.driver.inputs, ['check'])

    def test_private_text_witness_never_published_and_late_overwrite_is_unknown(self):
        import hashlib
        digest = hashlib.sha256(b'other value').hexdigest()
        @contextmanager
        def controls():
            def dispatch(ref, action, text, before_input):
                before_input()
                self.driver.inputs.append(text)
            yield {'elements': [{'ref': 'edit', 'class': 'edit', 'actions': ['type_text']}],
                   '_value_digests': {'edit': digest}}, dispatch
        self.driver.background_controls = controls
        self.registry = ToolRegistry()
        register_computer_tools(self.registry, background=True)
        state = self.observe()
        self.assertNotIn(digest, json.dumps(state))
        result = self.act(state)
        self.assertEqual(result.meta['execution_state'], 'unknown')
        self.assertNotIn('hello', json.dumps(result.as_dict()))
        self.assertEqual(self.driver.inputs, ['hello'])

    def test_stateful_receipt_requires_current_ref_role_and_final_evidence(self):
        initial = {'ref': 'option', 'class': 'radio_button', 'selected': False, 'actions': ['click']}
        for final in (None, {**initial, 'class': 'list_item', 'selected': True},
                      {k: v for k, v in initial.items() if k != 'selected'}):
            with self.subTest(final=final):
                captures = iter([[initial], [initial], [final] if final else []])
                writes = []
                @contextmanager
                def controls():
                    def dispatch(ref, action, text, before_input):
                        before_input()
                        writes.append(ref)
                        return 'select_readback'
                    yield {'elements': next(captures)}, dispatch
                self.driver.background_controls = controls
                observation = self.session.observe(self.ctx, background=True)
                args = {'ref': 'option', 'action': 'click', 'observation_id': json.loads(observation.content)['observation_id']}
                result = self.session.act(args, self.ctx, background=True)
                self.assertEqual(result.meta['execution_state'], 'unknown')
                self.assertEqual(self.session.act(args, self.ctx, background=True).meta['error_code'], 'stale_observation')
                self.assertEqual(writes, ['option'])

    def test_missing_final_private_witness_is_unknown_even_if_edit_still_listed(self):
        import hashlib
        initial = {'elements': [{'ref': 'edit', 'class': 'edit', 'actions': ['type_text']}],
                   '_value_digests': {'edit': hashlib.sha256(b'old').hexdigest()}}
        for final in ({'elements': initial['elements']}, {**initial, '_value_digests': {}}):
            with self.subTest(final_fields=list(final)):
                snapshots = iter((initial, initial, final))
                @contextmanager
                def controls():
                    def dispatch(ref, action, text, before_input):
                        before_input()
                    yield next(snapshots), dispatch
                self.driver.background_controls = controls
                state = json.loads(self.session.observe(self.ctx, background=True).content)
                result = self.session.act({'ref': 'edit', 'action': 'type_text', 'text': 'new',
                    'observation_id': state['observation_id']}, self.ctx, background=True)
                self.assertEqual(result.meta['execution_state'], 'unknown')
                self.assertTrue(result.meta['control_trace']['dispatched'])

    def test_button_can_close_form_while_noop_selection_must_still_be_observable(self):
        for evidence, role, should_dispatch in (('dispatched_with_post_observation', 'button', True),
                                                ('already_in_state', 'radio_button', False)):
            with self.subTest(evidence=evidence):
                row = {'ref': 'target', 'class': role, 'selected': True, 'actions': ['click']}
                captures = iter([[row], [row], []])
                @contextmanager
                def controls():
                    def dispatch(ref, action, text, before_input):
                        if should_dispatch:
                            before_input()
                        return evidence
                    yield {'elements': next(captures)}, dispatch
                self.driver.background_controls = controls
                state = json.loads(self.session.observe(self.ctx, background=True).content)
                result = self.session.act({'ref': 'target', 'action': 'click', 'observation_id': state['observation_id']},
                                          self.ctx, background=True)
                self.assertEqual(result.ok, should_dispatch)
                self.assertEqual(result.meta['control_trace']['dispatched'], should_dispatch)
                if should_dispatch:
                    self.assertEqual(result.meta['verification'], evidence)
                else:
                    self.assertEqual(result.meta['error_code'], 'stale_observation')

    def test_revocation_at_dispatch_stops_post_action_reads_and_replay(self):
        from unittest.mock import Mock
        observed = self.observe()
        self.driver.observe = Mock(wraps=self.driver.observe)
        self.driver.act = Mock(side_effect=lambda *_: self.session.revoke())
        result = self.act(observed)
        self.assertEqual(result.meta['execution_state'], 'unknown')
        self.assertEqual(result.meta['error_code'], 'cancelled_after_dispatch')
        self.driver.observe.assert_called_once()  # pre-dispatch revalidation only
        self.assertFalse(self.act(observed).ok)
        self.driver.act.assert_called_once()

    def test_withdrawn_grant_cannot_publish_a_receipt_or_a_new_ref(self):
        from unittest.mock import patch
        def revoke_during_serialization(*args):
            self.session.revoke()
            return 'stale private receipt'

        ref = self.observe()
        with patch.object(self.session, '_receipt', side_effect=revoke_during_serialization):
            result = self.act(ref)
        self.assertEqual(result.meta['error_code'], 'cancelled_after_dispatch')
        self.assertEqual(result.meta['execution_state'], 'unknown')
        self.assertFalse(result.content)
        self.assertNotIn(self.ctx.secret_scope, self.session._observations)
        self.assertEqual(self.driver.inputs, ['hello'])

        fresh = ComputerSession(self.driver)
        with patch.object(fresh, '_receipt', side_effect=lambda *_: fresh.revoke() or 'stale private receipt'):
            result = fresh.observe(self.ctx)
        self.assertEqual(result.meta['error_code'], 'cancelled')
        self.assertFalse(result.content)
        self.assertNotIn(self.ctx.secret_scope, fresh._observations)

    def test_approval_denial_and_change_during_approval(self):
        observation = self.observe(); self.session.approve = None
        self.assertEqual(self.act(observation).meta['error_code'], 'approval_required')
        observation = self.observe()
        def change(*args): self.driver.text = 'changed'; return True
        self.session.approve = change
        self.assertEqual(self.act(observation).meta['error_code'], 'stale_observation')
        self.assertFalse(self.driver.inputs)

    def test_approval_past_observation_lifetime_does_not_dispatch(self):
        self.session.clock = lambda: 0
        observation = self.observe()
        def approve(*_):
            self.session.clock = lambda: self.session.ttl + 1
            return True
        self.session.approve = approve
        self.assertEqual(self.act(observation).meta['error_code'], 'stale_observation')
        self.assertEqual(self.driver.inputs, [])

    def test_background_revocation_while_resolving_pattern_stops_dispatch(self):
        from contextlib import nullcontext
        prepared, release = threading.Event(), threading.Event()

        def dispatch(ref, action, text, before_input):
            prepared.set()
            if not release.wait(5):
                raise TimeoutError('fixture was not released')
            before_input()
            self.driver.act(ref, action, text)

        self.driver.background_controls = lambda: nullcontext((self.driver.observe(), dispatch))
        registry = ToolRegistry()
        register_computer_tools(registry, background=True, approve=lambda *_: True)
        observation = json.loads(registry.invoke('computer_observe', {}, self.ctx).content)
        args = {'observation_id': observation['observation_id'], 'ref': 'edit',
                'action': 'type_text', 'text': 'must not reach the window'}
        results = []
        worker = threading.Thread(target=lambda: results.append(registry.invoke('computer_act', args, self.ctx)))
        worker.start()
        try:
            self.assertTrue(prepared.wait(5))
            self.session.revoke()
        finally:
            release.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(results[0].meta['execution_state'], 'not_started')
        self.assertFalse(registry.invoke('computer_act', args, self.ctx).ok)
        self.assertEqual(self.driver.inputs, [])

    def test_policy_and_missing_host_never_send_input(self):
        for mode in (Mode.READ_ONLY, Mode.PLAN):
            ctx = self.context(mode)
            observation = self.observe(ctx)
            self.assertFalse(self.act(observation, ctx).ok)
        missing = self.context(attached=False)
        self.assertFalse(self.registry.invoke('computer_observe', {}, missing).ok)
        self.assertFalse(self.driver.inputs)

    def test_cancel_before_dispatch_and_after_dispatch(self):
        observation = self.observe(); self.ctx.cancellation.set()
        self.assertFalse(self.act(observation).ok)
        self.assertFalse(self.driver.inputs)
        self.ctx.cancellation.clear(); observation = self.observe()
        original = self.driver.act
        def cancelled(*args): original(*args); self.ctx.cancellation.set()
        self.driver.act = cancelled
        result = self.act(observation)
        self.assertEqual(result.meta['execution_state'], 'unknown')
        self.assertEqual(self.driver.inputs, ['hello'])

    def test_input_or_post_observation_failure_never_replays(self):
        for failure in ('input', 'capture'):
            with self.subTest(failure=failure):
                self.driver.fail_observe = False; self.driver.fail_after = False
                observation = self.observe()
                if failure == 'input': self.driver.fail_after = True
                else:
                    original = self.driver.act
                    def fail_capture(*args): original(*args); self.driver.fail_observe = True
                    self.driver.act = fail_capture
                result = self.act(observation)
                self.assertEqual(result.meta['execution_state'], 'unknown')
                count = len(self.driver.inputs)
                self.assertFalse(self.act(observation).ok)
                self.assertEqual(len(self.driver.inputs), count)

    def test_scope_isolation_and_other_lane_invalidated_after_input(self):
        other = self.context()
        one, two = self.observe(), self.observe(other)
        self.assertFalse(self.act(one, other).ok)
        two = self.observe(other)
        self.assertTrue(self.act(one).ok)
        self.assertFalse(self.act(two, other).ok)
        self.assertEqual(self.driver.inputs, ['hello'])

    def test_concurrent_reuse_has_only_one_input(self):
        observation = self.observe(); results = []
        workers = [threading.Thread(target=lambda: results.append(self.act(observation))) for _ in range(3)]
        for worker in workers: worker.start()
        for worker in workers: worker.join(5)
        self.assertEqual(sum(r.ok for r in results), 1)
        self.assertEqual(self.driver.inputs, ['hello'])

    def test_bad_ref_and_action_are_not_guessed(self):
        for extra in ({'ref': 'unknown'}, {'action': 'shell'}, {'text': '\0'}):
            self.assertFalse(self.act(self.observe(), **extra).ok)
        self.assertFalse(self.driver.inputs)

    def test_revocation_during_approval_blocks_input(self):
        observation = self.observe()
        def revoke(*args): self.session.revoke(); return True
        self.session.approve = revoke
        self.assertEqual(self.act(observation).meta['error_code'], 'capability_revoked')
        self.assertFalse(self.registry.invoke('computer_observe', {}, self.ctx).ok)
        self.assertFalse(self.driver.inputs)

    def test_real_gateway_scope_and_capability_revocation(self):
        cfg = GatewayConfig(upstream='http://127.0.0.1:1', port=0,
            home=Path(self.tmp.name) / 'control', workspace=self.tmp.name,
            registry=self.registry, policy=self.ctx.policy, computer=self.session, gateway_token='test-key')
        server = serve(cfg)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        def call(name, args, run, scope='a'*32):
            req = urllib.request.Request('http://127.0.0.1:' + str(server.server_address[1]) + '/v1/tools/call',
                data=json.dumps({'name': name, 'arguments': args, 'run_id': run}).encode(),
                headers={'Authorization': 'Bearer test-key', 'Content-Type': 'application/json',
                         'X-Keystone-Secret-Scope': scope})
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as response:
                return json.loads(response.read())
        try:
            observation = json.loads(call('computer_observe', {}, 'observe-run')['content'])
            args = {'observation_id': observation['observation_id'], 'ref': 'edit', 'action': 'type_text', 'text': 'HTTP'}
            self.assertFalse(call('computer_act', args, 'other-run', 'b'*32)['ok'])
            result = call('computer_act', args, 'act-run')
            self.assertTrue(result['ok'], result)
            self.assertTrue(result['meta']['action_id'])
            observation = json.loads(call('computer_observe', {}, 'observe-run')['content'])
            args['observation_id'] = observation['observation_id']
            cfg.computer = None
            revoked = call('computer_act', args, 'act-run')
            self.assertFalse(revoked['ok'])
            self.assertEqual(self.driver.inputs, ['HTTP'])
        finally:
            server.shutdown(); server.server_close(); thread.join(5)
            for ctx in cfg._contexts.values(): ctx.session.close()


@unittest.skipUnless(os.name == 'nt', 'Windows native controls')
class NativeControlTests(unittest.TestCase):
    def test_real_observe_type_click_and_stale_geometry(self):
        # A private hidden fixture: no global input, foreground changes or user apps.
        u = c.WinDLL('user32', use_last_error=True)
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
            c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.CreateWindowExW.restype = w.HWND
        u.DestroyWindow.argtypes = [w.HWND]
        parent = u.CreateWindowExW(0, 'Static', 'revon private computer fixture', 0, 0,0,300,200,None,None,None,None)
        self.assertTrue(parent)
        try:
            edit = u.CreateWindowExW(0, 'Edit', '', 0x40000000, 10,10,180,25,parent,None,None,None)
            button = u.CreateWindowExW(0, 'Button', 'Toggle', 0x40000003, 10,50,150,25,parent,None,None,None)
            self.assertTrue(edit and button)
            driver = WindowsControlDriver(parent, os.getpid())
            with self.assertRaises(ValueError): WindowsControlDriver(parent, os.getpid()+1)
            state = driver.observe()
            self.assertEqual(len(state['elements']), 2)
            driver.act(str(edit), 'type_text', 'revon 中文验证')
            driver.act(str(button), 'click')
            after = driver.observe()
            self.assertEqual(next(r['text'] for r in after['elements'] if r['ref'] == str(edit)), 'revon 中文验证')
            self.assertEqual(next(r['checked'] for r in after['elements'] if r['ref'] == str(button)), 1)
            with tempfile.TemporaryDirectory() as tmp:
                registry = ToolRegistry(); register_computer_tools(registry)
                computer = ComputerSession(driver, approve=lambda *a: True)
                ctx = create_execution_context(home=Path(tmp)/'control', workspace=tmp, registry=registry,
                    policy=Policy(workspace=Path(tmp), mode=Mode.ACCEPT_EDITS, allow=('computer_observe',)),
                    capabilities={'computer': computer})
                try:
                    executor = ActionExecutor()
                    observed = executor.execute(ctx, ActionRequest('computer_observe', {}))
                    observation = json.loads(observed.content)
                    written = executor.execute(ctx, ActionRequest('computer_act', {
                        'observation_id': observation['observation_id'], 'ref': str(edit),
                        'action': 'type_text', 'text': 'Journal-linked 中文'}))
                    self.assertEqual(written.outcome, 'succeeded', written.error)
                    self.assertEqual(written.meta['verification'], 'post_observation')
                    self.assertEqual(next(r['text'] for r in json.loads(written.content)['state']['elements'] if r['ref'] == str(edit)), 'Journal-linked 中文')
                    self.assertEqual(sum(e.type == 'tool_completed' for e in ctx.session.replay()), 2)
                finally: ctx.session.close(); ctx.secret_scope.close()
        finally: u.DestroyWindow(parent)
        with self.assertRaises(ValueError): driver.observe()


if __name__ == '__main__': unittest.main()

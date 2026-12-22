"""Effect evidence is local, single-use and tied to the originally authorized control."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'revon-gui'))
from computer_runtime import ComputerLane
from revon.computer_use import ComputerSession
from revon.computer_effects import Feedback, confirm_named, matches
from revon.execution import ActionExecutor, ActionRequest
from revon.session import Session
from revon.policy import Policy
from revon.secrets import SecretScope


class Form:
    target_id = 'fixture:form'

    def __init__(self):
        self.ops = []
        self.value = ''
        self.checked = 0
        self.no_effect = self.replace = self.after_save = False
        self.feedback = None

    @contextmanager
    def watch_effect(self, feedback):
        self.feedback = feedback
        try:
            yield True
        finally:
            self.feedback = None

    @contextmanager
    def background_controls(self):
        digest = hashlib.sha256(self.value.encode()).hexdigest()
        rows = [dict(ref='a', name='Name', actions=['type_text'], **{'class':'edit'}),
                dict(ref='b', name='Enable', checked=self.checked, actions=['click'], **{'class':'checkbox'}),
                dict(ref='c', name='Delete' if self.replace and self.checked else 'Apply',
                     actions=['click'], **{'class':'button'})]
        if self.after_save:
            rows.append(dict(ref='d', name='Saved', actions=['click']))
        yield dict(elements=rows, _value_revision=digest, _value_digests={'a':digest}), self.dispatch

    def dispatch(self, ref, action, text, before_input):
        before_input()
        self.ops.append(ref)
        self.feedback.notify({'a':0x800E, 'b':0x800A, 'c':0x8002}[ref])
        if ref == 'a':
            if not self.no_effect:
                self.value = text
        elif ref == 'b':
            if not self.no_effect:
                self.checked ^= 1
            return 'toggle_readback'
        else:
            self.after_save = not self.no_effect
            return 'dispatched_with_post_observation'


class EffectsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.scope = SecretScope()
        self.addCleanup(self.scope.close)
        self.driver = Form()
        self.session = ComputerSession(self.driver)
        self.decisions = []
        self.cancel = threading.Event()
        self.deny = None
        def approve(target, args, frame, cancel):
            self.decisions.append(args['ref'])
            return args['ref'] != self.deny
        self.lane = ComputerLane(self.session, rows=[], selection=None, consent=False, environment={},
            scope=self.scope, workspace=Path(tmp.name), home=Path(tmp.name)/'state', cancel=self.cancel,
            policy=Policy(workspace=Path(tmp.name)), input_mode='background', clicks=True, approve=approve)
        observed = self.lane.call('computer_observe', {})
        self.args = dict(observation_id=json.loads(observed['content'])['observation_id'],
            action='type_text', ref='a', text='private sample',
            then=[dict(ref='b', action='click', expect={'state':'checked'}),
                  dict(ref='c', action='click', expect={'state':'appeared','name':'Saved'})])

    def act(self):
        return self.lane.call('computer_act', self.args)

    def test_step_empty_id_placeholder_is_only_a_fresh_read(self):
        initial = self.lane.call('computer_observe', {'observation_id': '{}'})
        self.assertTrue(initial['ok'], initial)
        self.assertTrue(json.loads(initial['content'])['observation_id'])
        self.assertFalse(self.lane.call('computer_observe', {'offset': 1, 'observation_id': '{}'})['ok'])
        self.assertFalse(self.lane.call('computer_act', {'observation_id':'{}', 'ref':'c', 'action':'click'})['ok'])
        self.assertEqual(self.driver.ops, [])

    def test_delayed_prompt_is_read_after_unchanged_invoke_without_a_second_click(self):
        from unittest.mock import patch
        snapshot = self.driver.background_controls
        self.driver.no_effect = True
        appeared = threading.Event()

        @contextmanager
        def controls():
            with snapshot() as (state, dispatch):
                if appeared.is_set():
                    state['elements'][1]['name'] = '请完成人机验证'
                yield state, dispatch

        self.driver.background_controls = controls
        args = dict(observation_id=self.args['observation_id'], ref='c', action='click')
        with patch('revon.computer_effects.Feedback.wait', side_effect=lambda *a, **kw: appeared.set()) as wait:
            result = self.lane.call('computer_act', args)
        wait.assert_called_once()
        self.assertEqual(result['meta']['error_code'], 'human_verification_required')
        self.assertEqual(result['meta']['execution_state'], 'unknown')
        self.assertEqual(self.driver.ops, ['c'])

    def test_handoff_after_first_effect_stops_sequence_and_rejects_stale_replay(self):
        snapshot = self.driver.background_controls

        @contextmanager
        def controls():
            with snapshot() as (state, dispatch):
                if self.driver.ops:
                    state['elements'][1]['name'] = '请完成人机验证'
                yield state, dispatch

        self.driver.background_controls = controls
        result = self.act()
        self.assertFalse(result['ok'])
        self.assertEqual(result['meta']['error_code'], 'human_verification_required')
        self.assertEqual(result['meta']['execution_state'], 'unknown')
        self.driver.background_controls = snapshot
        self.assertFalse(self.act()['ok'])
        self.assertFalse(self.lane.call('computer_observe', {})['ok'])
        self.assertEqual(self.driver.ops, ['a'])
        self.assertEqual(self.decisions, ['a'])
        # No automatic resume on disappearing prompts. A fresh grant is independent.
        fresh = ComputerSession(self.driver)
        self.assertTrue(fresh.observe(self.lane.ctx.tool_context(), background=True).ok)

    def test_verified_steps_use_fresh_refs_and_no_cloud_frames(self):
        actions = next(t['function'] for t in self.lane.schemas() if t['function']['name']=='computer_act')
        self.assertIn('then', actions['parameters']['properties'])
        result = self.act()
        self.assertTrue(result['ok'], result)
        self.assertEqual(self.driver.ops, ['a', 'b', 'c'])
        self.assertEqual(self.decisions, self.driver.ops)
        self.assertEqual(result['meta']['verification'], 'named_effect_readback')
        self.assertNotIn('private sample', str(result))
        steps = result['meta']['sequence']['completed']
        self.assertEqual(len(steps), 3)
        self.assertTrue(all(r['verified'] and r['event_hits']==1 for r in steps))
        self.assertFalse(self.act()['ok'])
        self.assertEqual(len(self.driver.ops), 3)

    def test_false_event_alone_never_proves_value_or_toggle(self):
        self.driver.no_effect = True
        result = self.act()
        self.assertFalse(result['ok'])
        self.assertEqual(result['meta']['execution_state'], 'unknown')
        self.assertEqual(self.driver.ops, ['a'])
        obs = self.lane.call('computer_observe', {})
        result = self.lane.call('computer_act', dict(ref='b', action='click',
            observation_id=json.loads(obs['content'])['observation_id']))
        self.assertFalse(result['ok'])
        self.assertEqual(result['meta']['execution_state'], 'unknown')
        self.assertEqual(self.driver.ops, ['a', 'b'])

    def test_no_replay_after_rejection_or_changed_later_target(self):
        self.deny = 'b'
        result = self.act()
        self.assertFalse(result['ok'])
        self.assertEqual(result['meta']['sequence']['stopped_at'], 2)
        self.assertEqual(result['meta']['execution_state'], 'unknown')
        self.assertEqual(self.decisions, ['a','b'])
        self.assertFalse(self.act()['ok'])
        self.assertEqual(self.driver.ops, ['a'])

    def test_identity_must_match_even_when_ref_remains(self):
        self.driver.replace = True
        self.assertFalse(self.act()['ok'])
        self.assertEqual(self.driver.ops, ['a','b'])
        self.assertEqual(self.driver.ops, self.decisions)

    def change_on_toggle(self, value):
        original = self.driver.dispatch
        def toggle(ref, *args, **kwargs):
            verification = original(ref, *args, **kwargs)
            if ref == 'b':
                self.driver.value = value
            return verification
        self.driver.dispatch = toggle

    def test_toggle_that_erases_earlier_value_cannot_continue_to_submit(self):
        self.change_on_toggle('')
        result = self.act()
        self.assertFalse(result['ok'])
        self.assertEqual(self.driver.ops, ['a','b'])
        first = result['meta']['sequence']['completed'][0]
        self.assertTrue(first['invalidated'])
        self.assertFalse(first['verified'])
        self.assertEqual(self.decisions, self.driver.ops)
        self.assertFalse(self.act()['ok'])

    def test_intervening_manual_value_on_a_later_field_is_preserved(self):
        self.change_on_toggle('local-only change')
        self.args = dict(self.args['then'][0], observation_id=self.args['observation_id'],
                         then=[dict(ref='a',action='type_text',text='override')])
        result = self.act()
        self.assertFalse(result['ok'])
        self.assertEqual(self.driver.value, 'local-only change')
        self.assertEqual(self.driver.ops, ['b'])
        audit = self.lane.ctx.session.path.read_text(encoding='utf8')
        for s in ('local-only change', hashlib.sha256(b'local-only change').hexdigest(), '_value_digests'):
            self.assertNotIn(s, audit + json.dumps(result))

    def test_new_executor_reads_durable_result_without_repeating_action(self):
        ctx = self.lane.ctx
        first = {k:v for k,v in self.args.items() if k != 'then'}
        request = ActionRequest('computer_act',first)
        original = self.lane.executor.execute(ctx, request)
        self.assertTrue(original.as_dict()['ok'])
        self.assertFalse(ctx.session.load_history)
        self.assertIsNone(ctx.session._fh)
        recovered = ActionExecutor().execute(ctx,request)
        self.assertTrue(recovered.meta['deduplicated'])
        conflict = ActionExecutor().execute(ctx, ActionRequest('computer_act',
            dict(first,text='different'),action_id=request.action_id))
        self.assertEqual(conflict.meta['error_code'],'action_id_conflict')
        self.assertEqual(self.driver.ops,['a'])
        full = Session(ctx.session.path)
        self.addCleanup(full.close)
        full.open()
        self.assertEqual(len(full.events),4)
        self.assertEqual([e.ordinal for e in full.events],list(range(1,5)))
        self.assertEqual([e.type for e in ctx.session.replay_action(ctx.run.run_id,request.action_id)],
                         ['tool_started','tool_completed'])
        self.assertEqual(list(ctx.session.replay_action('other',request.action_id)),[])

    def test_partial_log_and_unrelated_corruption_still_block_dispatch(self):
        ctx = self.lane.ctx
        ctx.publish('tool_started',action_id='pending',tool='computer_act')
        ctx.session.close()
        with ctx.session.path.open('a',encoding='utf8') as f:
            f.write('{bad json}\n')
        self.assertEqual(ActionExecutor().query(ctx,'pending')['meta']['execution_state'],'unknown')
        with self.assertRaises(ValueError):
            self.lane.executor.execute(ctx,ActionRequest('computer_act',
                {k:v for k,v in self.args.items() if k!='then'}))
        self.assertFalse(self.driver.ops)

    def test_journal_keeps_each_boundary_durable_and_repairs_a_torn_tail(self):
        import os
        ctx = self.lane.ctx
        before = len(list(ctx.session.replay()))
        with patch('revon.session.os.fsync', wraps=os.fsync) as synced:
            self.assertTrue(self.act()['ok'])
        self.assertEqual(synced.call_count, 6)  # each of three steps starts and finishes durably
        self.assertIsNone(ctx.session._fh)
        ctx.session.open()
        self.addCleanup(ctx.session.close)
        with ctx.session.path.open('ab') as log:
            log.write(b'{"type":"tool_started","ordinal":')
        ctx.publish('test_end')
        rows = list(ctx.session.replay())
        self.assertEqual(len(rows), before + 7)
        self.assertEqual([r.ordinal for r in rows], list(range(len(rows))))
        self.assertEqual(rows[-1].type,'test_end')
        self.assertEqual(len(list(ctx.session.path.parent.glob('*.incomplete-*'))), 1)

    def test_failure_to_sync_intent_never_dispatches(self):
        ctx = self.lane.ctx
        request = ActionRequest('computer_act', {k:v for k,v in self.args.items() if k!='then'})
        with patch('revon.session.os.fsync', side_effect=OSError('test sync failure')):
            with self.assertRaises(OSError):
                self.lane.executor.execute(ctx, request)
        self.assertFalse(self.driver.ops)
        self.assertEqual(ActionExecutor().query(ctx,request.action_id)['meta']['execution_state'],'unknown')

    def test_synced_append_reads_peers_larger_than_tail_buffer(self):
        ctx = self.lane.ctx
        ctx.session.open()
        self.addCleanup(ctx.session.close)
        peer = Session(ctx.session.path,load_history=False)
        self.addCleanup(peer.close)
        large = peer.append_synced('test_peer',blob='x'*80000)
        ours = ctx.session.append_synced('test_after_peer')
        self.assertEqual(ours.ordinal,large.ordinal+1)

    def test_preflight_rejects_duplicate_target_invalid_condition_and_unverified_middle(self):
        for tail in [[{'ref':'a','action':'type_text','text':'duplicate'}],
                     [{'ref':'b','action':'click','expect':{'state':'unchecked'}}],
                     [{'ref':'c','action':'click'}, {'ref':'b','action':'click'}],
                     [{'ref':'c','action':'click','expect':{'state':'appeared','name':'Name'}}],
                     [{'ref':'b','action':'click'}]*6]:
            self.args['then'] = tail
            self.assertFalse(self.act()['ok'])
            self.assertFalse(self.decisions)
            self.assertFalse(self.driver.ops)

    def test_no_proof_for_plain_button_without_postcondition(self):
        self.args['then'] = [dict(ref='c',action='click')]
        result = self.act()
        self.assertTrue(result['ok'],result)
        self.assertFalse(result['meta']['effect']['verified'])

    def test_effect_filter_before_input_and_incomplete_trees(self):
        feedback = Feedback('toggle',self.cancel)
        feedback.notify(0x800A)
        feedback.armed = True
        feedback.notify(0x800E)
        self.assertEqual(feedback.hits,0)
        feedback.notify(0x800A)
        self.assertTrue(feedback.wake.is_set())
        for tree in [dict(elements=[]),dict(elements=[{'name':'other'}],truncated=True)]:
            self.assertFalse(matches(dict(state='disappeared',name='Apply'),tree,'a'))


class StableEffectTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.feedback = Feedback('appeared',threading.Event())
        self.feedback.wait = self.wait

    def wait(self, seconds, **kwargs):
        self.now += max(.001,seconds)

    def confirm(self, status, action='appeared'):
        def read():
            rows = [dict(ref='other', name='Other')]
            ref = status(self.now)
            if ref:
                rows.append(dict(ref=ref, name='Ready'))
            return dict(state=dict(elements=rows))
        return confirm_named(read,dict(state=action,name='Ready'),self.feedback,
                             clock=lambda:self.now, timeout=.4)

    def test_transient_presence_absence_and_reused_name_never_confirm(self):
        with self.assertRaises(RuntimeError):
            self.confirm(lambda t:'a' if t<.032 else None)
        self.now = 0
        with self.assertRaises(RuntimeError):
            self.confirm(lambda t:None if t<.032 else 'a','disappeared')
        self.now = 0
        with self.assertRaises(RuntimeError):
            self.confirm(lambda t:str(t))

    def test_silent_provider_can_still_confirm_and_no_event_alone_is_proof(self):
        self.confirm(lambda t:'a' if t>=.1 else None)
        self.assertGreaterEqual(self.now,.15)
        self.assertEqual(self.feedback.hits,0)
        self.feedback.armed = True
        self.feedback.notify(0x800C)
        self.assertEqual(self.feedback.hits,1)
        with self.assertRaises(RuntimeError):
            self.confirm(lambda t:None)

    def test_direct_signal_only_advances_first_read_never_shortens_confirmation(self):
        probe = Mock(return_value=True)
        search = Mock(return_value=False)
        with patch('revon.computer_effects.time.perf_counter',side_effect=lambda:self.now):
            self.feedback.probe_name(lambda n,r:(search,probe),dict(state='appeared',name='Ready'),'a')
        self.assertEqual(self.feedback.probes,1)
        self.assertEqual(self.feedback.direct_probes,1)
        self.assertEqual(self.feedback.reads,0)
        self.confirm(lambda t:'a')
        self.assertGreaterEqual(self.feedback.reads,2)
        self.assertGreaterEqual(self.feedback.confirm_gap_ms,50)

    def test_fast_rename_probe_never_proves_a_false_or_fleeting_signal(self):
        with patch('revon.computer_effects.time.perf_counter',side_effect=lambda:self.now):
            self.feedback.probe_name(lambda n,r:(lambda:False,lambda:True),dict(state='appeared',name='Ready'),'a')
        start=self.now
        with self.assertRaises(RuntimeError):
            self.confirm(lambda t:'a' if t-start<.032 else None)

    def test_missing_button_is_not_proof_of_named_disappearance(self):
        direct = Mock(return_value=False)
        search = Mock(side_effect=[True,True,False])
        with patch('revon.computer_effects.time.perf_counter',side_effect=lambda:self.now):
            self.feedback.probe_name(lambda n,r:(search,direct),dict(state='disappeared',name='Ready'),'a')
        self.assertEqual(search.call_count,3)
        direct.assert_not_called()
        self.confirm(lambda t:None,'disappeared')
        self.assertGreaterEqual(self.feedback.confirm_gap_ms,50)

    def test_probe_failure_falls_back_to_window_and_window_event_wakes_early(self):
        direct = Mock(side_effect=RuntimeError('control was replaced'))
        search = Mock(side_effect=[False,True])
        with patch('revon.computer_effects.time.perf_counter',side_effect=lambda:self.now):
            self.feedback.probe_name(lambda n,r:(search,direct),dict(state='appeared',name='Ready'),'a')
        self.assertEqual(search.call_count,2)
        self.assertEqual(direct.call_count,1)
        feedback = Feedback('appeared',threading.Event())
        feedback.armed = True
        feedback.wait = lambda *a: feedback.notify(0x800C)
        direct = Mock()
        search = Mock(side_effect=[False,True])
        feedback.probe_name(lambda n,r:(search,direct),dict(state='appeared',name='Ready'),'a')
        direct.assert_not_called()
        self.assertEqual(search.call_count,2)

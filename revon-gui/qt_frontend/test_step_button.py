"""Step button echoes must never turn into claims of verified effects."""
from contextlib import contextmanager
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest

from computer_runtime import ComputerLane
from revon.computer_use import ComputerSession
from revon.policy import Policy
from revon.secrets import SecretScope
from revon_client import ChatMessage, CompletionResult
from . import conversation, step_work


BUTTON = {'ref': 'uia:12', 'name': 'Start', 'class': 'button', 'actions': ['click']}
CLICK = {'observation_id': 'v1', 'ref': 'uia:12', 'action': 'click', 'expect': {'state': 'clicked'}}


def observed(*rows, mode='background'):
    content = dict(observation_id='v1', input_mode=mode, state={'elements': list(rows)})
    return step_work.button_observation('window', dict(ok=True, content=json.dumps(content),
                                       meta={'execution_state': 'completed'}))


class StepButtonTests(unittest.TestCase):
    def test_repair_only_redundant_button_echo_on_same_grant(self):
        for expect in ({'state': 'clicked'}, {'state': 'clicked', 'name': 'Start'}):
            args = dict(CLICK, expect=expect)
            result = step_work.adapt_button_click(args, 'window', observed(BUTTON))
            self.assertEqual(result, {k: v for k, v in args.items() if k != 'expect'})
            self.assertEqual(args['expect'], expect)
        for view in (None, observed(BUTTON, BUTTON), observed(BUTTON, mode='foreground'),
                     observed(dict(BUTTON, enabled=False)), observed(dict(BUTTON, selected=True)),
                     observed(dict(BUTTON, checked=0)), observed(dict(BUTTON, expand_state=1)),
                     observed({**BUTTON, 'class': 'checkbox'})):
            self.assertIs(step_work.adapt_button_click(CLICK, 'window', view), CLICK)
        view = observed(BUTTON)
        self.assertIs(step_work.adapt_button_click(CLICK, 'other', view), CLICK)
        for change in ({'expect': {'state': 'appeared', 'name': 'Saved'}},
                       {'expect': {'state': 'clicked', 'name': 'Saved'}},
                       {'expect': {'state': 'clicked', 'extra': True}},
                       {'expect': {'state': 'checked'}}, {'action': 'type_text'},
                       {'ref': 'uia:99'}, {'observation_id': 'expired'}):
            args = dict(CLICK, **change)
            self.assertIs(step_work.adapt_button_click(args, 'window', view), args)

    def test_only_terminal_step_eligible_and_prior_checks_preserved(self):
        view = observed(BUTTON)
        intermediate = dict(CLICK, then=[{'ref': 'last', 'action': 'click'}])
        self.assertIs(step_work.adapt_button_click(intermediate, 'window', view), intermediate)
        last = {k:v for k,v in CLICK.items() if k != 'observation_id'}
        batch = dict(CLICK, ref='other', expect={'state':'checked'}, then=[last])
        result = step_work.adapt_button_click(batch, 'window', view)
        self.assertEqual(result['expect'], batch['expect'])
        self.assertNotIn('expect', result['then'][0])
        self.assertIn('expect', batch['then'][0])

    def test_native_lane_authorizes_normalized_click_and_never_replays(self):
        for enabled, allowed, channel in [(True, True, 'service'), (True, False, 'service'),
                                          (False, True, 'service'), (True, True, 'mcp')]:
            with self.subTest(step=enabled, allowed=allowed, channel=channel):
                self.run_lane(enabled, allowed, channel)

    def run_lane(self, enabled, allowed, channel):
        invoked, approvals, receipts, authorizations = [], [], [], []
        class Driver:
            target_id = 'window'

            @contextmanager
            def background_controls(self):
                def dispatch(ref, action, text, before_input):
                    before_input()
                    invoked.append(ref)
                    return 'dispatched_with_post_observation'
                rows = [BUTTON] if not invoked else []
                yield {'elements': rows}, dispatch

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        scope = SecretScope()
        self.addCleanup(scope.close)
        session = ComputerSession(Driver())
        self.addCleanup(session.revoke)
        cancel = Event()
        def approve(target, args, frame, token):
            approvals.append(args)
            return allowed
        lane = ComputerLane(session, rows=[], selection=None, environment={}, consent=False, scope=scope,
                            workspace=root, home=root/'home', policy=Policy(workspace=root), cancel=cancel,
                            clicks=True, approve=approve, input_mode='background')
        local = {fn['function']['name']:(fn,(channel,fn['function']['name'],session.grant_id))
                 for fn in lane.schemas()}
        original = json.dumps(local, ensure_ascii=False)
        wire = []
        def dispatch(target, args, token):
            return lane.call(target[1], args)

        class Client:
            def list_tools(self, **kw):
                return []

            def stream_chat(self, messages, *, tools, **kw):
                wire.append(tools)
                if len(wire)==1:
                    name, args = 'computer_observe', {}
                elif len(wire)==2:
                    obs = json.loads(json.loads(messages[-1].content)['content'])
                    name, args = 'computer_act', dict(CLICK, observation_id=obs['observation_id'])
                else:
                    return CompletionResult('finished')
                return CompletionResult('', tool_calls=[{'type':'function', 'id':str(len(wire)),
                    'function':{'name':name, 'arguments':json.dumps(args)}}])

        messages = [ChatMessage('user','Operate selected window')]
        conversation.run(Client(), messages, model='step-3.7-flash', step_plan=enabled,
                         effort='low', cancel=cancel, chunk=lambda _:None, checkpoint=lambda _:None,
                         status=lambda _:None, next_round=lambda:None, mcp=(local, dispatch),
                         authorize=lambda n,a,c:authorizations.append(a), receipt=lambda n,r:receipts.append(r))
        self.assertEqual(json.dumps(local, ensure_ascii=False), original)
        self.assertEqual(len(receipts), 2)
        adapted = enabled and channel == 'service'
        last = receipts[-1]
        self.assertEqual('expect' not in authorizations[1], adapted)
        self.assertEqual('step_adapter' in last['meta'], adapted)
        self.assertEqual(invoked, [BUTTON['ref']] if adapted and allowed else [])
        self.assertEqual(len(approvals), int(adapted))
        if approvals:
            self.assertNotIn('expect', approvals[0])
        self.assertEqual(last['ok'], adapted and allowed)
        if last['ok']:
            self.assertFalse(last['meta']['effect']['verified'])
        self.assertIn('clicked', messages[-2].tool_calls[0]['function']['arguments'])
        fn = next(r['function'] for r in wire[0] if r['function']['name']=='computer_act')
        self.assertEqual('省略 expect' in fn['description'], adapted)
        props = fn['parameters']['properties']
        self.assertNotIn('clicked', props['expect']['properties']['state']['enum'])
        self.assertEqual(props['expect'], props['then']['items']['properties']['expect'])

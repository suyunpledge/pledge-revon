import copy
import threading
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from revon_client import ChatMessage, CompletionResult
from . import work_acceptance as a
from .local_tool_runtime import ToolFailure
from .pixel_restore import bound_arguments, restore
from .selection_pixels import save_selection, sidecar, verify


class PixelRestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cancel = threading.Event()
        src, target = self.root / 'a.png', self.root / 'b.png'
        im = Image.new('RGBA', (7, 6), (32, 54, 76, 255))
        im.save(src)
        original = sha256(src.read_bytes()).hexdigest()
        mask_hash = save_selection(sidecar(target), Image.new('L', (1, 1), 255),
                                   (2, 3, 3, 4), im.size, original)
        im.putpixel((2, 3), (0, 0, 0, 255))
        im.putpixel((1, 2), (32, 54, 76, 128))
        im.save(target)
        digest = sha256(target.read_bytes()).hexdigest()
        self.state = dict(editing=True, requirements=[{'kind':'outside','text':'选区外不变'}],
                          last_pixel_failure={'coordinates': [[1, 2]], 'changed_target_sha256': digest},
                          edit=dict(source=str(src), target=str(target), mask=str(sidecar(target)),
                                    before=original, after='0'*64, mask_hash=mask_hash))
        self.msg = '继续。只把 (1, 2) 这个像素恢复成原图的值，其他像素不变。'

    def parse(self, text):
        return a.open_checks([ChatMessage('user', '旧任务', work_checks=copy.deepcopy(self.state)),
                              ChatMessage('user', text)])

    def test_intent_and_failure_must_agree(self):
        for text in ('继续。不要把 (1, 2) 这个像素恢复成原图的值。', '继续。核验 (1, 2)。',
                     '继续。只把 (1, 2) 这个像素恢复成原图的值吗？'):
            self.assertNotIn('pixel_request', self.parse(text))
        s = self.parse(self.msg)
        self.assertEqual([r['kind'] for r in s['requirements']], ['outside', 'pixel'])
        with self.assertRaises(ValueError):
            bound_arguments(s, {'x': 2, 'y': 2})
        with self.assertRaises(ValueError):
            bound_arguments(s, {'x': 1, 'y': 2, 'destination':'elsewhere'})

    def test_exact_alpha_edit_and_idempotent_readback(self):
        s = self.parse(self.msg)
        args = bound_arguments(s, {'x': 1, 'y': 2})
        output = restore(self.root, args, self.cancel)
        change = output['pixel_change']
        self.assertEqual(change['before'], [32, 54, 76, 128])
        self.assertEqual(change['after'], [32, 54, 76, 255])
        self.assertFalse(change['reused'])
        self.assertTrue(restore(self.root, args, self.cancel)['pixel_change']['reused'])
        self.assertTrue(verify(self.root, dict(source=args['source'], target=output['files'][0]),
                               self.cancel)['pixel_audit']['matches'])
        self.assertEqual(sha256(Path(args['target']).read_bytes()).hexdigest(), args['target_sha256'])
        Image.new('RGBA', (7, 6)).save(output['files'][0])
        with self.assertRaises(ToolFailure):
            restore(self.root, args, self.cancel)

    def test_short_followups_bind_only_the_unique_failed_point(self):
        self.state['last_pixel_failure']['different'] = 1
        for text in ('修好刚才发现的那个像素', '把它修好。', '帮我修一下', 'Fix the mismatched pixel.'):
            with self.subTest(text=text):
                state = self.parse(text)
                self.assertEqual(state['pixel_request'], [1, 2])
                args = bound_arguments(state, {})
                self.assertEqual((args['x'], args['y']), (1, 2))
                self.assertIn('上次选区外差异', state['prior_evidence'])
                with self.assertRaises(ValueError):
                    bound_arguments(state, {'x': 1})
        for text in ('只看看刚才的问题，别改。', '请帮我修复这个表格', '怎么修好刚才发现的那个像素？',
                     '修好刚才发现的那个像素吗？', '先别修好刚才发现的那个像素。'):
            self.assertNotIn('pixel_request', self.parse(text) or {})
        self.assertTrue(self.parse('只看看刚才的问题，别改。')['observe_only'])
        self.assertIsNone(self.parse('检查一下有没有软件更新'))

    def test_ambiguous_short_request_asks_then_binds_explicit_choice(self):
        self.state['last_pixel_failure'].update(different=2, coordinates=[[1, 2], [4, 5]])
        asked = self.parse('把它修好')
        self.assertNotIn('pixel_request', asked)
        for xy in ('(1, 2)', '(4, 5)'):
            self.assertIn(xy, asked['pixel_question'])
        self.state = asked
        self.assertIn('pixel_question', self.parse('(6, 6)'))
        chosen = self.parse('(4, 5)')
        self.assertEqual(chosen['pixel_request'], [4, 5])
        self.assertNotIn('pixel_question', chosen)
        self.state['last_pixel_failure']['coordinates'] = [[1, 2]]
        self.assertNotIn('pixel_request', self.parse('修一下'))

    def test_model_can_propose_a_contextual_repair_without_changing_the_artifact(self):
        from .conversation import run
        from .visual_tools import tools
        self.state['last_pixel_failure']['different'] = 1
        history = [ChatMessage('user', '核验', work_checks=self.state), ChatMessage('user', '刚才那处瑕疵能怎么处理？')]
        class Client:
            def list_tools(self, **kw):
                return []

            def stream_chat(inner, messages, **kw):
                names = [r['function']['name'] for r in kw['tools']]
                self.assertIn(a.RESTORE, names)
                self.assertIn(a.PIXELS, names)
                return CompletionResult('', tool_calls=[{'id': 'proposal', 'type': 'function',
                    'function': {'name': a.RESTORE, 'arguments': '{}'}}])

        result = run(Client(), history, model='test', effort=None, cancel=self.cancel,
                     mcp=(tools({}), lambda *_: self.fail('Proposal must not run a tool')),
                     authorize=lambda *_: self.fail('Proposal must not initiate a write'), chunk=lambda _: None,
                     checkpoint=lambda _: None, status=lambda _: None, next_round=lambda: None)
        self.assertIn('(1, 2)', result.text)
        self.assertNotIn('pixel_request', history[-1].work_checks)
        history.extend([ChatMessage('assistant', result.text), ChatMessage('user', '好的')])
        self.assertEqual(a.open_checks(history)['pixel_request'], [1, 2])

    def test_read_only_followup_authorizes_resolved_paths_and_never_offers_a_write(self):
        from .conversation import run
        from .visual_tools import call, tools
        self.state['last_pixel_failure']['different'] = 1
        history = [ChatMessage('user', '核验', work_checks=self.state),
                   ChatMessage('user', '只看看刚才的问题，别改。')]
        grants = []
        class Client:
            def list_tools(self, **kw):
                return []

            def stream_chat(inner, messages, **kw):
                offered = {r['function']['name']: r['function'] for r in kw['tools']}
                self.assertNotIn(a.RESTORE, offered)
                self.assertNotIn(a.EDIT, offered)
                self.assertEqual(offered[a.PIXELS]['parameters']['required'], [])
                if grants:
                    return CompletionResult('核验完毕')
                return CompletionResult('', tool_calls=[{'id': 'audit', 'type': 'function',
                    'function': {'name': a.PIXELS, 'arguments': '{}'}}])

        result = run(Client(), history, model='test', effort=None, cancel=self.cancel,
                     mcp=(tools({}), lambda t, args, c: call(t, args, self.root, self.root, c)),
                     authorize=lambda n, args, _: grants.append((n, args)), chunk=lambda _: None,
                     checkpoint=lambda _: None, status=lambda _: None, next_round=lambda: None)
        self.assertEqual(grants, [(a.PIXELS, {k: self.state['edit'][k] for k in ('source', 'target', 'mask')})])
        self.assertIn('(1, 2)', result.text)

    def test_changed_inputs_or_masked_point_cannot_publish(self):
        args = bound_arguments(self.parse(self.msg), {'x': 1, 'y': 2})
        for overrides in ({'target_sha256': 'changed'}, {'mask_sha256':'changed'}, {'x':2, 'y':3}, {'x':-1}):
            with self.assertRaises(ToolFailure):
                restore(self.root, {**args, **overrides}, self.cancel)
        self.assertFalse(Path(args['destination']).exists())


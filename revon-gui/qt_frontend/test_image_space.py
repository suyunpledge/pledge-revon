"""Read-only Work path, compatibility packets and photo measurements."""
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from PIL import Image

from revon._vendor.visfunc import monocular
from revon_client import ChatMessage, CompletionResult
from . import output_preview, permissions, visual_tools, work_png
from .conversation import run
from .image_space import SceneReader
from .test_turn_budget import Client, drive

NAME = 'keystone_inspect_image_space'


class WorkSpaceTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp).resolve()
        self.folder = self.root / 'chat'
        self.workspace = self.root / 'project'
        self.workspace.mkdir()
        self.path = self.workspace / 'scene.png'
        Image.new('RGB', (160, 120), '#35446F').save(self.path)
        self.stop = Event()
        self.reader = SceneReader()

    def inspect(self, path='scene.png', uploads=None, **options):
        return visual_tools.call(('visual', 'inspect_image_space'), dict(path=path, **options),
                                 self.workspace, self.folder, self.stop, uploads=uploads, scene_reader=self.reader)

    def test_work_dispatch_and_preview_without_image_or_model_permission(self):
        tools = visual_tools.tools({})
        self.assertIn(NAME, tools)
        self.assertNotIn(NAME, visual_tools.tools({}, chat=True))
        self.assertTrue(permissions.tool_available('sandbox', NAME))
        permissions.authorize('sandbox', self.workspace, NAME, {'path': 'scene.png'}, None)
        raw = self.path.read_bytes()
        seen = []

        class TextOnly(Client):
            def stream_chat(client, messages, on_chunk, **kwargs):
                client.requests.append(list(messages))
                if len(client.requests) == 1:
                    args = {'path': 'scene.png'}
                elif len(client.requests) == 2:
                    overview = json.loads(json.loads(messages[-1].content)['content'])
                    args = {'path': 'scene.png', 'queries': ['front:0:1'], 'scene_id': overview['scene_id']}
                else:
                    result = json.loads(json.loads(messages[-1].content)['content'])
                    seen.append(result['answers']['front:0:1'])
                    on_chunk('依据不足')
                    return CompletionResult('依据不足')
                return CompletionResult('', tool_calls=[dict(id=str(len(client.requests)), type='function',
                    function=dict(name=NAME, arguments=json.dumps(args)))])

        def dispatch(target, args, cancel):
            self.assertEqual(target, ('visual', 'inspect_image_space'))
            return self.inspect(**args)
        with patch.object(monocular, 'compile_scene', wraps=monocular.compile_scene) as measure:
            drive(TextOnly(), mcp=(tools, dispatch), max_turns=5)
            self.assertEqual(measure.call_count, 1)
        self.assertIsNone(seen[0]['value'])
        self.assertIn('reason', seen[0])
        self.assertEqual(output_preview.outputs(NAME, self.inspect()), [str(self.path)])
        self.assertEqual(self.path.read_bytes(), raw)

    def test_reference_is_checked_on_cache_hit_and_session_change(self):
        selected = work_png.select(self.path)
        inputs, refs = work_png.publish(self.folder, [selected])
        ref = inputs[0]['path']
        original = self.inspect(ref, refs)
        self.assertTrue(original['ok'], original)
        self.assertEqual(original['files'], [ref])
        def view(uploads, chat=False):
            return visual_tools.call(('visual', 'view_image'), {'path': ref}, self.workspace, self.folder,
                                     self.stop, uploads=uploads, chat=chat)
        self.assertTrue(view(refs)['ok'])
        self.assertFalse(view({})['ok'])
        self.assertTrue(view(refs, chat=True)['ok'])
        self.assertFalse(view({}, chat=True)['ok'])
        self.assertFalse(self.inspect(ref, {})['ok'])
        work_png.snapshot_path(self.folder, ref).write_bytes(b'changed')
        self.assertFalse(self.inspect(ref, refs)['ok'])
        self.assertIn('已改变', view(refs)['error'])
        self.assertFalse(self.inspect('../chat/scene.png')['ok'])
        self.assertFalse(visual_tools.call(('visual', 'inspect_image_space'), {'path': 'scene.png'},
                                          self.workspace, self.folder, self.stop, chat=True)['ok'])

    def test_first_upload_observe_only_preserves_answer_and_limits_tools(self):
        inputs, refs = work_png.publish(self.folder, [work_png.select(self.path)])
        prompt = '检查图里的前后和遮挡，不要改图。'
        user = ChatMessage('user', prompt, user_text=prompt, work_pngs=refs)
        offered = []

        class Reader(Client):
            def stream_chat(client, messages, on_chunk, **kwargs):
                offered.append({s['function']['name'] for s in kwargs['tools']})
                if len(offered) == 1:
                    return CompletionResult('', tool_calls=[dict(id='measure', type='function',
                        function=dict(name=NAME, arguments=json.dumps({'path': inputs[0]['path']})))])
                on_chunk('没有可靠的纵深证据。')
                return CompletionResult('没有可靠的纵深证据。')

        calls = []
        def dispatch(target, args, cancel):
            calls.append(target)
            return self.inspect(args['path'], refs)
        result = run(Reader(), [user], model='test', effort=None, cancel=self.stop,
                     authorize=lambda *_: None, mcp=(visual_tools.tools({}), dispatch), chunk=lambda _: None,
                     status=lambda _: None, checkpoint=lambda _: None, next_round=lambda: None)
        self.assertEqual(len(offered), 2)
        self.assertEqual(calls, [('visual', 'inspect_image_space')])
        for names in offered:
            self.assertIn(NAME, names)
            self.assertNotIn('keystone_inspect_image_layout', names)
            self.assertNotIn('keystone_remove_extra_image_object', names)
            self.assertNotIn('keystone_restore_selection_pixel', names)
        self.assertIn('没有可靠的纵深证据', result.text)
        self.assertIn('已验证 · 不要改图', result.text)

    def test_count_requests_and_attachment_hints_do_not_hide_layout(self):
        for phrase in ('看看有几艘船', '这是什么', '谁挡住谁，分别在左边还是右边', '判断遮挡和数量'):
            user = ChatMessage('user', phrase + ' 用 VisFunc 判断纵深', user_text=phrase,
                               work_pngs={'attached/example.png': 'scene.png'})
            self.assertFalse(work_png.depth_only(user))

    def test_human_handoff_finishes_batch_without_refresh_or_second_action(self):
        names = ('computer_observe', 'computer_act')
        local = {n: (dict(type='function', function=dict(name=n, parameters={'type': 'object'})),
                     ('service', n, 'grant')) for n in names}
        calls, saved = [], []

        class Agent(Client):
            def stream_chat(client, messages, on_chunk, **kwargs):
                client.requests.append(messages)
                return CompletionResult('', tool_calls=[dict(id=str(i), type='function',
                    function=dict(name='computer_act', arguments=json.dumps(dict(ref=ref))))
                    for i, ref in enumerate(('start', 'submit'))])

        def dispatch(target, args, cancel):
            calls.append(args['ref'])
            return {'ok': False, 'error': 'blocked',
                    'meta': {'error_code': 'human_verification_required', 'execution_state': 'unknown'}}
        agent = Agent()
        result = run(agent, [ChatMessage('user', '处理后台窗口')], model='test', effort=None,
                     cancel=self.stop, authorize=lambda *_: None, mcp=(local, dispatch), chunk=lambda _: None,
                     status=lambda _: None, checkpoint=saved.append, next_round=lambda: None)
        self.assertEqual(len(agent.requests), 1)
        self.assertIn('后台控件通道', agent.requests[0][0].content)
        self.assertEqual(calls, ['start'])
        self.assertEqual(json.loads(saved[-1][-1].content)['meta']['execution_state'], 'not_started')
        self.assertIn('人工验证', result.text)
        self.assertIn('结果尚未确认', result.text)

    def test_image_change_or_out_of_range_indices_cannot_reuse_old_evidence(self):
        token = json.loads(self.inspect()['content'])['scene_id']
        self.assertFalse(self.inspect(queries=['point:99'], scene_id=token)['ok'])
        self.assertFalse(self.inspect(queries=['point:0'] * 7, scene_id=token)['ok'])
        self.assertFalse(self.inspect(queries=['point:0'])['ok'])
        Image.new('RGB', (160, 120), 'orange').save(self.path)
        self.assertFalse(self.inspect(queries=['point:0'], scene_id=token)['ok'])
        self.stop.set()
        self.assertFalse(self.inspect()['ok'])

    def test_native_and_atlas_packets_select_base_geometry_only(self):
        data = asdict(monocular.compile_scene(monocular.RasterFunction.from_image(self.path.read_bytes())))
        file = self.workspace / 'scene.json'
        for record in [data, {'version': 'visfunc.planes/1', 'scene': data, 'reviews': ['ignore-me']}]:
            file.write_text(json.dumps(record), encoding='utf8')
            result = self.inspect(file.name)
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['files'], [])
            self.assertNotIn('ignore-me', str(result))
            view = json.loads(result['content'])
            self.assertEqual(view['source_size'], [160, 120])
            checked = self.inspect(file.name, scene_id=view['scene_id'],
                                   queries=['point:0', 'cover:0:1', 'near:0:1:2'])
            self.assertTrue(checked['ok'], checked)
            answers = json.loads(checked['content'])['answers']
            self.assertEqual(answers['cover:0:1']['reason'], 'no_shared_boundary')
            self.assertEqual(answers['point:0']['chart']['reason'], 'no_horizon')
        for changed in (dict(version='unknown'), dict(size=[-1, 72]), dict(pixel_sha256='invalid'),
                        dict(extra='ignore-me'), dict(points=[dict(data['points'][0], rgb='ignore-me')]),
                        dict(points=[dict(data['points'][0], texture=float('nan'))])):
            file.write_text(json.dumps({**data, **changed}), encoding='utf8')
            rejected = self.inspect(file.name)
            self.assertFalse(rejected['ok'])
            self.assertNotIn('ignore-me', str(rejected))

    def test_exif_orientation_downscale_and_multiframe(self):
        photo = self.workspace / 'photo.jpg'
        exif = Image.Exif()
        exif[274] = 6
        Image.new('RGB', (1600, 800), 'gray').save(photo, exif=exif)
        view = json.loads(self.inspect(photo.name)['content'])
        self.assertEqual(view['source_size'], [800, 1600])
        self.assertEqual(view['grid'], [640, 1280])
        self.assertTrue(all(0 <= x < 800 and 0 <= y < 1600 for _, x, y, _ in view['points']))
        Image.new('RGB', (160, 120), 'gray').save(self.path, save_all=True,
            append_images=[Image.new('RGB', (160, 120), 'red')])
        self.assertFalse(self.inspect()['ok'])

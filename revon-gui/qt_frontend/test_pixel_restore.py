import copy
import threading
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from revon_client import ChatMessage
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

    def test_changed_inputs_or_masked_point_cannot_publish(self):
        args = bound_arguments(self.parse(self.msg), {'x': 1, 'y': 2})
        for overrides in ({'target_sha256': 'changed'}, {'mask_sha256':'changed'}, {'x':2, 'y':3}, {'x':-1}):
            with self.assertRaises(ToolFailure):
                restore(self.root, {**args, **overrides}, self.cancel)
        self.assertFalse(Path(args['destination']).exists())


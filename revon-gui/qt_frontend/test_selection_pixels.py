from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest

from PIL import Image, PngImagePlugin
from . import visual_tools
from .output_preview import outputs
from .permissions import authorize
from .selection_pixels import save_selection, sidecar


class SelectionPixelTests(unittest.TestCase):
    name = 'keystone_verify_selection_pixels'

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / 'original.png'
        self.target = self.root / 'candidate.png'
        self.mask = sidecar(self.target)
        self.stop = Event()
        self.image = Image.new('RGB', (30, 270), (31, 67, 101))
        self.image.save(self.src)
        self.roi = (10, 120, 20, 140)
        selection = Image.new('L', (10, 20))
        selection.putpixel((3, 15), 255)
        save_selection(self.mask, selection, self.roi, self.image.size, sha256(self.src.read_bytes()).hexdigest())
        self.image.putpixel((13, 135), (255, 0, 0))
        self.image.save(self.target)
        self.args = {'source': self.src.name, 'target': self.target.name}

    def audit(self, **kwargs):
        return visual_tools.call(('visual', 'verify_selection_pixels'), self.args | kwargs,
                                 self.root, None, self.stop)

    def test_zero_then_one_alpha_difference_inside_rectangle_outside_mask(self):
        snapshots = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.iterdir()}
        result = self.audit()
        self.assertEqual(result['pixel_audit']['outside_pixels'], 8099)
        self.assertTrue(result['pixel_audit']['matches'])
        self.assertEqual({p: (p.read_bytes(), p.stat().st_mtime_ns) for p in self.root.iterdir()}, snapshots)
        copy = self.root/'copy.png'
        rgba = self.image.convert('RGBA')
        rgba.putpixel((14, 135), (31, 67, 101, 254))
        rgba.save(copy)
        result = self.audit(target=str(copy), mask=str(self.mask))
        self.assertTrue(result['ok'])
        report = result['pixel_audit']
        self.assertFalse(report['matches'])
        self.assertEqual(report['different_pixels'], 1)
        self.assertEqual(report['differences'], [{'x': 14, 'y': 135, 'before_rgba': [31,67,101,255],
                                                'after_rgba': [31,67,101,254]}])
        self.assertEqual(result['files'], [str(copy)])
        self.assertEqual(len(outputs(self.name, result)), 1)

    def test_all_differences_counted_examples_bounded_and_ordered(self):
        Image.new('RGB', self.image.size).save(self.target)
        audit = self.audit()['pixel_audit']
        self.assertEqual(audit['different_pixels'], 8099)
        self.assertEqual([(p['x'], p['y']) for p in audit['differences']], [(x,0) for x in range(16)])

    def test_missing_mask_wrong_original_size_and_tampered_mask_fail_closed(self):
        self.assertFalse(self.audit(mask='missing.png')['ok'])
        self.assertFalse(self.audit(mask='../mask.png')['ok'])
        Image.new('RGB', (2,3)).save(self.target)
        self.assertFalse(self.audit()['ok'])
        self.image.save(self.target)
        self.assertFalse(self.audit(source=self.target.name, target=self.src.name, mask=self.mask.name)['ok'])
        with Image.open(self.mask) as img:
            changed = img.copy()
            info = PngImagePlugin.PngInfo()
            for key, value in img.text.items():
                info.add_text(key, value)
        changed.putpixel((1,1), 255)
        changed.save(self.mask, pnginfo=info)
        self.assertFalse(self.audit()['ok'])
        self.stop.set()
        self.assertFalse(self.audit()['ok'])

    def test_workspace_read_with_no_sandbox_prompt_and_no_chat_exposure(self):
        tools = visual_tools.tools({})
        self.assertIn(self.name, tools)
        self.assertNotIn(self.name, visual_tools.tools({}, chat=True))
        authorize('sandbox', self.root, self.name, self.args, lambda *_: self.fail('unexpected prompt'), self.stop)
        direct = visual_tools.call(tools[self.name][1], self.args, None, None, self.stop, chat=True)
        self.assertFalse(direct['ok'])

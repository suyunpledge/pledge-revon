from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw
from . import object_layout as scene, visual_tools
from .output_preview import outputs


class LocalRemovalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.src = self.root / 'boats.png'
        self.boxes = {'lower': (16, 75, 43, 99), 'upper': (17, 14, 44, 38), 'blue': (78, 43, 110, 65)}
        self.image = Image.new('RGB', (128, 128), 'ivory')
        paint = ImageDraw.Draw(self.image)
        for key, (x, y, r, b) in self.boxes.items():
            paint.rectangle((x, y, r-1, b-1), fill='blue' if key == 'blue' else 'red')
        self.image.save(self.src)
        self.args = {'path': self.src.name, 'destination': 'edit', 'group': 'red', 'region': 'bottom_left',
                     'final_layout': {'objects': [{'id': c, 'label': 'boat', 'color': c, 'count': 1}
                                                   for c in ('red', 'blue')],
                                       'relations': [{'subject': 'red', 'target': 'blue', 'relation': 'left_of'}]}}

    def detected(self, image, *_):
        # The lower object is deliberately the first detection, independent of removal order.
        return [{'label': 'boat', 'color': 'blue' if k == 'blue' else 'red', 'bbox_px': list(box), 'corroborated': True}
                for k, box in self.boxes.items() if image.getpixel(box[:2]) != image.getpixel((0, 0))]

    def run_edit(self, detect):
        with patch.object(scene, 'observations', side_effect=detect), patch.object(scene, 'local_vision_model', return_value='local'):
            return visual_tools.call(('visual', 'remove_extra_image_object'), self.args, self.root, None, Event())

    def test_region_selects_right_instance_and_only_revised_copy_is_published(self):
        source = self.src.read_bytes()
        result = self.run_edit(self.detected)
        self.assertTrue(result['ok'], result)
        self.assertEqual(len(outputs('keystone_remove_extra_image_object', result)), 1)
        path, = result['files']
        mask_path = Path(result['object_report']['mask_path'])
        with Image.open(mask_path) as mask:
            self.assertEqual(mask.size, self.image.size)
            self.assertEqual(mask.getpixel(self.boxes['lower'][:2]), 255)
            self.assertEqual(mask.getpixel(self.boxes['upper'][:2]), 0)
        checked = visual_tools.call(('visual', 'verify_selection_pixels'),
                                    {'source': self.src.name, 'target': path}, self.root, None, Event())
        self.assertTrue(checked['pixel_audit']['matches'])
        with Image.open(path) as corrected:
            self.assertEqual(ImageChops.difference(self.image, corrected).getbbox(), self.boxes['lower'])
        self.assertEqual(result['object_report']['checks'][-1]['counts'], {'red': 1, 'blue': 1})
        self.assertEqual(self.src.read_bytes(), source)
        self.assertFalse(self.run_edit(self.detected)['ok'])

    def test_missing_target_and_failed_recheck_leave_only_original(self):
        self.args['region'] = 'bottom_right'
        self.assertFalse(self.run_edit(self.detected)['ok'])
        self.args['region'] = 'bottom_left'
        self.assertFalse(self.run_edit(lambda *_: self.detected(self.image))['ok'])
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_unique_color_resolves_model_group_but_ambiguous_color_stops(self):
        spec = self.args['final_layout']
        spec['objects'][0]['id'] = 'red1'
        spec['relations'][0]['subject'] = 'red1'
        spec['objects'].append({'id': 'red2', 'color': 'red', 'label': 'flag', 'count': 1})
        failed = self.run_edit(self.detected)
        self.assertFalse(failed['ok'])
        self.assertIn('group', failed['error'])
        self.assertFalse((self.root/'edit').exists())
        spec['objects'].pop()
        self.assertTrue(self.run_edit(self.detected)['ok'])

    def test_single_line_does_not_qualify_as_continuous_texture(self):
        ImageDraw.Draw(self.image).line([(0, 72), (127, 72)], fill='black')
        self.image.save(self.src)
        self.assertFalse(self.run_edit(self.detected)['ok'])
        self.assertFalse((self.root / 'edit').exists())

    def test_pixel_leak_inside_roi_but_outside_selection_is_rejected(self):
        from . import image_removal
        erase = image_removal._erase_component
        def leak(image, roi, *args):
            raster, fill, selection = erase(image, roi, *args)
            self.assertEqual(selection.getpixel((0, 0)), 0)
            raster.putpixel(roi[:2], (0, 0, 0))
            return raster, fill, selection
        with patch.object(image_removal, '_erase_component', side_effect=leak):
            self.assertFalse(self.run_edit(self.detected)['ok'])
        self.assertEqual(list(self.root.iterdir()), [self.src])

    def test_redraw_without_a_large_donor_and_at_a_grain_turn(self):
        import numpy as np
        from .texture_removal import restore_texture
        y, x = np.mgrid[:320, :320]
        box = (70, 90, 246, 234)
        roi = (8, 6, 312, 311)
        for turn in (False, True):
            with self.subTest(turn=turn):
                slope = np.where(turn & (x>154), -.68, .66)
                grain = np.rint(13*np.sin((y-slope*(x-154))*.32)+4*np.cos(y*.06))
                wood = Image.fromarray((grain[..., None]+[170, 121, 80]).astype(np.uint8))
                ImageDraw.Draw(wood).rectangle((70,90,245,233), fill='red')
                result, report, mask = restore_texture(wood, roi, box, [])
                self.assertEqual(report['fill_method'], 'masked_grain_redraw')
                self.assertEqual(report['reason'], 'grain_turn' if turn else 'no_matching_donor')
                difference = ImageChops.difference(wood, result)
                difference.paste((0,0,0), roi, mask)
                self.assertIsNone(difference.getbbox())
                interior = np.asarray(result.crop((78,101,237,222)), dtype=float)
                self.assertGreater(interior[...,2].min(), 35)
                for area, direction in [(interior[:,:58,0], 1), (interior[:,-65:,0], -1 if turn else 1)]:
                    dy, dx = np.gradient(area)
                    self.assertLess(direction * np.mean(dx*dy), -1)

    def test_directional_background_restored_from_source_only(self):
        import numpy as np
        y, x = np.mgrid[:128, :128]
        grain = np.rint(8*np.sin(y*1.1) + 3*np.sin(y*.3+x*.08)).astype(int)
        wood = Image.fromarray((grain[..., None]+[172, 123, 76]).astype(np.uint8))
        paint = ImageDraw.Draw(wood)
        for key, (l, t, r, b) in self.boxes.items():
            paint.rectangle((l, t, r-1, b-1), fill='blue' if key == 'blue' else 'red')
        wood.save(self.src)
        def detected(image, *_):
            return [row for row in self.detected(self.image) if image.getpixel(tuple(row['bbox_px'][:2]))
                    in ((255, 0, 0), (0, 0, 255))]
        result = self.run_edit(detected)
        self.assertTrue(result['ok'], result)
        report = result['object_report']
        self.assertEqual(report['fill_method'], 'source_texture')
        donor = report['texture_source_px']
        self.assertTrue(all(not scene._overlap(donor, box) for box in self.boxes.values()))
        with Image.open(result['files'][0]) as edited:
            diff = ImageChops.difference(wood, edited)
            diff.paste((0, 0, 0), report['edit_region_px'])
            self.assertIsNone(diff.getbbox())
            restored = np.asarray(edited.crop(self.boxes['lower']), dtype=float)
            self.assertGreater(restored.std(axis=(0, 1)).min(), 3)
            self.assertGreater(np.abs(np.diff(restored, axis=0)).mean(), 3*np.abs(np.diff(restored, axis=1)).mean())
        from .local_tool_runtime import ToolFailure
        from .texture_removal import restore_texture
        with self.assertRaises(ToolFailure):
            restore_texture(wood, report['edit_region_px'], self.boxes['lower'], [(0, 0, *wood.size)])

"""Object contracts use visually observed boxes and preserve the original on unsuccessful edits."""
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

from . import object_layout as scene
from .object_recognition import observations
from . import object_recognition as recognition
from .local_tool_runtime import ToolFailure


LAYOUT = {'objects': [{'id': 'r', 'label': 'boat', 'count': 1, 'color': 'red'},
                      {'id': 'b', 'label': 'boat', 'count': 1, 'color': 'blue'}],
          'relations': [{'subject': 'r', 'relation': 'left_of', 'target': 'b'}]}
LEFT, RIGHT = [10, 30, 46, 65], [75, 28, 110, 64]


def observed(color, box, ok=True):
    return {'label': 'boat', 'color': color, 'bbox_px': box, 'corroborated': ok}


class ObjectLayoutTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'original.png'
        self.image = Image.new('RGB', (120, 100), 'white')
        self.image.save(self.path)

    def test_count_includes_unexpected_colors_and_never_accepts_uncertain_boxes(self):
        for rows, status in (([observed('red', LEFT), observed('blue', RIGHT)], 'verified'),
                             ([observed('red', LEFT), observed('blue', RIGHT), observed('other', [50,1,70,15])], 'mismatch'),
                             ([observed('blue', LEFT), observed('red', RIGHT, False)], 'unconfirmed')):
            with patch.object(scene, 'observations', return_value=rows) as detect:
                result = scene.assessment(self.image, LAYOUT, 'model', self.stop)
            self.assertEqual(result['status'], status)
            self.assertEqual(detect.call_args.args[1], ['boat'])

    def test_swapped_boats_recolored_only_inside_boxes_then_independently_rechecked(self):
        paint = ImageDraw.Draw(self.image)
        paint.rectangle(LEFT, fill='blue')
        paint.rectangle(RIGHT, fill='red')
        self.image.save(self.path)
        original = self.path.read_bytes()
        def detect(im, *_):
            return [observed('red' if im.getpixel((30,45))[0] > 180 else 'blue', LEFT),
                    observed('red' if im.getpixel((88,42))[0] > 180 else 'blue', RIGHT)]
        edit = Mock()
        with patch.object(scene, 'observations', side_effect=detect) as reader:
            final, evidence = scene.verify_output(self.path, LAYOUT, 'model', self.stop, edit, lambda _:None)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertNotEqual(final, self.path)
        self.assertEqual(reader.call_count, 2)
        edit.assert_not_called()
        self.assertEqual(evidence['repair'], 'local_recolor')
        self.assertEqual([r['status'] for r in evidence['checks']], ['mismatch', 'verified'])
        with Image.open(final) as revised:
            self.assertEqual(revised.getpixel((60,45)), self.image.getpixel((60,45)))

    def test_review_of_existing_image_never_repairs_even_on_confirmed_count_mismatch(self):
        from .output_preview import outputs
        from .visual_tools import call, tools
        name = 'keystone_inspect_image_layout'
        self.assertIn(name, tools({}))
        self.assertNotIn(name, tools({}, chat=True))
        rows = [observed('red', LEFT), observed('red', [12, 70, 40, 90]), observed('blue', RIGHT)]
        open_counts = [{k: v for k, v in g.items() if k != 'count'} for g in LAYOUT['objects']]
        original = self.path.read_bytes()
        for groups, verified in ((open_counts, True), (LAYOUT['objects'], False)):
            args = {'path': self.path.name, 'object_layout': {'objects': groups, 'relations': LAYOUT['relations']}}
            with patch.object(scene, 'observations', return_value=rows), patch.object(scene, 'local_vision_model', return_value='local'), patch.object(scene, 'repair') as repair:
                result = call(('visual', 'inspect_image_layout'), args, self.path.parent, None, self.stop)
            report = result['object_report']
            self.assertEqual(report['verified'], verified)
            self.assertTrue(report['checks'][0]['relations'][0]['satisfied'])
            self.assertEqual('多 1' in result['content'], not verified)
            self.assertEqual(len(outputs(name, result)), 1)
            self.assertEqual(result['files'], [str(self.path.resolve())])
            self.assertEqual(self.path.read_bytes(), original)
            self.assertEqual(list(self.path.parent.iterdir()), [self.path])
            repair.assert_not_called()

    def test_spatial_constraint_without_count_accepts_multiple_boats_without_editing(self):
        groups = [{k: v for k, v in group.items() if k != 'count'} for group in LAYOUT['objects']]
        layout = scene.normalize({'objects': groups, 'relations': LAYOUT['relations']})
        self.assertNotIn('count', layout['objects'][0])
        rows = [observed('red', LEFT), observed('red', [12, 70, 40, 90]),
                observed('blue', RIGHT), observed('green', [51, 1, 70, 15])]
        edit = Mock()
        with patch.object(scene, 'observations', return_value=rows):
            final, evidence = scene.verify_output(self.path, layout, 'model', self.stop, edit, lambda _: None)
        self.assertTrue(evidence['verified'])
        self.assertEqual(evidence['checks'][0]['counts'], {'r': 2, 'b': 1})
        self.assertEqual(final, self.path)
        self.assertNotIn('精确数量', scene.summary(evidence, 'output'))
        edit.assert_not_called()

        # An explicit blue count still applies even though the red count is open.
        groups[1]['count'] = 2
        layout = scene.normalize({'objects': groups, 'relations': LAYOUT['relations']})
        with patch.object(scene, 'observations', return_value=rows):
            self.assertEqual(scene.assessment(self.image, layout, 'model', self.stop)['status'], 'mismatch')
        with patch.object(scene, 'observations', return_value=[observed('blue', LEFT), observed('red', RIGHT)]):
            self.assertFalse(scene.assessment(self.image, layout, 'model', self.stop)['relations'][0]['satisfied'])

    def test_missing_boat_edits_one_crop_and_keeps_original_if_recheck_fails(self):
        candidate = [observed('red', LEFT)]
        def cropped_edit(crop, prompt):
            self.assertEqual(crop.size, (60,100))
            self.assertIn('blue boat', prompt)
            return crop
        with patch.object(scene, 'observations', return_value=candidate) as detect:
            edit = Mock(side_effect=cropped_edit)
            final, evidence = scene.verify_output(self.path, LAYOUT, 'model', self.stop, edit, lambda _: None)
        self.assertEqual(detect.call_count, 2)
        edit.assert_called_once()
        self.assertEqual(final, self.path)
        self.assertFalse(evidence['verified'])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_recolor_matches_actual_paper_hue_across_red_wraparound(self):
        import cv2
        import numpy as np
        # Cyan-leaning blue and near-wrap red from a real pair of folded boats.
        colors = cv2.cvtColor(np.uint8([[[105,223,144],[178,223,166]]]), cv2.COLOR_HSV2RGB)[0]
        paint = ImageDraw.Draw(self.image)
        for box, rgb in zip((LEFT, RIGHT), colors):
            paint.rectangle(box, fill=tuple(int(n) for n in rgb))
        result = scene._paint_colors(self.image, [(observed('blue', LEFT), 'red'), (observed('red', RIGHT), 'blue')])
        hsv = cv2.cvtColor(np.array(result), cv2.COLOR_RGB2HSV)
        self.assertAlmostEqual(int(hsv[45,30,0]), 178, delta=1)
        self.assertAlmostEqual(int(hsv[42,88,0]), 105, delta=1)

    def test_duplicate_group_and_bad_relation_fail_before_generation(self):
        for raw in ({'objects': [LAYOUT['objects'][0]] * 2},
                    {'objects': LAYOUT['objects'], 'relations': [{'subject':'missing','relation':'left_of','target':'b'}]}):
            with self.assertRaises(ToolFailure):
                scene.normalize(raw)

    def test_crop_review_disagreement_stays_unconfirmed(self):
        first = [{'label':'boat','color':'red','box':[100,100,450,450]}]
        second = [{'label':'boat','color':'blue','box':[100,100,850,850]}]
        with patch('qt_frontend.object_recognition._detect', side_effect=[first, second]) as detect:
            self.assertFalse(observations(self.image,['boat'],'model',self.stop)[0]['corroborated'])
        self.assertEqual(detect.call_args_list[0].args[-1], detect.call_args_list[1].args[-1])

    def test_local_inference_respects_remaining_budget_on_the_cancellable_socket(self):
        with patch.object(recognition, 'HTTPConnection') as http, patch.object(recognition, 'cancellable_https') as scoped:
            scope = scoped.return_value.__enter__.return_value
            http.return_value.getresponse.side_effect = TimeoutError()
            for remaining in (12, 600):
                with patch.object(recognition.time, 'monotonic', return_value=1000):
                    with self.assertRaisesRegex(ToolFailure, '超时'):
                        recognition._ollama('chat', {'model': 'local'}, self.stop, deadline=1000 + remaining)
                scope.connect.assert_called_with(('127.0.0.1', 11434), 5)
                scope.connect.return_value.settimeout.assert_called_with(min(remaining, recognition.INFERENCE_TIMEOUT))
            scope.check.assert_called()
            with self.assertRaisesRegex(ToolFailure, '用完'):
                recognition._ollama('chat', {'model': 'local'}, self.stop, deadline=0)
            self.assertEqual(http.return_value.request.call_count, 2)

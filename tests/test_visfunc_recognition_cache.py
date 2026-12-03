import unittest
import importlib.util
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from revon import computer_visfunc
from revon._vendor.visfunc import ui_elements as uia


class RecognitionCacheTests(unittest.TestCase):
    def test_disappearing_child_keeps_the_other_controls_without_claiming_uniqueness(self):
        def item(index):
            if index:
                raise OSError('UIA child was removed')
            return Mock()
        found = SimpleNamespace(Length=2, GetElement=item)
        window = Mock(CurrentNativeWindowHandle=17, CurrentProcessId=12)
        row = {'name': 'Review', 'control_type': 'button', 'enabled': True, 'center_px': [25, 36],
               'bbox_px': [10, 20, 40, 52]}
        def property_value(element, prop):
            return 12 if prop == uia._PROPERTIES['process_id'] else False
        with patch.object(uia, '_client'), patch.object(uia, '_window', return_value=window), \
                patch.object(uia, '_descendants', return_value=found), patch.object(uia, '_cached', property_value), \
                patch.object(uia, '_describe', return_value=row):
            tree = uia.list_elements(hwnd=17, process_id=12)
        self.assertEqual(tree['elements'], [row])
        self.assertTrue(tree['truncated'])
        frame = {'rect': [0, 0, 100, 100], 'client_rect': [0, 0, 100, 100]}
        with patch.object(uia, 'list_elements', return_value=tree):
            result = computer_visfunc.inspect_window(SimpleNamespace(window=17, process_id=12), frame,
                                                    {'target': 'Review'})
        self.assertEqual(result['status'], 'partial')
        self.assertNotIn('point', result)

    @unittest.skipUnless(all(importlib.util.find_spec(n) for n in ('PIL', 'numpy', 'cv2')), 'OCR image libraries')
    def test_ocr_opaque_and_transparent_pixels_match_white_compositing(self):
        from PIL import Image
        from revon._vendor.visfunc.screen_text import load_bgr
        for alpha in ((255, 255, 255), (0, 127, 255)):
            pixels = [(7, 18, 239, a) for a in alpha]
            expected = [[(c*a + 255*(255-a) + 127)//255 for c in (b, g, r)] for r, g, b, a in pixels]
            image = Image.new('RGBA', (3, 1))
            image.putdata(pixels)
            out = BytesIO()
            image.save(out, 'PNG')
            self.assertEqual(load_bgr(out.getvalue()).tolist(), [expected])

    def test_scoped_scan_filters_private_controls_and_does_not_read_field_values(self):
        calls = []

        def field(pid, password, label):
            properties = {
                'rect': [1, 2, 20, 20], 'name': label, 'control_type': 50004,
                'process_id': pid, 'password': password, 'enabled': True,
            }
            values = {uia._PROPERTIES[key]: value for key, value in properties.items()}

            def read(prop):
                calls.append(prop)
                return values.get(prop)

            return SimpleNamespace(GetCachedPropertyValue=read)

        # A broken provider might still return elements excluded by the condition.
        elements = [field(12, False, 'Public'), field(12, True, 'Password'),
                    field(12, None, 'Unverified'), field(34, False, 'Foreign')]
        found = Mock(GetElement=elements.__getitem__)
        count = PropertyMock(return_value=len(elements))
        type(found).Length = count
        window = Mock(CurrentClassName='Test', CurrentNativeWindowHandle=17, CurrentProcessId=12)
        window.FindAllBuildCache.return_value = found
        client = Mock(uia=SimpleNamespace(TreeScope_Element=1, TreeScope_Descendants=4))
        with patch.object(uia, '_client', return_value=client), patch.object(uia, '_window', return_value=window):
            snapshot = uia.list_elements(hwnd=17, process_id=12)
        self.assertEqual([row['name'] for row in snapshot['elements']], ['Public'])
        self.assertNotIn(uia._PROPERTIES['value'], calls)
        window.FindAllBuildCache.assert_called_once_with(5, client.client.CreateAndCondition.return_value,
                                                         client.public_cache)
        count.assert_called_once_with()

    def test_chromium_polls_for_a_document_without_rebuilding_the_entire_tree_per_poll(self):
        window = Mock(CurrentNativeWindowHandle=101, CurrentClassName='Chrome_WidgetWin_1')
        before, after = Mock(Length=0), Mock(Length=3)
        window.FindAllBuildCache.side_effect = [before, after]
        window.FindFirst.side_effect = [False, True]
        client = Mock(uia=SimpleNamespace(TreeScope_Element=1, TreeScope_Descendants=4))
        with patch.object(uia, '_woken', set()), patch.object(uia.time, 'sleep'):
            self.assertIs(uia._descendants(client, window, process_id=12), after)
        self.assertEqual(window.FindFirst.call_count, 2)
        self.assertEqual(window.FindAllBuildCache.call_count, 2)

    def test_same_label_can_be_resolved_by_current_ref_after_layout_moves(self):
        driver = SimpleNamespace(window=1, process_id=2)
        frame = {'rect': [-100, 20, 500, 400], 'client_rect': [-100, 20, 500, 400]}
        first = {'name': 'Apply', 'control_type': 'button', 'enabled': True,
                 'center_px': [0, 40], 'element_ref': 'uia:42.10'}
        second = dict(first, center_px=[20, 90], element_ref='uia:42.11')
        tree = {'window': {'window_id': 1, 'process_id': 2}, 'elements': [first, second], 'truncated': False}

        def inspect(target):
            return computer_visfunc.inspect_window(driver, frame, {'target': target})

        with patch.object(uia, 'list_elements', return_value=tree):
            choices = inspect('Apply')
            self.assertEqual(choices['status'], 'ambiguous')
            self.assertEqual(choices['match_count'], 2)
            self.assertNotIn('point', choices)
            self.assertEqual([row['center_px'] for row in choices['candidates']], [[100, 20], [120, 70]])
            selected = choices['candidates'][1]['target']
            second['center_px'] = [45, 100]
            point = inspect(selected)['point']
            self.assertEqual((point['x'], point['y']), (145, 80))
            tree['truncated'] = True
            self.assertNotIn('point', inspect(selected))
            tree['truncated'] = False
            tree['elements'].remove(second)
            first['name'] = selected
            self.assertEqual(inspect(selected)['status'], 'not_found')
            first['element_ref'] = selected
            tree['elements'].append(dict(second, control_type='text'))
            duplicate = computer_visfunc.inspect_window(driver, frame, {'target': selected, 'role': 'button'})
            self.assertEqual(duplicate['status'], 'ambiguous')
            self.assertTrue(all('target' not in row for row in duplicate['candidates']))

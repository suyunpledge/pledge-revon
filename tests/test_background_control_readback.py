"""Regression coverage for scoped native UIA trees and one-shot background changes."""
from contextlib import contextmanager
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from revon import computer_background as background


class ReadbackTests(unittest.TestCase):
    def test_text_is_rechecked_even_for_an_already_matching_request(self):
        pattern = Mock(CurrentIsReadOnly=False, CurrentValue='user')
        guard = Mock()
        with self.assertRaisesRegex(ValueError, '已变化'):
            background._set_value(pattern, 'user', guard, observed_digest=background._value_digest('orig'))
        self.assertEqual(background._set_value(pattern, 'user', guard,
                         observed_digest=background._value_digest('user')), 'already_in_state')
        guard.assert_not_called()
        pattern.SetValue.assert_not_called()

    def test_short_readback_is_detected_before_the_old_poll_interval(self):
        now = [0.]
        def advance(delay):
            now[0] += delay
        self.assertIsNone(background._wait_for_readback(lambda: now[0] >= .014, None, lambda: now[0], advance))
        self.assertAlmostEqual(now[0], .025)

    def test_qt_toggle_verifies_selection_and_never_double_dispatches(self):
        selection = Mock(CurrentIsSelected=False)
        toggle = Mock(CurrentToggleState=0)
        guard = Mock()
        toggle.Toggle.side_effect = lambda: setattr(selection, 'CurrentIsSelected', True)
        self.assertEqual(background._act_on_pattern(selection, 'select', False, guard, radio_toggle=toggle),
                         'select_readback')
        self.assertEqual(background._act_on_pattern(selection, 'select', True, guard, radio_toggle=toggle),
                         'already_in_state')
        guard.assert_called_once_with()
        toggle.Toggle.assert_called_once_with()
        selection.Select.assert_not_called()

        selection.CurrentIsSelected = False
        toggle.CurrentToggleState = 1
        with self.assertRaisesRegex(ValueError, '不一致'):
            background._act_on_pattern(selection, 'select', False, guard, radio_toggle=toggle)
        guard.assert_called_once_with()


class Collection:
    def __init__(self, elements):
        self.Length = len(elements)
        self.GetElement = elements.__getitem__


class Node:
    def __init__(self, name='', runtime_id=0, role=50000, *, pid=17, enabled=True, secret=False, children=()):
        self.children = children
        self.CachedProcessId = pid
        self.CachedName, self.CachedControlType = name, role
        self.CachedIsPassword, self.CachedIsEnabled = secret, enabled
        self.properties = {'RuntimeId': (runtime_id,), 'IsInvokePatternAvailable': True,
                           'IsValuePatternAvailable': True, 'ValueIsReadOnly': False, 'ValueValue': 'private'}

    def GetCachedPropertyValue(self, key):
        return self.properties.get(key, False)

    def GetCachedChildren(self):
        return Collection(self.children)


class COMProblem(Exception):
    def __init__(self, hresult):
        self.hresult = hresult


class UiaIds:
    TreeScope_Descendants = 4
    TreeScope_Element = 1
    def __getattr__(self, key):
        return key.removeprefix('UIA_').removesuffix('PropertyId')


@contextmanager
def mock_com(window):
    client = Mock()
    client.ElementFromHandle.return_value = window
    window.CurrentProcessId, window.CurrentNativeWindowHandle = 17, 93
    package, library = ModuleType('comtypes'), ModuleType('comtypes.client')
    package.COMError, package.client = COMProblem, library
    library.CreateObject = Mock(return_value=client)
    with patch.dict(sys.modules, {'comtypes': package, 'comtypes.client': library}), \
            patch.object(background, '_automation_types', return_value=UiaIds()):
        yield client


class BackgroundTreeTests(unittest.TestCase):
    def test_edge_document_must_still_be_active_after_scan_and_at_dispatch(self):
        for swapped_during_scan in (True, False):
            with self.subTest(swapped_during_scan=swapped_during_scan):
                window, page, replacement = Mock(), Mock(), Mock()
                page.GetRuntimeId.return_value = (10,)
                replacement.GetRuntimeId.return_value = (11,)
                button = Node('submit', 42)
                button.CurrentProcessId, button.CurrentIsPassword, button.CurrentIsEnabled = 17, False, True
                button.CurrentControlType = button.CachedControlType
                button.GetCurrentPattern = Mock()
                invoke = button.GetCurrentPattern.return_value.QueryInterface.return_value.Invoke
                page.BuildUpdatedCache.return_value = Node(children=[button])
                guard = Mock()
                sequence = [page, replacement] if swapped_during_scan else [page, page, replacement]
                with mock_com(window), patch.object(background, '_edge_document', side_effect=sequence):
                    with self.assertRaisesRegex(ValueError, '网页已变化'):
                        with contextmanager(background._snapshot)(93, 17, edge_page=True) as (state, dispatch):
                            self.assertFalse(swapped_during_scan)
                            self.assertEqual(state['document_ref'], (10,))
                            dispatch('uia:42', 'click', '', guard)
                invoke.assert_not_called()
                guard.assert_not_called()

    def test_provider_order_nesting_and_bounded_lookahead(self):
        sibling = Node('last', 2)
        deep = Node('inner', 1)
        parent = Node('outer', 0, children=[deep])
        window = Mock()
        window.BuildUpdatedCache.return_value = Node(children=[parent, sibling])
        with mock_com(window) as client:
            cache = SimpleNamespace()
            self.assertEqual(background._control_tree(window, client, UiaIds(), 'filter', cache),
                             [parent, deep, sibling])
            self.assertEqual((cache.TreeFilter, cache.TreeScope), ('filter', UiaIds.TreeScope_Descendants))
            for count in (256, 257, 1200):
                chain = None
                for index in reversed(range(count)):
                    chain = Node(str(index), index, children=[chain] if chain else [])
                window.BuildUpdatedCache.return_value = Node(children=[chain])
                nodes = background._control_tree(window, client, UiaIds(), 'filter', cache)
                self.assertEqual([n.CachedName for n in nodes], [str(i) for i in range(min(count, 257))])
            window.FindAllBuildCache.assert_not_called()

    def test_refused_and_empty_caches_fall_back_once_without_reusing_partial_results(self):
        node = Node('backup', 11)
        broken = Mock()
        broken.GetCachedChildren.side_effect = COMProblem(0x80004001)
        window = Mock()
        window.FindAllBuildCache.return_value = Collection([node])
        with mock_com(window) as client:
            cache = SimpleNamespace()
            for root in (Node(children=[broken]), Node(), None):
                window.BuildUpdatedCache.return_value = root
                window.FindAllBuildCache.reset_mock()
                self.assertEqual(background._control_tree(window, client, UiaIds(), 'scope', cache), [node])
                window.FindAllBuildCache.assert_called_once_with(UiaIds.TreeScope_Descendants, 'scope', cache)
                self.assertEqual((cache.TreeScope, cache.TreeFilter),
                                 (UiaIds.TreeScope_Element, client.ControlViewCondition))
            window.BuildUpdatedCache.side_effect = COMProblem(0x80040201)
            window.FindAllBuildCache.reset_mock()
            with self.assertRaises(COMProblem):
                background._control_tree(window, client, UiaIds(), 'scope', cache)
            window.FindAllBuildCache.assert_not_called()

    def test_filters_foreign_disabled_private_refs_and_detects_real_duplicates(self):
        window = Mock()
        rows = [Node('submit', 1), Node('foreign', 1, pid=18), Node('password', 1, secret=True),
                Node('disabled', 1, enabled=False), Node('edit', 2, 50004)]
        window.BuildUpdatedCache.return_value = Node(children=rows)
        with mock_com(window):
            with contextmanager(background._snapshot)(93, 17) as (state, _):
                self.assertEqual([e['name'] for e in state['elements']], ['submit', 'edit'])
                self.assertEqual(state['elements'][0]['actions'], ['click'])
                self.assertIn('type_text', state['elements'][1]['actions'])
                self.assertEqual(list(state['_value_digests']), ['uia:2'])
            rows.append(Node('duplicate', 1))
            with self.assertRaisesRegex(ValueError, '重复控件标识'):
                with contextmanager(background._snapshot)(93, 17):
                    self.fail('duplicate runtime ID passed observation')

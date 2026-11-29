import difflib
import random
import sysconfig
import unittest
from unittest.mock import patch

from revon import line_diff


class LineDiffTests(unittest.TestCase):
    def assert_diff(self, before, after):
        expected = difflib.SequenceMatcher(None, before, after)
        diff = line_diff.LineDiff(before, after)
        self.assertEqual(diff.get_opcodes(), expected.get_opcodes())
        self.assertEqual(list(diff.unified_lines('a/file', 'b/file')),
                         list(difflib.unified_diff(before, after, 'a/file', 'b/file', lineterm='')))

    def test_format_and_missing_library(self):
        lines = ['行' + str(i) for i in range(600)]
        with patch.object(line_diff, '_native', return_value=None):
            for old, new in [([], []), ([], ['']), (['+++'], []), (lines, lines),
                             (lines, ['---', *lines[:42], '', *lines[45:], 'tail'])]:
                self.assert_diff(old, new)

    @unittest.skipUnless(sysconfig.get_platform() == 'win-amd64', 'shipped Windows x64 DLL')
    def test_native_matches_python_tie_breaking_and_popular_lines(self):
        rng = random.Random(396)
        for size in (13, 199, 200, 299, 300, 340, 1024):
            for alphabet in (2, 30, 220):
                before = [str(rng.randrange(alphabet)) for _ in range(size)]
                after = before[10:] + before[:10]
                after[3:8] = ['重复'] * 4
                self.assertEqual(line_diff._native_blocks(before, after),
                                 difflib.SequenceMatcher(None, before, after).get_matching_blocks())
                self.assert_diff(before, after)
        for before, after in ((['x'] * 300, ['x'] * 350), (['x'] * 300, ['y'] * 300),
                              (['a','b','a','b'], ['b','a','b','a'])):
            self.assertEqual(line_diff._native_blocks(before, after),
                             difflib.SequenceMatcher(None, before, after).get_matching_blocks())

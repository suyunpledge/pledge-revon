"""Unified line diffs for agent reviews and desktop receipts."""
import difflib
from functools import lru_cache
from pathlib import Path
import sysconfig


@lru_cache(maxsize=1)
def _native():
    if sysconfig.get_platform() != 'win-amd64':
        return None
    try:
        import ctypes as ct
        library = ct.CDLL(str(Path(__file__).with_name('line-diff-win-x64.dll').resolve()))
        match = library.revon_line_blocks_v1
        ids = ct.POINTER(ct.c_uint32)
        match.argtypes = (ids, ct.c_int, ids, ct.c_int, ct.c_int, ct.POINTER(ct.c_int32), ct.c_int)
        match.restype = ct.c_int
        return match
    except (ImportError, AttributeError, OSError):
        return None


def _native_blocks(a, b):
    if not a or not b or max(len(a), len(b)) > 131072:
        return None
    match = _native()
    if match is None:
        return None
    from array import array
    import ctypes as ct
    # Intern full line values by equality. Hash collisions cannot equate different lines.
    classes = {}
    def encode(lines):
        values = array('I', (classes.setdefault(line, len(classes)) for line in lines))
        return (ct.c_uint32 * len(values)).from_buffer(values)
    left, right = encode(a), encode(b)
    capacity = min(len(a), len(b))
    out = (ct.c_int32 * (capacity * 3))()
    count = match(left, len(a), right, len(b), len(classes), out, capacity)
    if not 0 <= count <= capacity:
        return None
    blocks = [difflib.Match(out[i], out[i+1], out[i+2]) for i in range(0, 3*count, 3)]
    blocks.append(difflib.Match(len(a), len(b), 0))
    return blocks


def _unified_range(start, end):
    length = end - start
    if length == 1:
        return str(start + 1)
    return f'{start + bool(length)},{length}'


class LineDiff(difflib.SequenceMatcher):
    def __init__(self, before, after):
        super().__init__(None, before, after)

    def get_matching_blocks(self):
        if self.matching_blocks is None and min(len(self.a), len(self.b)) >= 256:
            self.matching_blocks = _native_blocks(self.a, self.b)
        return super().get_matching_blocks()

    def unified_lines(self, fromfile, tofile):
        """The desktop's three-context-line format, with no line terminators."""
        for index, group in enumerate(self.get_grouped_opcodes(3)):
            if index == 0:
                yield '--- ' + fromfile
                yield '+++ ' + tofile
            first, last = group[0], group[-1]
            yield f'@@ -{_unified_range(first[1], last[2])} +{_unified_range(first[3], last[4])} @@'
            for tag, i1, i2, j1, j2 in group:
                if tag == 'equal':
                    for line in self.a[i1:i2]:
                        yield ' ' + line
                if tag in ('replace', 'delete'):
                    for line in self.a[i1:i2]:
                        yield '-' + line
                if tag in ('replace', 'insert'):
                    for line in self.b[j1:j2]:
                        yield '+' + line

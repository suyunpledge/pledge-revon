"""Bounded answers for one observed image of one authorized window, in memory only."""
from collections import OrderedDict
import hashlib
import threading
import time


class FrameAnswers:
    """Never cache observation IDs, approvals, or image bytes."""

    def __init__(self, *, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._items = OrderedDict()
        self._image = None
        self._current = None

    def clear(self):
        with self._lock:
            self._items.clear()
            self._image = self._current = None

    def observe(self, frame):
        # Called while the capture is still serialized. A late cloud response must
        # not replace the current preview or repopulate the memo after an input.
        image = (frame['target'], tuple(frame.get('rect', ())), tuple(frame.get('client_rect', ())),
                 frame.get('dpi'), hashlib.sha256(frame['png']).digest())
        with self._lock:
            if image != self._image:
                self._items.clear()
                self._image = image
            self._current = id(frame)

    def _check(self, frame):
        if self._current != id(frame):
            raise ValueError('窗口已收到新输入或画面已更新，请重新观察。')

    def lookup(self, frame, key, *, fresh=False):
        with self._lock:
            self._check(frame)
            entry = self._items.pop(key, None)
            if entry and not fresh and self._clock() - entry[0] <= 10:
                self._items[key] = entry
                return entry[1]

    def finish(self, frame, key, answer=None):
        with self._lock:
            self._check(frame)
            if answer is not None:
                self._items[key] = self._clock(), answer
                while len(self._items) > 6:
                    self._items.popitem(last=False)

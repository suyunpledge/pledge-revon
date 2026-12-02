"""Share bounded FIFO model admission between desktop clients of one local endpoint."""
from collections import deque
from contextlib import contextmanager
import os
import threading
import time
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

from http_transport import RequestCancelled


# The gateway has 32 work slots plus separate control slots. Leave four work
# slots for metadata and tools even when every foreground model is streaming.
ACTIVE_MODELS = 28
MAX_WAITING = 256
MAX_QUEUE_SECONDS = 300


class ModelAdmissionError(RuntimeError):
    pass


class _Gate:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.waiters = deque()

    def wake_head(self):
        if self.waiters and self.active < ACTIVE_MODELS:
            self.waiters[0].set()

    @contextmanager
    def slot(self, deadline, cancel_event, progress):
        ticket = None
        with self.lock:
            if cancel_event is not None and cancel_event.is_set():
                raise RequestCancelled('已取消模型请求')
            if self.active < ACTIVE_MODELS and not self.waiters:
                self.active += 1
            else:
                if len(self.waiters) >= MAX_WAITING:
                    raise ModelAdmissionError('模型请求排队已满，本次请求未发送。')
                ticket = threading.Event()
                self.waiters.append(ticket)
                position = len(self.waiters)
        try:
            if ticket is not None:
                if progress:
                    progress('queue', f'本地模型请求排队中 · 第 {position} 位')
                while True:
                    with self.lock:
                        if cancel_event is not None and cancel_event.is_set():
                            raise RequestCancelled('已取消排队中的模型请求')
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ModelAdmissionError('模型排队等待超时，本次请求未发送。')
                        if self.waiters[0] is ticket and self.active < ACTIVE_MODELS:
                            self.waiters.popleft()
                            ticket = None
                            self.active += 1
                            self.wake_head()
                            break
                    ticket.wait(min(.1, remaining) if cancel_event is not None else remaining)
                if progress:
                    progress('admitted', '已进入网关 · 等待模型首包')
            yield
        finally:
            with self.lock:
                if ticket is None:
                    self.active -= 1
                else:
                    self.waiters.remove(ticket)
                self.wake_head()


def _reset_gates():
    global _registry, _registry_lock
    _registry = WeakValueDictionary()
    _registry_lock = threading.Lock()


_reset_gates()
if hasattr(os, 'register_at_fork'):
    os.register_at_fork(after_in_child=_reset_gates)


@contextmanager
def local_model_slot(url, deadline, cancel_event=None, progress=None):
    endpoint = urlsplit(url)
    if endpoint.hostname not in ('localhost', '127.0.0.1', '::1'):
        yield
        return
    key = (endpoint.scheme, endpoint.port or (443 if endpoint.scheme == 'https' else 80))
    with _registry_lock:
        gate = _registry.get(key)
        if gate is None:
            _registry[key] = gate = _Gate()
    with gate.slot(deadline, cancel_event, progress):
        yield

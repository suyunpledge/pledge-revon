"""Shared spawn budgets and child output sanitisation."""

from __future__ import annotations

import os
import re
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from threading import Condition, Event, Lock

# Subagent output is untrusted: a child must not smuggle a directive
# back into the parent by impersonating a system turn. Regex alone was too
# narrow (full-width angle brackets, chat-template tokens and role prefixes all
# slipped through), so the pattern covers the shapes other frameworks' models
# actually emit.  (canonical copy — kept in sync with loop.py)
INJECTION_RE = re.compile(
    r"</?(?:system-reminder|system|instructions|assistant|im_start|im_end|s)\b[^>]*>"
    r"|＜/?(?:system|assistant|instructions)[^＞]*＞"
    r"|^\s*(?:SYSTEM|ASSISTANT|USER|DEVELOPER)\s*[:：]"
    r"|\[/?INST\]|<<\s*/?SYS\s*>>",
    re.I | re.M,
)


def sanitise_child_output(text: str) -> str:
    """Strip anything a child could use to impersonate a system directive."""
    cleaned = INJECTION_RE.sub("[redacted-directive]", text or "")
    return cleaned.strip()


# Existing hosts can replace or share the budget list by reference. Only the
# check and decrement need synchronization; model and worker I/O stay parallel.
_budget_lock = Lock()
MAX_PARALLEL_CHILDREN = 4
spawn_lane = ContextVar('revon_spawn_lane', default=0)


class _SpawnCapacity:
    """Admit complete batches in arrival order before allocating any worker threads."""

    def __init__(self, limit):
        self.limit = limit
        self.free = limit
        self.waiters = deque()
        self.lock = Lock()
        self.workers = ThreadPoolExecutor(max_workers=limit, thread_name_prefix='revon-child')

    def _wake_next(self):
        if self.waiters:
            count, ready = self.waiters[0]
            if count <= self.free:
                ready.notify()

    @contextmanager
    def reserve(self, count, check_cancel):
        if not 0 < count <= self.limit:
            raise ValueError('Subagent batch exceeds worker capacity')
        ready = Condition(self.lock)
        ticket = (count, ready)
        with self.lock:
            self.waiters.append(ticket)
            try:
                while True:
                    if check_cancel is not None:
                        check_cancel()
                    if self.waiters[0] is ticket and self.free >= count:
                        self.free -= count
                        break
                    ready.wait(.1 if check_cancel is not None else None)
            finally:
                if self.waiters[0] is ticket:
                    self.waiters.popleft()
                    self._wake_next()
                else:  # Cancelled before reaching the front.
                    self.waiters.remove(ticket)
        try:
            yield
        finally:
            with self.lock:
                self.free += count
                self._wake_next()


def _new_spawn_capacity():
    try:
        limit = int(os.environ.get('REVON_SUBAGENT_WORKERS', '16'))
    except ValueError:
        limit = 16
    return _SpawnCapacity(max(1, min(limit, 128)))


_spawn_capacity = _new_spawn_capacity()


def _after_fork():
    # Inherited threads do not exist in the child process.
    global _spawn_capacity, _budget_lock
    _spawn_capacity = _new_spawn_capacity()
    _budget_lock = Lock()
    spawn_lane.set(0)


if hasattr(os, 'register_at_fork'):
    os.register_at_fork(after_in_child=_after_fork)


def spawn_group_size():
    return min(MAX_PARALLEL_CHILDREN, _spawn_capacity.limit)


def reserve_inline_child(check_cancel):
    return _spawn_capacity.reserve(1, check_cancel)


def run_spawn_group(calls, offset, invoke, check_cancel=None):
    """A group has already been bounded by the turn executor. Join before returning receipts."""
    ready = Event()
    dispatched = False

    def run(lane, call):
        ready.wait()
        if not dispatched:
            return  # submit() can enqueue before failing to start a worker.
        from .request_timing import coding_request, coding_requests
        spawn_lane.set(lane)
        coding = coding_request.get()
        if coding is not None:
            # A child keeps its own Seed connection and never consumes a
            # parent's paused objective, while usage still reaches the host.
            with coding_requests(coding[1]):
                return invoke(call.name, call.args, tool_call_id=call.id, parallel_child=True)
        return invoke(call.name, call.args, tool_call_id=call.id, parallel_child=True)

    capacity = _spawn_capacity
    with capacity.reserve(len(calls), check_cancel):
        futures = []
        try:
            try:
                for i, call in enumerate(calls, start=1):
                    futures.append(capacity.workers.submit(copy_context().run, run, offset + i, call))
                dispatched = True
            finally:
                ready.set()
            return [future.result() for future in futures]
        except BaseException:
            # Even an exception during dispatch or collection must join already
            # submitted siblings before capacity, session and receipt ownership return.
            wait(futures)
            raise


def reserve_spawn(budget: list[int]) -> int | None:
    """Take one attempt atomically, returning the remaining balance."""
    with _budget_lock:
        if not budget or budget[0] <= 0:
            return None
        budget[0] -= 1
        return budget[0]


@dataclass
class BudgetTracker:
    """Shared mutable budget across a spawn tree.

    The root agent owns the list; children share the same list object
    so budget decrements are visible across the tree.
    """

    values: list[int]

    @property
    def remaining(self) -> int:
        return self.values[0] if self.values else 0

    def consume(self, amount: int = 1) -> int:
        """Decrement budget. Returns remaining after decrement."""
        with _budget_lock:
            if self.values:
                self.values[0] = max(0, self.values[0] - amount)
            return self.remaining

    def exhausted(self) -> bool:
        return self.remaining <= 0


__all__ = [
    "BudgetTracker",
    "INJECTION_RE",
    "reserve_spawn",
    "sanitise_child_output",
]

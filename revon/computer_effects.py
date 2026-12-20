"""Action-specific predictions. Window events only wake the reader, never prove an effect."""
from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time

_ACTIVE = ContextVar("control_feedback", default=None)
_STATES = {"checked": ("checked", 1), "unchecked": ("checked", 0),
           "selected": ("selected", True), "expanded": ("expand_state", 1),
           "collapsed": ("expand_state", 0)}
EXPECT_SCHEMA = {"type": "object", "properties": {
    "state": {"type": "string", "enum": [*_STATES, "appeared", "disappeared"]},
    "name": {"type": "string", "maxLength": 256,
             "description": "Exact actionable control name for appeared/disappeared only"}},
    "required": ["state"], "additionalProperties": False}


def predict(action, row):
    if action == "type_text":
        return "value"
    if action in ("expand", "collapse"):
        return "expanded" if action == "expand" else "collapsed"
    if "selected" in row:
        return "selected"
    if "checked" in row:
        return "toggle"
    return "invoke"


def named_matches(snapshot, name):
    return sum(r.get("name") == name for r in snapshot["elements"])


def validate_expectation(expect, action, row, state):
    if not isinstance(expect, dict):
        raise ValueError("Invalid effect expectation")
    target = expect.get("state")
    if target in ("appeared", "disappeared"):
        name = expect.get("name")
        if (set(expect) != {"state", "name"} or not isinstance(name, str) or
                not name.strip() or len(name) > 256 or "\0" in name or state.get("truncated")
                or named_matches(state, name) != int(target == "disappeared")):
            raise ValueError("Expected control must be unique before disappearance or absent before appearance")
        return
    if not isinstance(target, str) or target not in _STATES or set(expect) != {"state"}:
        raise ValueError("Invalid control state")
    key, value = _STATES[target]
    if (key not in row or action != {"expanded": "expand", "collapsed": "collapse"}.get(target, "click")
            or (key == "checked" and row[key] == value)):
        raise ValueError("Requested state is already satisfied or incompatible with this control")


def matches(expect, snapshot, ref):
    target = expect["state"]
    if target in _STATES:
        key, value = _STATES[target]
        return any(row["ref"] == ref and row.get(key) == value for row in snapshot["elements"])
    if snapshot.get("truncated") or not snapshot["elements"]:
        return False
    return named_matches(snapshot, expect["name"]) == int(target == "appeared")


def confirm_named(read, expect, feedback, *, clock=time.perf_counter, timeout=1.25):
    """A notification may be unrelated. Require two separated, consistent observations.

    In particular, neither a single incomplete redraw nor a short-lived optimistic
    'Saved' label should authorize the next action.
    """
    deadline = clock() + timeout - feedback.probe_seconds
    settle = .05
    candidate = None
    # Short first probes for a silent provider, then back off when nothing
    # changes. Do not incur a 160ms sleep during common short UI animations.
    delays = iter((.02, .04, .05, .05, .07, .10, .14))
    while clock() < deadline:
        if feedback.token.is_set():
            raise RuntimeError('Control readback cancelled')
        after = read()
        feedback.reads += 1
        state = after['state']
        now = clock()
        if now > deadline:
            break
        if matches(expect, state, None):
            identity = (state.get('document_ref'), next(
                ((row['ref'], row.get('class')) for row in state['elements']
                 if row.get('name') == expect['name']), None))
            if candidate is not None and candidate[0] == identity:
                if now - candidate[1] >= settle:
                    feedback.confirm_gap_ms = round((now - candidate[1]) * 1000, 2)
                    return after
            else:
                candidate = identity, now
            # Do not shorten this interval even for a burst of window events.
            remaining = settle - (now - candidate[1])
            feedback.wait(min(remaining, deadline-now), quiet=True)
        else:
            candidate = None
            feedback.wait(min(next(delays, .16), deadline-now))
    raise RuntimeError('已派发操作，未持续读回预期的控件变化。请核对结果，勿重复提交。')


# MSAA event types. Subscribing is confined to one selected process and HWND subtree.
_STRUCTURE = {0x8000, 0x8001, 0x8002, 0x8003, 0x8004, 0x800C}
_EVENTS = {"value": {0x800E}, "toggle": {0x800A}, "selected": {0x8006, 0x8007, 0x800A},
           "expanded": _STRUCTURE | {0x800A}, "collapsed": _STRUCTURE | {0x800A}}


class Feedback:
    def __init__(self, prediction, token):
        self.prediction, self.token = prediction, token
        self.wake = threading.Event()
        self.armed = False
        self.listening = False
        self.hits = 0
        self.reads = 0
        self.probes = 0
        self.direct_probes = 0
        self.confirm_gap_ms = None
        self.probe_seconds = 0

    def notify(self, event):
        if self.armed and event in _EVENTS.get(self.prediction, _STRUCTURE):
            self.hits += 1
            self.wake.set()

    def wait(self, delay, *, quiet=False):
        if self.token.is_set():
            raise RuntimeError("Control readback cancelled")
        # Coalesce repeated events from sibling controls. Check cancellation
        # even when the accessibility provider sends no events.
        end = time.perf_counter() + delay
        if not quiet and delay > 0:
            time.sleep(min(delay, .005))
        while not self.token.is_set():
            left = end - time.perf_counter()
            if left <= 0 or (not quiet and self.wake.is_set()):
                break
            # Windows condition waits can round a short timer up by a whole
            # scheduler tick. Use a bounded sleep for the final few milliseconds.
            if quiet or left <= .02:
                time.sleep(min(left, .008))
            elif self.wake.wait(.015):
                break
        self.wake.clear()
        if self.token.is_set():
            raise RuntimeError("Control readback cancelled")

    def probe_name(self, factory, expect, ref):
        """Cheap readiness hint only. Never give a COM proxy to another thread."""
        started = time.perf_counter()
        try:
            try:
                exists, direct = factory(expect['name'], ref)
            except Exception:
                return  # Provider lacks a scoped lookup. Fall back to fresh snapshots.
            appearing = expect['state'] == 'appeared'
            if not appearing:
                direct = None
            # Use cheap element lookups between subtree scans. A real event
            # wakes the subtree scan immediately, even if the label is elsewhere.
            scan_at = started
            delays = iter((.03, .04, .05, .05, .05, .06))
            hits = self.hits
            while self.probes < 7:
                now = time.perf_counter()
                if now - started >= .3:
                    return
                if now < scan_at and hits == self.hits:
                    self.wait(min(scan_at-now, .012 if direct else .06))
                    now = time.perf_counter()
                    if now < scan_at and hits == self.hits and direct:
                        self.direct_probes += 1
                        try:
                            if direct():
                                return
                        except Exception:
                            direct = None
                        if time.perf_counter() - now > .003 or self.direct_probes >= 20:
                            direct = None
                        continue
                hits = self.hits
                self.probes += 1
                try:
                    found = exists()
                except Exception:
                    return
                if found == appearing or time.perf_counter() - now > .012:
                    return
                scan_at = now + next(delays, .06)
        finally:
            self.probe_seconds = time.perf_counter() - started

    @contextmanager
    def listen(self, driver):
        install = getattr(driver, 'watch_effect', None)
        if install is None:
            yield self
            return
        with install(self) as active:
            self.listening = active
            key = _ACTIVE.set(self)
            try:
                yield self
            finally:
                self.armed = False
                _ACTIVE.reset(key)


def wait_for_event(delay, sleep):
    active = _ACTIVE.get()
    if active is None or not active.listening:
        sleep(delay)
    else:
        active.wait(delay)


@contextmanager
def window_events(hwnd, pid, feedback):
    """Short-lived passive WinEvent subscription. Never read names, keystrokes or text."""
    import ctypes as c
    from ctypes import wintypes as w
    u = c.WinDLL("user32", use_last_error=True)
    callback = c.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
    u.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, callback, w.DWORD, w.DWORD, w.DWORD]
    u.SetWinEventHook.restype = w.HANDLE
    u.UnhookWinEvent.argtypes = [w.HANDLE]
    u.IsChild.argtypes = [w.HWND, w.HWND]
    ready, closed = threading.Event(), threading.Event()
    hooks = []

    @callback
    def changed(_hook, event, window, _object, _child, _thread, _time):
        if window and (window == hwnd or u.IsChild(hwnd, window)):
            feedback.notify(event)

    def pump():
        msg = w.MSG()
        u.PeekMessageW(c.byref(msg), None, 0, 0, 0)
        hook = u.SetWinEventHook(0x8000, 0x800E, None, changed, pid, 0, 0)
        if hook:
            hooks.append(hook)
        ready.set()
        try:
            while hook and not closed.is_set() and u.GetMessageW(c.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if hook:
                u.UnhookWinEvent(hook)

    thread = threading.Thread(target=pump, name='RevonControlEvent', daemon=True)
    thread.start()
    try:
        yield ready.wait(.2) and bool(hooks)
    finally:
        closed.set()
        if thread.is_alive():
            u.PostThreadMessageW(thread.native_id, 0x0012, 0, 0)
        thread.join(.3)

"""Foreground-only Win32 adapter for approved, screenshot-bound pointer gestures."""
import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager
import os
import threading
import time

from .computer_win32 import (_Input, _InputUnion, _Mouse, _HELD, _release_buttons,
                             CoordinateNotStarted)
from .pointer_motion import approach, MotionStopped


class _Event(c.Structure):
    _fields_ = [("pt", w.POINT), ("data", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", c.c_size_t)]


class MotionStop(threading.Event):
    """Wake on either a user event or the next frame, without changing global timer resolution."""

    def __init__(self):
        super().__init__()
        self._closing = threading.Lock()
        self._handles = None
        # Get a private kernel timer when available. Otherwise the normal
        # cancellable Event wait is sufficient, with coarser frame spacing.
        if os.name != 'nt':
            return
        k = self._kernel = c.WinDLL('kernel32', use_last_error=True)
        k.CreateWaitableTimerExW.argtypes = [c.c_void_p, w.LPCWSTR, w.DWORD, w.DWORD]
        k.CreateWaitableTimerExW.restype = k.CreateEventW.restype = w.HANDLE
        k.SetWaitableTimer.argtypes = [w.HANDLE, c.POINTER(c.c_int64), w.LONG, c.c_void_p, c.c_void_p, w.BOOL]
        k.WaitForMultipleObjects.argtypes = [w.DWORD, c.POINTER(w.HANDLE), w.BOOL, w.DWORD]
        k.WaitForMultipleObjects.restype = w.DWORD
        k.SetEvent.argtypes = k.CloseHandle.argtypes = [w.HANDLE]
        # CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, SYNCHRONIZE | TIMER_MODIFY_STATE
        timer = k.CreateWaitableTimerExW(None, None, 2, 0x100002)
        if timer:
            wake = k.CreateEventW(None, True, False, None)
            if wake:
                self._handles = (w.HANDLE * 2)(wake, timer)
            else:
                k.CloseHandle(timer)

    def set(self):
        super().set()
        with self._closing:
            if self._handles is not None:
                self._kernel.SetEvent(self._handles[0])

    def wait(self, timeout=None):
        if self.is_set():
            return True
        handles = self._handles
        if handles is not None and timeout is not None and 0 < timeout <= 1:
            due = c.c_int64(-max(1, round(timeout * 10_000_000)))
            if self._kernel.SetWaitableTimer(handles[1], c.byref(due), 0, None, None, False):
                result = self._kernel.WaitForMultipleObjects(2, handles, False, int(timeout*1000) + 25)
                if result in (0, 1):
                    return self.is_set()
        return super().wait(timeout)

    def close(self):
        # Called by the only waiting thread after its gesture. A late hook
        # callback can still set the Python event safely after teardown.
        with self._closing:
            if self._handles is not None:
                for handle in self._handles:
                    self._kernel.CloseHandle(handle)
                self._handles = None


@contextmanager
def watch_mouse():
    """A short-lived, passive takeover switch. Never store or suppress user events."""
    u = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    hook_type = c.WINFUNCTYPE(c.c_ssize_t, c.c_int, w.WPARAM, w.LPARAM)
    u.SetWindowsHookExW.argtypes = [c.c_int, hook_type, w.HMODULE, w.DWORD]
    u.SetWindowsHookExW.restype = w.HANDLE
    u.UnhookWindowsHookEx.argtypes = [w.HANDLE]
    u.CallNextHookEx.argtypes = [w.HANDLE, c.c_int, w.WPARAM, w.LPARAM]
    u.CallNextHookEx.restype = c.c_ssize_t
    kernel.GetModuleHandleW.restype = w.HMODULE
    marker = int.from_bytes(os.urandom(4), "little") or 1
    stop, ready, closing = MotionStop(), threading.Event(), threading.Event()

    @hook_type
    def monitor(code, event, address):
        if code == 0 and not closing.is_set():
            record = _Event.from_address(address)
            if not (record.flags & 1 and record.extra == marker):
                stop.set()
        return u.CallNextHookEx(None, code, event, address)

    def pump():
        msg = w.MSG()
        u.PeekMessageW(c.byref(msg), None, 0, 0, 0)
        hook = u.SetWindowsHookExW(14, monitor, kernel.GetModuleHandleW(None), 0)
        if not hook:
            stop.set()
        ready.set()
        try:
            while hook and not closing.is_set() and u.GetMessageW(c.byref(msg), None, 0, 0) > 0:
                pass
        finally:
            if not closing.is_set():
                stop.set()
            if hook:
                u.UnhookWindowsHookEx(hook)

    thread = threading.Thread(target=pump, name="RevonPointerStop", daemon=True)
    try:
        thread.start()
        if not ready.wait(1) or stop.is_set():
            raise CoordinateNotStarted("Mouse takeover monitor unavailable or user active")
        yield stop, marker
    finally:
        closing.set()
        if thread.is_alive():
            u.PostThreadMessageW(thread.native_id, 0x0012, 0, 0)
            thread.join(1)
        stop.close()


def _region(region):
    """Read only the small approved client patch. No full-screen frame or file."""
    x, y, side = region
    u, g = c.WinDLL("user32"), c.WinDLL("gdi32")
    u.GetDC.restype = w.HDC
    u.ReleaseDC.argtypes = [w.HWND, w.HDC]
    g.CreateCompatibleDC.argtypes = [w.HDC]
    g.CreateCompatibleDC.restype = w.HDC
    g.CreateDIBSection.argtypes = [w.HDC, c.c_void_p, w.UINT, c.POINTER(c.c_void_p), w.HANDLE, w.DWORD]
    g.CreateDIBSection.restype = w.HBITMAP
    g.SelectObject.argtypes = [w.HDC, w.HANDLE]
    g.SelectObject.restype = w.HANDLE
    g.BitBlt.argtypes = [w.HDC, c.c_int, c.c_int, c.c_int, c.c_int, w.HDC, c.c_int, c.c_int, w.DWORD]
    g.DeleteDC.argtypes = [w.HDC]
    g.DeleteObject.argtypes = [w.HANDLE]
    src = u.GetDC(None)
    dc = g.CreateCompatibleDC(src)
    # BITMAPINFOHEADER, 32-bit top-down BGRX, uncompressed
    header = (w.DWORD * 10)(40, side, -side, (32 << 16) | 1)
    pixels = c.c_void_p()
    bitmap = g.CreateDIBSection(dc, header, 0, c.byref(pixels), None, 0)
    old = None
    try:
        if not (src and dc and bitmap and pixels.value):
            raise MotionStopped("Cannot allocate visual feedback patch")
        old = g.SelectObject(dc, bitmap)
        if (not old or not g.BitBlt(dc, 0, 0, side, side, src, x, y, 0x00CC0020)
                or not g.GdiFlush()):
            raise MotionStopped("Cannot read visual target")
        return c.string_at(pixels, side * side * 4)
    finally:
        if old:
            g.SelectObject(dc, old)
        if bitmap:
            g.DeleteObject(bitmap)
        if dc:
            g.DeleteDC(dc)
        if src:
            u.ReleaseDC(None, src)


def _position(u):
    pt = w.POINT()
    if not u.GetCursorPos(c.byref(pt)):
        raise MotionStopped("Cannot verify cursor")
    return pt.x, pt.y


def perform(driver, prepared, frame, *, action, token, watch, end=None, radius=0):
    """The caller holds the desktop input lock and has revalidated both endpoints."""
    u = driver.u
    stop, marker = watch
    driver._declare_input()
    u.WindowFromPoint.argtypes = [w.POINT]
    u.WindowFromPoint.restype = w.HWND
    u.GetAncestor.argtypes = [w.HWND, w.UINT]
    u.GetAncestor.restype = w.HWND
    geometry = {k: frame[k] for k in ("rect", "client_rect", "dpi")}
    ox, oy = frame["rect"][:2]
    left, top, width, height = [u.GetSystemMetrics(i) for i in range(76, 80)]
    held = sent = False
    expected = _position(u)
    started = time.perf_counter()

    def guard():
        if stop.is_set() or _position(u) != expected:
            stop.set()
            raise MotionStopped("Mouse taken over; control returned to user")
        if token.is_set() or time.perf_counter() - started > 5:
            raise MotionStopped("Mouse operation cancelled or timed out")
        if u.GetForegroundWindow() != driver.window or driver.geometry() != geometry:
            raise MotionStopped("Foreground, window geometry or DPI changed")
        if any(u.GetAsyncKeyState(k) & 0x8000 for k in _HELD if not (k == 1 and held)):
            raise MotionStopped("User input in progress")
        state = driver._input_thread()
        if state.menu or state.move or (state.capture and not (
                held and u.GetAncestor(state.capture, 2) == driver.window)):
            raise MotionStopped("Unexpected mouse capture or menu")

    def hit(point, endpoint=None):
        x, y = point
        hwnd = u.WindowFromPoint(w.POINT(x, y))
        owner = w.DWORD()
        if hwnd:
            u.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if not hwnd or owner.value != driver.process_id or u.GetAncestor(hwnd, 2) != driver.window:
            raise MotionStopped("Pointer target covered or outside selected window")
        if endpoint is not None:
            current = driver.prepare_coordinate(frame, x - ox, y - oy)
            if hwnd != endpoint["window"] or current["window"] != hwnd:
                raise MotionStopped("Pointer target is no longer the approved control")

    def event(flags, dx=0, dy=0):
        return _Input(0, _InputUnion(mouse=_Mouse(dx, dy, 0, flags, 0, marker)))

    def send(*events):
        nonlocal sent
        guard()
        sent = True
        driver._send(events, _release_buttons)

    def move(point):
        nonlocal expected
        x, y = point
        if not (left <= x < left+width and top <= y < top+height):
            raise MotionStopped("Pointer path outside virtual desktop")
        if held:
            hit(point)
        send(event(0xC001, ((x-left)*65536+32768)//width, ((y-top)*65536+32768)//height))
        expected = point

    def travel(endpoint, anchor):
        goal = ox + endpoint["pixel_x"], oy + endpoint["pixel_y"]

        def observe():
            candidate = anchor.locate(_region(anchor.region))
            hit(candidate, endpoint)
            return candidate

        hit(goal, endpoint)
        fixed = None
        if not anchor and not held and action != "move":
            # A click or drag start still needs a local check if hover reflows
            # the canvas. A plain coordinate cannot authorize a different point.
            l, t, r, b = geometry["client_rect"]
            x, y = goal
            half = min(14, x-l, y-t, r-x-1, b-y-1)
            region = (x-half, y-half, 2*half+1)
            fixed = _region(region)
        result = approach(expected, goal, move=move, guard=guard,
                          observe=observe if anchor else None, dragging=held, sleep=stop.wait)
        hit(result["point"], endpoint)
        if fixed is not None:
            from .pointer_vision import verify_fixed
            verify_fixed(fixed, _region(region))
        guard()
        x, y = result.pop("point")
        result.update(x=x-ox, y=y-oy)
        return result

    try:
        guard()
        anchor = None
        if radius:
            from .pointer_vision import VisualAnchor
            target = end or prepared
            anchor = VisualAnchor(frame, (target["pixel_x"], target["pixel_y"]), radius)
            if anchor.locate(_region(anchor.region)) != anchor.center:
                raise MotionStopped("Visual target changed before movement")
        if end:
            hit((ox + end["pixel_x"], oy + end["pixel_y"]), end)
        legs = [travel(prepared, None if end else anchor)]
        if action == "drag":
            send(event(2))
            held = True
            legs.append(travel(end, anchor))
        elif action == "click":
            send(event(2), event(4))
        return {"action": action, "legs": legs, "elapsed_ms": round((time.perf_counter()-started)*1000, 1)}
    except Exception as exc:
        if sent:
            raise RuntimeError(f"{exc}; pointer input already started, observe before any further action") from exc
        raise CoordinateNotStarted(str(exc)) from exc
    finally:
        if held:
            # A takeover must never strand the injected button or move back to the target.
            driver._send([event(4)], _release_buttons)

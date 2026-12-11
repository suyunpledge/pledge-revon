"""Regression for a release configured with a model offering all five effort levels."""

import ctypes
import json
import os
import sys
import time
from pathlib import Path

import win32api
import win32con
import win32gui
import win32process
from comtypes import COMError
from pywinauto import Desktop
from pywinauto.findwindows import ElementNotFoundError

pid = int(sys.argv[1])
if not __debug__:
    raise RuntimeError("Desktop acceptance requires Python assertions")
levels = ["off", "low", "medium", "high", "contemplate"]
labels = ["默认", "轻量", "标准", "深入", "沉思"]


def wait(check, message, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.07)
    raise RuntimeError(message)


def main_hwnd():
    found = []

    def locate(h, _):
        if (
            win32gui.IsWindowVisible(h)
            and win32process.GetWindowThreadProcessId(h)[1] == pid
            and win32gui.GetWindowText(h).endswith(" - Revon")
        ):
            found.append(h)

    win32gui.EnumWindows(locate, None)
    return found[0] if found else None


def effort_button(window):
    return next(
        (
            w
            for w in window.descendants(control_type="Button")
            if w.element_info.automation_id.endswith(".effortButton")
        ),
        None,
    )


def ready_window():
    handle = main_hwnd()
    if handle:
        candidate = Desktop(backend="uia").window(handle=handle)
        try:
            control = effort_button(candidate)
            if control:
                return handle, candidate, control.element_info.name
        except (COMError, ElementNotFoundError):
            # Qt may replace the initial HWND or register its UIA provider after showing it.
            return None
    return None


hwnd, win, initial = wait(ready_window, "Qt did not expose the thinking button", 45)
original_geometry = win32gui.GetWindowPlacement(hwnd)
win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)


def button():
    return effort_button(win)


original_level = next(i for i, label in enumerate(labels) if initial.endswith(label))


def sliders():
    return [
        s
        for s in win.descendants(control_type="Slider")
        if s.element_info.automation_id.endswith(".effortSlider")
    ]


def post(msg, x, y, flags=0):
    a, b = win32gui.ScreenToClient(hwnd, (round(x), round(y)))
    win32gui.PostMessage(hwnd, msg, flags, win32api.MAKELONG(a, b))


def open_panel():
    assert not sliders()
    r = button().rectangle()
    x = (r.left + r.right) / 2
    y = (r.top + r.bottom) / 2
    post(win32con.WM_LBUTTONDOWN, x, y, win32con.MK_LBUTTON)
    time.sleep(0.06)
    post(win32con.WM_LBUTTONUP, x, y)
    return wait(sliders, "Click did not open the panel")[0]


def dismiss():
    if sliders():
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, win32con.VK_ESCAPE, 0)
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, win32con.VK_ESCAPE, 0)
        wait(lambda: not sliders(), "Panel did not close")


dpi = ctypes.windll.user32.GetDpiForWindow(hwnd) / 96


def bounds(sl):
    p = sl.parent().rectangle()
    b = button().rectangle()
    s = sl.rectangle()
    error = (p.left + p.right - b.left - b.right) / 2
    gap = b.top - p.bottom
    assert abs(error) <= 1.5 and abs(gap - 8 * dpi) <= 1.5, (p, b, error, gap)
    assert abs(s.height() - 44 * dpi) <= 1.5, (s, dpi)
    return {
        "centerErrorPx": error,
        "gapPx": gap,
        "sliderWidthPx": s.width(),
        "sliderHeightPx": s.height(),
    }


def drag(sl, target):
    r = sl.rectangle()
    left = r.left + 21 * dpi
    travel = r.width() - 42 * dpi
    current = sl.iface_range_value.CurrentValue
    x0 = left + current * travel / 4
    x1 = left + target * travel / 4
    y = (r.top + r.bottom) / 2
    post(win32con.WM_LBUTTONDOWN, x0, y, win32con.MK_LBUTTON)
    for step in range(1, 13):
        time.sleep(0.025)
        post(win32con.WM_MOUSEMOVE, x0 + (x1 - x0) * step / 12, y, win32con.MK_LBUTTON)
    time.sleep(0.05)
    post(win32con.WM_LBUTTONUP, x1, y)
    wait(
        lambda: (
            sl.iface_range_value.CurrentValue == target
            and button().element_info.name.endswith(labels[target])
        ),
        "readback mismatch for " + labels[target],
    )
    return {"level": target, "label": button().element_info.name}


work = win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd))["Work"]
win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
win32gui.SetWindowPos(
    hwnd,
    0,
    0,
    0,
    1480,
    970,
    win32con.SWP_NOZORDER | win32con.SWP_NOMOVE | win32con.SWP_NOACTIVATE,
)
time.sleep(0.5)
l, t, r, b = win32gui.GetWindowRect(hwnd)
width = r - l
height = b - t
left = (work[0] + work[2] - width) // 2
top = (work[1] + work[3] - height) // 2
win32gui.SetWindowPos(
    hwnd,
    0,
    left,
    top,
    0,
    0,
    win32con.SWP_NOSIZE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
)
rows = []
try:
    for state, targets in [
        ("centered", [1, 2]),
        ("maximized", [4, 3]),
        ("restored", [1, 0]),
    ]:
        if state == "maximized":
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        if state == "restored":
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.45)
        rect = win32gui.GetWindowRect(hwnd)
        assert (win32gui.GetWindowPlacement(hwnd)[1] == win32con.SW_SHOWMAXIMIZED) == (
            state == "maximized"
        )
        if state != "maximized":
            assert all(
                abs(i - j) <= 2
                for i, j in zip(rect, (left, top, left + width, top + height))
            ), (rect, state)
        sl = open_panel()
        geo = bounds(sl)
        readbacks = []
        for target in targets:
            readbacks.append(drag(sl, target))
            bounds(sl)
        rows.append(dict(state=state, window=rect, **geo, readbacks=readbacks))
        print(rows[-1], flush=True)
        dismiss()
finally:
    if not button().element_info.name.endswith(labels[original_level]):
        sl = sliders()[0] if sliders() else open_panel()
        drag(sl, original_level)
    dismiss()
    win32gui.SetWindowPlacement(hwnd, original_geometry)
(Path(os.environ["REVON_QA_OUTPUT"]) / "desktop-acceptance.json").write_text(
    json.dumps(
        {"dpi": dpi, "pid": pid, "original": levels[original_level], "results": rows},
        ensure_ascii=False,
        indent=2,
    ),
    encoding="utf-8",
)

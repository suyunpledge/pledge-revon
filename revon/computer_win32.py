"""Bounded Windows controls and explicitly approved physical coordinate input.

The trusted host selects an HWND AND owner PID. This is deliberately not a
general browser/UIA driver: unsupported controls advertise no native actions.
Visual clicks have a separate screenshot, approval and final hit-test lifecycle.
"""
import ctypes as c
from ctypes import wintypes as w
import os
import time
from contextlib import contextmanager


class CoordinateNotStarted(RuntimeError):
    """Driver rejected a coordinate before any input message was dispatched."""


@contextmanager
def dpi_context(u, context=-4):
    u.SetThreadDpiAwarenessContext.argtypes = [w.HANDLE]
    u.SetThreadDpiAwarenessContext.restype = w.HANDLE
    old = u.SetThreadDpiAwarenessContext(w.HANDLE(context))
    if not old: raise CoordinateNotStarted('Cannot establish DPI coordinate space')
    try: yield
    finally: u.SetThreadDpiAwarenessContext(old)


class _Mouse(c.Structure):
    _fields_=[('dx',w.LONG),('dy',w.LONG),('data',w.DWORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]
class _Key(c.Structure):
    _fields_=[('vk',w.WORD),('scan',w.WORD),('flags',w.DWORD),('time',w.DWORD),('extra',c.c_size_t)]
class _InputUnion(c.Union): _fields_=[('mouse',_Mouse),('key',_Key)]
class _Input(c.Structure): _fields_=[('type',w.DWORD),('value',_InputUnion)]
class _ThreadInfo(c.Structure):
    _fields_=[('size',w.DWORD),('flags',w.DWORD),('active',w.HWND),('focus',w.HWND),
              ('capture',w.HWND),('menu',w.HWND),('move',w.HWND),('caret',w.HWND),('rect',w.RECT)]

# Mouse buttons, Shift/Ctrl/Alt and both Win keys held by the user block injected input.
_HELD=(1,2,4,16,17,18,91,92)
_MOUSE={'click':(2,4,1),'double_click':(2,4,2),'right_click':(8,16,1)}
_MODIFIERS={'ctrl':0x11,'shift':0x10,'alt':0x12}
_EXTENDED={0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28,0x2D,0x2E,0x5D}
_NAMED={'enter':0x0D,'tab':0x09,'esc':0x1B,'backspace':0x08,'delete':0x2E,'insert':0x2D,'space':0x20,
        'up':0x26,'down':0x28,'left':0x25,'right':0x27,'home':0x24,'end':0x23,'pageup':0x21,'pagedown':0x22,
        'menu':0x5D,**{f'f{n}':0x6F+n for n in range(1,13)}}
_ALIASES={'control':'ctrl','return':'enter','escape':'esc','del':'delete','pgup':'pageup','pgdn':'pagedown',
          'apps':'menu','arrowup':'up','arrowdown':'down','arrowleft':'left','arrowright':'right'}
# Window/session switching and closing stay with the user even when approved.
_BLOCKED={'alt+f4','alt+tab','alt+shift+tab','alt+esc','ctrl+esc','ctrl+shift+esc','ctrl+alt+delete','ctrl+w','ctrl+f4'}
KEY_NAMES=tuple(sorted(_NAMED))


def _key_event(vk=0, scan=0, flags=0):
    return _Input(1,_InputUnion(key=_Key(vk,scan,flags,0,0)))


def parse_key(combo):
    """'Ctrl+Shift+S' -> canonical 'ctrl+shift+s' and virtual keys; raises ValueError."""
    if not isinstance(combo,str) or not combo.strip() or len(combo)>40:
        raise ValueError('Key must be a short combination such as enter or ctrl+s')
    parts=[_ALIASES.get(p.strip().lower(),p.strip().lower()) for p in combo.split('+')]
    *mods,base=parts
    if not base or len(set(mods))!=len(mods) or any(m not in _MODIFIERS for m in mods):
        raise ValueError(f'Use ctrl/shift/alt modifiers and one key, not {combo!r}')
    mods=[m for m in ('ctrl','alt','shift') if m in mods]
    if base in _NAMED: vk=_NAMED[base]
    elif len(base)==1 and base.isascii() and base.isalnum():
        if not {'ctrl','alt'} & set(mods):
            raise ValueError('Plain characters are text: use computer_type')
        vk=ord(base.upper())
    else:
        raise ValueError(f'Unsupported key {base!r}; allowed: {", ".join(KEY_NAMES)}, or ctrl/alt + letter/digit')
    canonical='+'.join(mods+[base])
    if canonical in _BLOCKED:
        raise ValueError(f'{canonical} switches or closes windows and is never sent; ask the user to do it')
    return canonical,[_MODIFIERS[m] for m in mods],vk


def keyboard_events(*, text=None, key=None, repeat=1):
    """Text as UTF-16 Unicode keystrokes (newline/tab as Enter/Tab), or one whitelisted combo."""
    events=[]
    def press(vk):
        extended=1 if vk in _EXTENDED else 0
        events.extend((_key_event(vk,0,extended),_key_event(vk,0,extended|2)))
    if text is not None:
        for char in text.replace('\r\n','\n'):
            if char in '\n\t': press(0x0D if char=='\n' else 0x09); continue
            if ord(char)<32 or ord(char)==127: raise ValueError('Text contains control characters')
            data=char.encode('utf-16-le')
            for i in range(0,len(data),2):
                unit=int.from_bytes(data[i:i+2],'little')
                events.extend((_key_event(0,unit,4),_key_event(0,unit,6)))
        return events
    _,mods,vk=parse_key(key)
    for _ in range(repeat):
        events.extend(_key_event(m) for m in mods)
        press(vk)
        events.extend(_key_event(m,0,2) for m in reversed(mods))
    return events


def _release_keys(sent):
    held={}
    for event in sent:
        k=event.value.key; ident=(k.vk,k.scan)
        if k.flags&2: held.pop(ident,None)
        else: held[ident]=k.flags
    return [_key_event(vk,scan,flags|2) for (vk,scan),flags in reversed(list(held.items()))]


def _release_buttons(sent):
    held=None
    for event in sent:
        flags=event.value.mouse.flags
        if flags in (2,8): held=flags*2
        elif flags in (4,16): held=None
    return [_Input(0,_InputUnion(mouse=_Mouse(0,0,0,held,0,0)))] if held else []


def list_windows(*, exclude_pid=None):
    """User-requested picker inventory; no pixels, focus changes or input."""
    if os.name != 'nt':
        raise RuntimeError('Window selection requires Windows')
    u = c.WinDLL('user32', use_last_error=True)
    callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u.EnumWindows.argtypes = [callback_type, w.LPARAM]
    u.IsWindowVisible.argtypes = [w.HWND]
    u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    rows = []
    def visit(window, _):
        owner = w.DWORD()
        u.GetWindowThreadProcessId(window, c.byref(owner))
        title = c.create_unicode_buffer(512)
        if owner.value != exclude_pid and u.IsWindowVisible(window):
            u.GetWindowTextW(window, title, len(title))
            if title.value:
                rows.append({'window': int(window), 'process_id': owner.value, 'title': title.value})
        return len(rows) < 128
    u.EnumWindows(callback_type(visit), 0)
    return rows


def is_edge_process(pid):
    if os.name != 'nt':
        return False
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    process = kernel.OpenProcess(0x1000, False, pid)
    if not process:
        return False
    try:
        path = c.create_unicode_buffer(32768)
        size = w.DWORD(len(path))
        return bool(kernel.QueryFullProcessImageNameW(process, 0, path, c.byref(size))
                    and os.path.basename(path.value).lower() == 'msedge.exe')
    finally:
        kernel.CloseHandle(process)


class WindowsControlDriver:
    def __init__(self, window, process_id, *, edge_page=False):
        if os.name != 'nt':
            raise RuntimeError('Windows controls require Windows')
        self.window, self.process_id = int(window), int(process_id)
        self._capture_worker = None
        self.edge_page = edge_page
        self._edge_document_id = None
        if edge_page and not is_edge_process(self.process_id):
            raise ValueError('请选择普通 Microsoft Edge 窗口。')
        self.target_id = f'win32:{self.process_id}:{self.window}'
        self.u = c.WinDLL('user32', use_last_error=True)
        self.u.IsWindow.argtypes = [w.HWND]
        self.u.IsChild.argtypes = [w.HWND, w.HWND]
        self.u.IsWindowEnabled.argtypes = [w.HWND]
        self.u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
        self.u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        self.u.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        self.u.GetWindowLongW.argtypes = [w.HWND, c.c_int]
        self.callback_type = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.u.EnumChildWindows.argtypes = [w.HWND, self.callback_type, w.LPARAM]
        self.u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM,
                                             w.UINT, w.UINT, c.POINTER(c.c_size_t)]
        self.u.SendMessageTimeoutW.restype = w.LPARAM
        self._validate_identity()

    def background_controls(self):
        from .computer_background import window_controls
        self._validate_identity()
        if self.edge_page:
            return window_controls(self.window, self.process_id, edge_page=True, verify_document=self._verify_edge_document)
        return window_controls(self.window, self.process_id)

    def _verify_edge_document(self, document_id):
        if self._edge_document_id is not None and self._edge_document_id != document_id:
            raise ValueError('已选择的 Edge 网页发生变化，请重新选择网页后再授权。')
        self._edge_document_id = document_id

    def watch_effect(self, feedback):
        from contextlib import nullcontext
        from .computer_effects import window_events
        self._validate_identity()
        # A single-page grant cannot subscribe to the whole browser.
        return nullcontext(False) if self.edge_page else window_events(self.window, self.process_id, feedback)

    def bind_capture(self):
        """The host replaces the session on grant changes, even for the same HWND."""
        if self.edge_page:
            return None
        from .capture_worker import CaptureWorker
        self._capture_worker = CaptureWorker(self.window, self.process_id)
        return self._capture_worker

    def _capture(self, **options):
        self._validate()
        worker = self._capture_worker
        if worker is not None:
            return worker.capture(**options)
        from .computer_capture import capture_window
        return capture_window(self.window, self.process_id, **options)

    def screenshot(self, *, cancelled=None):
        return self._capture(cancelled=cancelled)

    def inspect_screenshot(self, options, *, cancelled=None):
        return self._capture(cancelled=cancelled, inspect=options, timeout=18 if options.get('target') else 8)

    def observed_screenshot(self, *, cancelled=None):
        """Provide local control state with an ordinary or post-action screenshot."""
        try:
            return self.inspect_screenshot({'list_controls': True}, cancelled=cancelled)
        except TimeoutError:
            frame = self.screenshot(cancelled=cancelled)
            frame['local'] = {'source': 'visfunc_uia', 'status': 'timeout'}
            return frame

    def geometry(self):
        self._validate()
        self.u.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        self.u.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
        self.u.GetDpiForWindow.argtypes = [w.HWND]
        self.u.GetDpiForWindow.restype = w.UINT
        with dpi_context(self.u):
            rect, client, origin = w.RECT(), w.RECT(), w.POINT()
            if not (self.u.GetWindowRect(self.window, c.byref(rect)) and
                    self.u.GetClientRect(self.window, c.byref(client)) and
                    self.u.ClientToScreen(self.window, c.byref(origin))):
                raise CoordinateNotStarted('Window geometry unavailable')
            return {'rect': [rect.left,rect.top,rect.right,rect.bottom],
                    'client_rect': [origin.x,origin.y,origin.x+client.right,origin.y+client.bottom],
                    'dpi': int(self.u.GetDpiForWindow(self.window))}

    def _client_point(self, window, sx, sy):
        self.u.GetWindowDpiAwarenessContext.argtypes = [w.HWND]
        self.u.GetWindowDpiAwarenessContext.restype = w.HANDLE
        self.u.PhysicalToLogicalPointForPerMonitorDPI.argtypes = [w.HWND,c.POINTER(w.POINT)]
        self.u.ScreenToClient.argtypes = [w.HWND,c.POINTER(w.POINT)]
        point = w.POINT(sx,sy)
        with dpi_context(self.u, self.u.GetWindowDpiAwarenessContext(window)):
            if not (self.u.PhysicalToLogicalPointForPerMonitorDPI(window,c.byref(point)) and
                    self.u.ScreenToClient(window,c.byref(point))):
                raise CoordinateNotStarted('Cannot map physical screenshot to target client coordinates')
        return point

    def prepare_coordinate(self, frame, x, y):
        """Resolve only descendants of the bound root; no desktop hit-test/focus."""
        if self.geometry() != {k:frame[k] for k in ('rect','client_rect','dpi')}:
            raise CoordinateNotStarted('Window geometry changed; capture again')
        sx,sy = frame['rect'][0]+x, frame['rect'][1]+y
        left,top,right,bottom = frame['client_rect']
        if not (left <= sx < right and top <= sy < bottom):
            raise CoordinateNotStarted('Only the selected window client area is clickable')
        self.u.ChildWindowFromPointEx.argtypes = [w.HWND,w.POINT,w.UINT]
        self.u.ChildWindowFromPointEx.restype = w.HWND
        self.u.IsWindowVisible.argtypes = [w.HWND]
        window = self.window
        for _ in range(32):
            owner = w.DWORD(); self.u.GetWindowThreadProcessId(window,c.byref(owner))
            if (owner.value != self.process_id or not self.u.IsWindowVisible(window)
                    or not self.u.IsWindowEnabled(window)):
                raise CoordinateNotStarted('Click target is unavailable or disabled')
            point = self._client_point(window,sx,sy)
            with dpi_context(self.u, self.u.GetWindowDpiAwarenessContext(window)):
                child = self.u.ChildWindowFromPointEx(window,point,0)
            if not child: raise CoordinateNotStarted('No client target at this point')
            if child == window:
                if not (0 <= point.x <= 32767 and 0 <= point.y <= 32767):
                    raise CoordinateNotStarted('Target coordinates exceed message range')
                return {'window':int(window), 'x':point.x, 'y':point.y,
                        'pixel_x':x, 'pixel_y':y}
            if not self.u.IsChild(self.window,child):
                raise CoordinateNotStarted('Point resolved outside the selected window')
            window = child
        raise CoordinateNotStarted('Target nesting exceeds inspection budget')

    def activate_for_click(self, *, cancelled=None):
        self._validate()
        if cancelled is not None and cancelled.is_set(): raise CoordinateNotStarted('Click cancelled during activation')
        self.u.SetForegroundWindow.argtypes=[w.HWND]
        self.u.GetForegroundWindow.restype=w.HWND
        # Windows may deny background focus requests. A visible background window
        # can still receive a normal physical click; final hit-testing is mandatory.
        self.u.SetForegroundWindow(self.window)

    def activate_for_keyboard(self, *, cancelled=None, timeout=1.0):
        """Keys go to whatever has focus, so the target must really become foreground."""
        self.activate_for_click(cancelled=cancelled)
        deadline=time.monotonic()+timeout
        while int(self.u.GetForegroundWindow() or 0)!=self.window:
            if cancelled is not None and cancelled.is_set(): raise CoordinateNotStarted('Input cancelled during activation')
            if time.monotonic()>deadline:
                raise CoordinateNotStarted('Windows kept another window in front; click inside the target first')
            time.sleep(.03)

    def _declare_input(self):
        self.u.GetForegroundWindow.restype=w.HWND
        self.u.GetAsyncKeyState.argtypes=[c.c_int];self.u.GetAsyncKeyState.restype=c.c_short
        self.u.GetGUIThreadInfo.argtypes=[w.DWORD,c.POINTER(_ThreadInfo)]
        self.u.SendInput.argtypes=[w.UINT,c.POINTER(_Input),c.c_int];self.u.SendInput.restype=w.UINT

    def _input_thread(self, thread_id=0):
        info = _ThreadInfo()
        info.size = c.sizeof(info)
        if not self.u.GetGUIThreadInfo(thread_id, c.byref(info)):
            raise CoordinateNotStarted('Foreground input thread unavailable on this desktop; no input was sent')
        return info

    def _send(self, events, release):
        """One SendInput batch: nothing interleaves. A partial insert only releases what it pressed."""
        inputs=(_Input*len(events))(*events)
        sent=self.u.SendInput(len(events),inputs,c.sizeof(_Input))
        if sent!=len(events):
            for event in release(list(events[:max(0,sent)])):
                self.u.SendInput(1,c.byref(event),c.sizeof(_Input))
            raise RuntimeError(f'Native input outcome unknown: {sent}/{len(events)} input events inserted; do not replay')

    def _scoped_keyboard_target(self, info):
        if info.active != self.window or not (info.focus or info.menu):
            return None
        for hwnd in (info.focus, info.menu):
            if hwnd and hwnd != self.window:
                owner = w.DWORD()
                self.u.GetWindowThreadProcessId(hwnd, c.byref(owner))
                if owner.value != self.process_id or not self.u.IsChild(self.window, hwnd):
                    return None
        return int(info.focus or 0), int(info.menu or 0)

    def keyboard_target(self):
        """Optional screenshot witness, from the selected window's own input queue."""
        if getattr(self, 'edge_page', False):
            return None
        owner = w.DWORD()
        thread_id = self.u.GetWindowThreadProcessId(self.window, c.byref(owner))
        if not thread_id or owner.value != self.process_id:
            return None
        self._declare_input()
        try:
            return self._scoped_keyboard_target(self._input_thread(thread_id))
        except CoordinateNotStarted:
            return None

    def keyboard_input(self, frame, events, *, cancelled=None, expected_target=None):
        """Approved keystrokes for the foreground selected window only (see keyboard_events)."""
        if self.geometry() != {k:frame[k] for k in ('rect','client_rect','dpi')}:
            raise CoordinateNotStarted('Window geometry changed; capture again')
        self._declare_input()
        owner=w.DWORD()
        foreground=self.u.GetForegroundWindow()
        self.u.GetWindowThreadProcessId(foreground,c.byref(owner))
        if int(foreground or 0)!=self.window or owner.value!=self.process_id:
            raise CoordinateNotStarted('Selected window is not in front; keystrokes would reach another window')
        if any(self.u.GetAsyncKeyState(key)&0x8000 for key in _HELD):
            raise CoordinateNotStarted('User mouse or keyboard input is active; try again')
        info = self._input_thread()
        # Keyboard navigation inside the selected window's menu is supported.
        if info.capture or info.move:
            raise CoordinateNotStarted('Desktop has mouse capture or a window move in progress')
        current = self._scoped_keyboard_target(info)
        if current is None or expected_target is not None and current != expected_target:
            raise CoordinateNotStarted('Keyboard focus or menu owner changed; observe the selected window again')
        if self.u.GetForegroundWindow() != self.window:
            raise CoordinateNotStarted('Selected window lost foreground before keyboard input')
        if cancelled is not None and cancelled.is_set(): raise CoordinateNotStarted('Input cancelled before dispatch')
        self._send(events,_release_keys)

    @contextmanager
    def pointer_session(self):
        from functools import partial
        from .computer_pointer import perform, watch_mouse
        with dpi_context(self.u), watch_mouse() as watch:
            yield watch[0], partial(perform, self, watch=watch)

    def coordinate_click(self, prepared, frame, *, cancelled=None, action='click', amount=3):
        if action not in _MOUSE and action not in ('scroll_up','scroll_down'):
            raise CoordinateNotStarted('Unsupported pointer action')
        if self.prepare_coordinate(frame,prepared['pixel_x'],prepared['pixel_y']) != prepared:
            raise CoordinateNotStarted('Click target changed after approval')
        if cancelled is not None and cancelled.is_set():
            raise CoordinateNotStarted('Click cancelled before dispatch')
        sx,sy=frame['rect'][0]+prepared['pixel_x'],frame['rect'][1]+prepared['pixel_y']
        self.u.WindowFromPoint.argtypes=[w.POINT];self.u.WindowFromPoint.restype=w.HWND
        self.u.GetAncestor.argtypes=[w.HWND,w.UINT];self.u.GetAncestor.restype=w.HWND
        self.u.GetSystemMetrics.argtypes=[c.c_int]
        self._declare_input()
        Input,Union,Mouse=_Input,_InputUnion,_Mouse
        with dpi_context(self.u):
            hit=self.u.WindowFromPoint(w.POINT(sx,sy))
            owner=w.DWORD();self.u.GetWindowThreadProcessId(hit,c.byref(owner))
            if (not hit or int(hit) != prepared['window'] or owner.value != self.process_id
                    or self.u.GetAncestor(hit, 2) != self.window):
                raise CoordinateNotStarted('Click point is covered or its control changed; capture again')
            if any(self.u.GetAsyncKeyState(key) & 0x8000 for key in _HELD):
                raise CoordinateNotStarted('User mouse or modifier key is held; no pointer input was sent')
            info = self._input_thread()
            if info.capture or info.menu or info.move:
                raise CoordinateNotStarted('Desktop has mouse capture, a menu or a window move in progress')
            left,top=self.u.GetSystemMetrics(76),self.u.GetSystemMetrics(77)
            width,height=self.u.GetSystemMetrics(78),self.u.GetSystemMetrics(79)
            if not (width>1 and height>1 and left<=sx<left+width and top<=sy<top+height):
                raise CoordinateNotStarted('Click is outside the virtual desktop')
            x,y=round((sx-left)*65535/(width-1)),round((sy-top)*65535/(height-1))
            move=Input(0,Union(mouse=Mouse(x,y,0,0xC001,0,0)))
            if action.startswith('scroll'):
                if self.u.GetForegroundWindow() != self.window:
                    raise CoordinateNotStarted('Selected window is not in front; wheel routing is ambiguous')
                notches=max(1,min(10,int(amount)))*(1 if action=='scroll_up' else -1)
                events=[move,Input(0,Union(mouse=Mouse(0,0,(notches*120)&0xFFFFFFFF,0x0800,0,0)))]
            else:
                down,up,count=_MOUSE[action]
                events=[move]+[Input(0,Union(mouse=Mouse(0,0,0,flag,0,0))) for _ in range(count) for flag in (down,up)]
            if cancelled is not None and cancelled.is_set(): raise CoordinateNotStarted('Click cancelled before input')
            self._send(events,_release_buttons)

    def _validate(self):
        if getattr(self, 'edge_page', False):
            raise PermissionError('当前授权仅限所选 Edge 网页控件。整窗截图或输入需要单独绑定窗口。')
        self._validate_identity()

    def _validate_identity(self):
        owner = w.DWORD()
        if not self.u.IsWindow(self.window):
            raise ValueError('Selected window no longer exists')
        self.u.GetWindowThreadProcessId(self.window, c.byref(owner))
        if owner.value != self.process_id:
            raise ValueError('Selected window belongs to another process')

    def _message(self, window, message, wp=0, lp=0):
        result = c.c_size_t()
        if not self.u.SendMessageTimeoutW(window, message, wp, lp, 0x2 | 0x20, 500, c.byref(result)):
            raise TimeoutError('Window did not confirm the message within 500 ms')
        return result.value

    def _element(self, window):
        cls = c.create_unicode_buffer(128)
        self.u.GetClassNameW(window, cls, len(cls))
        rect = w.RECT()
        with dpi_context(self.u):
            if not self.u.GetWindowRect(window, c.byref(rect)):
                raise ValueError('Cannot read target geometry')
        kind = cls.value.lower()
        password = kind == 'edit' and self.u.GetWindowLongW(window, -16) & 0x20
        text = c.create_unicode_buffer(4096)
        if not password:
            if self._message(window, 0xE) >= len(text):
                raise ValueError('Control text exceeds complete observation budget')
            self._message(window, 0xD, len(text), c.addressof(text))  # WM_GETTEXT
        enabled = bool(self.u.IsWindowEnabled(window))
        style = self.u.GetWindowLongW(window, -16)
        actions = ['click'] if kind == 'button' and enabled and style & 0xF in {0,1,2,3,4,5,6,9} else ['type_text'] if kind == 'edit' and enabled and not password and not style & 0x800 else []
        return {'ref': str(int(window)), 'class': cls.value, 'text': text.value,
                'rect': [rect.left, rect.top, rect.right, rect.bottom], 'enabled': enabled,
                'actions': actions, 'checked': self._message(window, 0xF0) if kind == 'button' else None}

    def locate_control(self, frame, element):
        """Map a previously observed native control to a verified screenshot pixel."""
        self._validate()
        window = int(element['ref'])
        owner = w.DWORD()
        self.u.GetWindowThreadProcessId(window, c.byref(owner))
        if (owner.value != self.process_id or not self.u.IsChild(self.window, window)
                or self._element(window) != element):
            raise CoordinateNotStarted('控件已变化，请重新观察。')
        left, top, right, bottom = element['rect']
        cl, ct, cr, cb = frame['client_rect']
        left, top, right, bottom = max(left, cl), max(top, ct), min(right, cr), min(bottom, cb)
        if left >= right or top >= bottom:
            raise CoordinateNotStarted('控件位于截图可操作区域之外。')
        x = (left + right) // 2 - frame['rect'][0]
        y = (top + bottom) // 2 - frame['rect'][1]
        if self.prepare_coordinate(frame, x, y)['window'] != window:
            raise CoordinateNotStarted('控件中心被遮挡，请重新定位。')
        return {'found': True, 'x': x, 'y': y, 'label': element['class']}

    def observe(self):
        """Bounded and partial: over-budget, foreign-process or unreadable children are
        counted, never read or made actionable, instead of failing the whole observation."""
        self._validate()
        elements, skipped = [], {'foreign_process': 0, 'unreadable': 0}
        truncated = False
        deadline = time.monotonic() + 3
        def visit(window, _):
            nonlocal truncated
            if len(elements) >= 64 or time.monotonic() > deadline:
                truncated = True; return False
            try:
                owner = w.DWORD(); self.u.GetWindowThreadProcessId(window, c.byref(owner))
                if owner.value != self.process_id:
                    skipped['foreign_process'] += 1; return True
                elements.append(self._element(window))
            except Exception:
                skipped['unreadable'] += 1
            return True
        self.u.EnumChildWindows(self.window, self.callback_type(visit), 0)
        self._validate()
        return {'window': self._element(self.window), 'elements': elements,
                'truncated': truncated, 'skipped': skipped}

    def act(self, ref, action, text=''):
        self._validate()
        window = int(ref)
        owner = w.DWORD(); self.u.GetWindowThreadProcessId(window, c.byref(owner))
        if not self.u.IsChild(self.window, window) or owner.value != self.process_id:
            raise ValueError('Element no longer belongs to selected window')
        element = self._element(window)
        if action not in element['actions']:
            raise ValueError('Unsupported control action')
        if action == 'click':
            self._message(window, 0xF5)  # BM_CLICK; no focus-dependent global input.
        else:
            value = c.create_unicode_buffer(text)
            if not self._message(window, 0xC, 0, c.addressof(value)):  # WM_SETTEXT
                raise RuntimeError('Control rejected text input')

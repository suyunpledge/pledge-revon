"""Retained native Sagix window and a separate, turn-scoped agent connection."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from uuid import uuid4

from PySide6.QtCore import QObject, QPointF, Property, QProcess, QProcessEnvironment, QRect, QTimer, Signal, Slot
from PySide6.QtGui import QWindow
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from revon.secrets import redact

NAMES = frozenset("browser_connect browser_tabs browser_observe browser_verify browser_controls "
                  "browser_click browser_type browser_scroll browser_switch_tab browser_disconnect".split())


class SagixPanel(QObject):
    changed = Signal()
    reveal = Signal()
    pairing = Signal(str, str)
    waiting = Signal(str, str)

    def __init__(self, workbench, executable=None):
        super().__init__(workbench)
        self.host = workbench
        self.bundled = executable is None and getattr(sys, 'frozen', False)
        if self.bundled:
            self.exe = Path(sys.executable).with_name("Revon.exe")
            self.assets = self.exe.parent / "app" / "sagix"
        else:
            self.exe = Path(executable) if executable else Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Sagix/Sagix.exe"
            self.assets = self.exe.parent
        self.definitions = {}
        self.surface = self.channel = self.process = None
        self.anchor = None
        self.agent = self._code = self._owner = ""
        self._notice = ""
        self._shown = None
        self._diagnostics = b""
        self.lease = threading.Lock()
        self.blocked = threading.Event()
        self.generation = 0
        self.pending = []
        self._local_preview = None
        self.ready = threading.Event()
        self.worker = threading.local()
        self.failed = False
        self.closing = False
        if sys.platform != 'win32' or workbench.demo or not self.exe.is_absolute() or not self.exe.is_file():
            return
        try:
            manifest = json.loads((self.assets / "sagix-tools.json").read_text("utf8"))
            for item in manifest:
                name = item['name']
                if name in NAMES:
                    key = 'keystone_' + name
                    description = item['description']
                    if name == 'browser_connect':
                        description = ("Open the native Sagix panel and wait for the user to choose tabs and approve this "
                                       "turn. Call first. Use browser_tabs and browser_controls, then one action per fresh "
                                       "observation. Hand control back for credentials or sensitive actions.")
                    self.definitions[key] = (dict(type='function', function=dict(name=key,
                        description=description, parameters=item['inputSchema'])), ('sagix', name))
            if len(self.definitions) != len(NAMES):
                self.definitions.clear()
        except (OSError, KeyError, TypeError, ValueError):
            self.definitions.clear()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.newConnection.connect(self._accept)
        self.timeout = QTimer(self, interval=16000, singleShot=True)
        self.timeout.timeout.connect(self._fail)
        self.reveal.connect(self._reveal)
        self.pairing.connect(self._pair)
        self.waiting.connect(self._wait_status)
        workbench.browserChanged.connect(self.sync)
        workbench.changed.connect(self._allow_approval)
        self._allow_approval()

    enabled = Property(bool, lambda s: bool(s.definitions) and not s.failed, notify=changed)
    hasUserPanels = Property(bool, lambda s: s.bundled and bool(s.surface) and not s.failed, notify=changed)
    nativeWindow = Property(QObject, lambda s: s.surface, notify=changed)
    unavailable = Property(bool, lambda s: s.failed, notify=changed)
    pairCode = Property(str, lambda s: s._code, notify=changed)
    notice = Property(str, lambda s: s._notice, notify=changed)

    @Slot(str, str)
    def _wait_status(self, owner, notice):
        if not self.closing and (notice or owner == self._owner):
            self._owner, self._notice = owner, notice
            self.changed.emit()

    @Slot(str, str)
    def _pair(self, owner, code):
        if not self.closing and (code or owner == self._owner):
            self._owner, self._code = owner, code
            self.changed.emit()

    @Slot()
    def _allow_approval(self):
        if self.host.permission == 'sandbox' or self.closing:
            if not self.blocked.is_set():
                self.generation += 1
            self.blocked.set()
        else:
            self.blocked.clear()
        # A native child window always stacks above Qt Quick. Restore the
        # normal side width so that the Work approval card remains reachable.
        if (not self.closing and self.surface and self.host.browserVisible
                and self.host.browserExpanded and self.host.sideTool == 'browser' and self.host.approvals):
            self.host.toggleBrowserWidth()

    @Slot()
    def _reveal(self):
        if self.enabled and not self.closing:
            self.host.showSideTool('browser')

    def open(self, url):
        if self.enabled:
            if self.surface:
                self._send('open', url=url)
            else:
                self.pending = (self.pending + [url])[-16:]

    @Slot(str)
    def openUserPanel(self, panel):
        if (self.surface and self._shown and self.bundled and not self.closing
                and panel in ('downloads','extensions','sessionSettings','webPreview')):
            self._send('userPanel', panel=panel)

    def preview_saved_html(self, path):
        # Separate from open(): links in chat, tool results and the URL bar can
        # never promote themselves to a project-file preview.
        self._local_preview = (self.host.workspace, str(path))
        self.host.showSideTool('browser')
        self._flush_preview()

    def _flush_preview(self):
        if not self.surface or self._local_preview is None:
            return
        workspace, path = self._local_preview
        self._local_preview = None
        if (workspace == self.host.workspace and self.host.page == 'development'
                and self.host.browserVisible and self.host.sideTool == 'browser'):
            self._send('previewLocal', path=path)

    @Slot()
    def sync(self):
        if self.closing or not self.enabled:
            return
        visible = self.host.browserVisible and self.host.sideTool == 'browser'
        if self.surface:
            if visible:
                self.layout()
            parent = self.surface.parent()
            shown = visible and parent is not None and parent.isVisible() and parent.visibility() != QWindow.Minimized
            if self.surface.isVisible() != shown:
                self.surface.setVisible(shown)
            if shown != self._shown:
                self._shown = shown
                self._send('visible', value=shown)
        elif visible and not self.process:
            self._start()

    @Slot(QObject)
    def mount(self, anchor):
        self.anchor = anchor
        if anchor.window():
            anchor.window().afterAnimating.connect(self.layout)
            anchor.window().visibilityChanged.connect(self.sync)
        self.sync()

    @Slot()
    def layout(self):
        if (self.closing or not self.anchor or not self.surface
                or not self.host.browserVisible or self.host.sideTool != 'browser'):
            return
        window = self.anchor.window()
        if not window or self.anchor.width() < 1:
            return
        if self.surface.parent() != window:
            self.surface.setParent(window)
        point = self.anchor.mapToScene(QPointF()).toPoint()
        width, height = round(self.anchor.width()), round(self.anchor.height())
        bounds = QRect(point.x(), point.y(), width, height)
        if self.surface.geometry() != bounds:
            self.surface.setGeometry(bounds)

    def _start(self):
        if not self.server.listen("Revon-Sagix-" + uuid4().hex):
            self._fail()
            return
        env = QProcessEnvironment.systemEnvironment()
        if self.bundled:
            # Probe the same fixed runtime as the compiled tab host.
            for key in env.keys():
                if key.upper().startswith('WEBVIEW2_'):
                    env.remove(key)
            env.insert('WEBVIEW2_BROWSER_EXECUTABLE_FOLDER', str(self.assets / 'webview2'))
            # Keep the embedded Qt shell on the tested, low-motion renderer.
            # WebView2 remains independent of Qt's compositing policy.
            env.insert('SAGIX_SOFTWARE_RENDERING', '1')
            env.insert('PYINSTALLER_RESET_ENVIRONMENT', '1')
        env.insert('REVON_SAGIX_PIPE', self.server.serverName())
        home = os.path.normcase(str(self.host.home.resolve())).encode()
        env.insert('REVON_SAGIX_HOME', hashlib.sha256(home).hexdigest()[:32])
        self.process = QProcess(self)
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(str(self.exe.parent))
        self.process.setStandardOutputFile(QProcess.nullDevice())
        self.process.readyReadStandardError.connect(self._drain_errors)
        self.process.finished.connect(self._fail)
        self.process.errorOccurred.connect(self._fail)
        self.timeout.start()
        self.process.start(str(self.exe), ['--revon-sagix' if self.bundled else '--revon'])

    @Slot()
    def _drain_errors(self):
        # Keep Chromium diagnostics bounded even if a renderer repeatedly logs warnings.
        self._diagnostics = (self._diagnostics + bytes(self.process.readAllStandardError()))[-4096:]

    def _accept(self):
        self.channel = self.server.nextPendingConnection()
        self.server.close()
        self.channel.setReadBufferSize(1024)
        self.channel.readyRead.connect(self._hello)
        self.channel.disconnected.connect(self._fail)
        self._hello()

    def _hello(self):
        if not self.channel.canReadLine() or self.surface or self.closing:
            return
        import ctypes
        try:
            info = json.loads(bytes(self.channel.readLine()))
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(info['hwnd']), ctypes.byref(pid))
            if not pid.value or pid.value != self.process.processId() or not re.fullmatch('Sulan-[a-f0-9]{32}', info['agent']):
                raise ValueError
            self.surface = QWindow.fromWinId(info['hwnd'])
            if not self.surface:
                raise ValueError
            self.agent = info['agent'] + '-agent'
        except (ValueError, KeyError, TypeError, OverflowError):
            self._fail()
            return
        self.timeout.stop()
        self.changed.emit()
        self.ready.set()
        for url in self.pending:
            self._send('open', url=url)
        self.pending.clear()
        self.sync()
        self._flush_preview()

    def _send(self, op, **data):
        if self.channel and self.channel.state() == QLocalSocket.ConnectedState:
            self.channel.write(json.dumps(dict(op=op, **data)).encode() + b'\n')
            self.channel.flush()

    def _fail(self, *_):
        if self.closing or self.failed:
            return
        self.failed = True
        self.shutdown()
        self.changed.emit()

    def shutdown(self):
        self.closing = True
        self.agent = self._code = self._notice = ''
        self.blocked.set()
        self.pending.clear()
        self._local_preview = None
        self.ready.set()
        if not hasattr(self, 'server'):
            return
        self.timeout.stop()
        self.server.close()
        if not self.process:
            return
        # Unparent before waiting. Windows dispatches synchronous messages to
        # the native parent while the child tears down its WebView2 surfaces.
        if self.surface:
            self.surface.hide()
            self.surface.setParent(None)
            self.surface = None
            self.changed.emit()
        self._send("close")
        if self.process.state() != QProcess.NotRunning and not self.process.waitForFinished(3000):
            self.process.kill()
            self.process.waitForFinished(1000)

    def tools(self):
        return self.definitions.copy() if self.enabled and not self.closing and not self.blocked.is_set() else {}

    def call(self, name, arguments, cancel):
        if not hasattr(self.worker, 'turn'):
            self.worker.turn = SagixTurn(self)
        return self.worker.turn.call(name, arguments, cancel)

    def end_turn(self):
        if hasattr(self.worker, 'turn'):
            self.worker.turn.close()
            del self.worker.turn


class SagixTurn:
    """Only the turn worker touches its QLocalSocket. Do not transfer grants to another chat."""
    LOAD_TIMEOUT = 15
    PAUSE_TIMEOUT = 120

    def __init__(self, panel):
        self.panel = panel
        self.owner = uuid4().hex
        self.socket = None
        self.generation = None

    def close(self):
        if self.socket is not None:
            self.socket.abort()
            self.socket = None
        if self.generation is not None:
            self.generation = None
            self.panel.pairing.emit(self.owner, '')
            self.panel.waiting.emit(self.owner, '')
            self.panel.lease.release()

    def stopped(self, cancel):
        return cancel.is_set() or self.panel.blocked.is_set() or (
            self.generation is not None and self.generation != self.panel.generation)

    def call(self, name, arguments, cancel):
        try:
            result = self._call(name, arguments, cancel)
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, RecursionError):
            self.close()
            status = 'not_started' if name == 'browser_connect' else 'unknown'
            result = dict(ok=False, error='sagix_session_ended', meta=dict(execution_state=status))
        if name == 'browser_connect' and result.get('ok') is not True:
            self.close()
        ok = result.get('ok') is True
        meta = result.get('meta', {'execution_state': 'completed' if ok else 'not_started'})
        return dict(ok=ok, content=json.dumps(redact(result), ensure_ascii=False) if ok else '',
                    error='' if ok else result.get('error', 'sagix_error'), meta=meta)

    def _call(self, name, args, cancel):
        if name not in NAMES or not isinstance(args, dict):
            return dict(ok=False, error='invalid_arguments')
        if name == 'browser_disconnect':
            self.close()
            return dict(ok=True)
        if self.stopped(cancel):
            self.close()
            return dict(ok=False, error='sagix_cancelled' if cancel.is_set() else 'sagix_access_revoked')
        if name == 'browser_connect':
            if args:
                return dict(ok=False, error='invalid_arguments')
            if self.socket is None:
                if not self.panel.lease.acquire(blocking=False):
                    return dict(ok=False, error='sagix_busy')
                self.generation = self.panel.generation
                self.panel.reveal.emit()
                deadline = time.monotonic() + 18
                while not self.panel.ready.wait(.1):
                    if self.stopped(cancel) or time.monotonic() >= deadline:
                        return dict(ok=False, error='sagix_start_interrupted')
                if not self.panel.agent or self.stopped(cancel):
                    return dict(ok=False, error='sagix_unavailable')
                self.socket = QLocalSocket()
                self.socket.setReadBufferSize(262144)
                self.socket.connectToServer(self.panel.agent)
                if not self.socket.waitForConnected(1500):
                    raise OSError
            state = self.exchange(name, {}, cancel)
            if state.get('ok') and not state['authorized']:
                code = state['code']
                if not re.fullmatch(r'[0-9]{6}', code):
                    raise ValueError
                self.panel.pairing.emit(self.owner, code)
                deadline = time.monotonic() + 120
                try:
                    while not state.get('authorized'):
                        if cancel.wait(.3) or self.stopped(cancel):
                            return dict(ok=False, error='sagix_cancelled')
                        if time.monotonic() >= deadline:
                            return dict(ok=False, error='sagix_pairing_expired')
                        state = self.exchange(name, {}, cancel)
                        if not state.get('ok') or state.get('code') != code:
                            return dict(ok=False, error='sagix_pairing_ended')
                finally:
                    self.panel.pairing.emit(self.owner, '')
            if not state.get('ok'):
                self.close()
                return state
            return dict(ok=True, interactive=state['interactive'], paused=state['paused'])
        if not self.socket:
            return dict(ok=False, error='connect_to_sagix_first')
        deadline = time.monotonic() + self.LOAD_TIMEOUT
        pause_deadline = None
        delay = .15
        while True:
            result = self.exchange(name, args, cancel)
            if (result.get('error') not in ('user_in_control', 'page_loading')
                    or result.get('meta', {}).get('execution_state') != 'not_started'):
                return result
            if result['error'] == 'page_loading':
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return result
                if cancel.wait(min(delay, remaining)) or self.stopped(cancel):
                    self.close()
                    return dict(ok=False, error='sagix_cancelled')
                delay = min(delay * 1.6, .8)
                if time.monotonic() >= deadline:
                    return result
                continue
            self.panel.waiting.emit(self.owner, '已暂停，在 Sagix 点「交还 Agent」继续')
            if pause_deadline is None:
                pause_deadline = time.monotonic() + self.PAUSE_TIMEOUT
            try:
                while True:
                    if time.monotonic() >= pause_deadline:
                        self.close()
                        return dict(ok=False, error='sagix_paused_expired')
                    if cancel.wait(.35) or self.stopped(cancel):
                        self.close()
                        return dict(ok=False, error='sagix_cancelled')
                    state = self.exchange('browser_connect', {}, cancel)
                    if not state.get('authorized'):
                        self.close()
                        return dict(ok=False, error='sagix_access_revoked')
                    if not state.get('paused'):
                        break
            finally:
                self.panel.waiting.emit(self.owner, '')

    def exchange(self, name, args, cancel):
        packet = json.dumps(dict(name=name, arguments=args), ensure_ascii=False).encode('utf8') + b'\n'
        if len(packet) >= 16384:
            return dict(ok=False, error='arguments_too_large', meta=dict(execution_state='not_started'))
        if self.stopped(cancel) or self.socket.write(packet) != len(packet):
            raise OSError
        self.socket.flush()
        deadline = time.monotonic() + 10
        while not self.socket.canReadLine():
            if self.stopped(cancel) or time.monotonic() >= deadline or self.socket.state() != QLocalSocket.ConnectedState:
                raise OSError
            self.socket.waitForReadyRead(100)
        result = json.loads(bytes(self.socket.readLine()))
        if not isinstance(result, dict) or type(result.get('ok')) is not bool or not isinstance(result.get('meta', {}), dict):
            raise ValueError
        return result

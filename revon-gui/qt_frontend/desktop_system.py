"""Desktop integrations invoked on the Qt GUI thread. No OS state is written at startup."""
import ctypes
import os
from pathlib import Path
import sys
from ctypes import wintypes

from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QSystemTrayIcon


_RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
_APPROVED_KEY = r'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run'
_UNINSTALL_KEY = (r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
                  r'\{6F2C1B7E-4D3A-4E8B-9A51-52C3E1A0B7D4}_is1')


def _read_value(hive, key, name):
    import winreg
    try:
        with winreg.OpenKey(hive, key) as handle:
            return winreg.QueryValueEx(handle, name)[0]
    except FileNotFoundError:
        return None


def _installed_executable():
    import winreg
    executable = Path(sys.executable)
    locations = []
    if (getattr(sys, 'frozen', False) and executable.name.casefold() == 'revon.exe'
            and Path(sys.argv[0]).name.casefold() == 'revon.exe'):
        locations.append(executable.parent)
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        location = _read_value(hive, _UNINSTALL_KEY, 'InstallLocation')
        if isinstance(location, str) and location:
            locations.append(Path(location))
    if os.environ.get('LOCALAPPDATA'):
        locations.append(Path(os.environ['LOCALAPPDATA']) / 'Programs' / 'Revon')
    for root in locations:
        desktop = root / 'Revon.exe'
        if (root.is_absolute() and desktop.is_file()
                and (root / 'app' / 'revon-gui' / 'qt_frontend' / 'app.py').is_file()):
            return desktop
    return None


def _startup_command():
    desktop = _installed_executable()
    return f'"{desktop}" --minimized' if desktop else ''


def _startup_blocked():
    import winreg
    state = _read_value(winreg.HKEY_CURRENT_USER, _APPROVED_KEY, 'Revon')
    # Explorer writes these disabled states when the user turns an entry off in Startup Apps.
    return isinstance(state, bytes) and len(state) >= 4 and int.from_bytes(state[:4], 'little') in (3, 7)


class _ReasonDetails(ctypes.Structure):
    _fields_ = [('module', wintypes.HMODULE), ('reason_id', wintypes.ULONG),
                ('count', wintypes.ULONG), ('strings', ctypes.POINTER(wintypes.LPWSTR))]


class _Reason(ctypes.Union):
    _fields_ = [('simple', wintypes.LPWSTR), ('detailed', _ReasonDetails)]


class _ReasonContext(ctypes.Structure):
    _fields_ = [('version', wintypes.ULONG), ('flags', wintypes.ULONG), ('reason', _Reason)]


class _WakeRequest:
    """An independent, process-owned power request, safe across concurrent Revon windows."""
    DISPLAY, SYSTEM = 0, 1

    def __init__(self):
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        self._create = kernel.PowerCreateRequest
        self._create.argtypes = (ctypes.POINTER(_ReasonContext),)
        self._create.restype = wintypes.HANDLE
        self._set = kernel.PowerSetRequest
        self._clear = kernel.PowerClearRequest
        for function in (self._set, self._clear):
            function.argtypes = (wintypes.HANDLE, ctypes.c_int)
            function.restype = wintypes.BOOL
        self._close = kernel.CloseHandle
        self._close.argtypes = (wintypes.HANDLE,)
        self._close.restype = wintypes.BOOL
        self.handle = None

    def acquire(self):
        if self.handle is not None:
            return True
        reason = _ReasonContext(0, 1, _Reason(simple='Revon desktop activity'))
        handle = self._create(ctypes.byref(reason))
        if not handle or handle == ctypes.c_void_p(-1).value:
            return False
        if not self._set(handle, self.SYSTEM):
            self._close(handle)
            return False
        if not self._set(handle, self.DISPLAY):
            self._clear(handle, self.SYSTEM)
            self._close(handle)
            return False
        self.handle = handle
        return True

    def release(self):
        if self.handle is not None:
            self._clear(self.handle, self.DISPLAY)
            self._clear(self.handle, self.SYSTEM)
            self._close(self.handle)
            self.handle = None


class DesktopSystem(QObject):
    def __init__(self, parent=None, *, enabled=True):
        super().__init__(parent)
        self._enabled = enabled
        self._wake = None
        self._tray = None

    def startup_available(self):
        try:
            return self._enabled and sys.platform == 'win32' and bool(_startup_command())
        except OSError:
            return False

    def startup_enabled(self):
        if not self._enabled or sys.platform != 'win32':
            return False
        import winreg
        try:
            cmd = _startup_command()
            current = _read_value(winreg.HKEY_CURRENT_USER, _RUN_KEY, 'Revon')
            return bool(cmd and isinstance(current, str) and current.casefold() == cmd.casefold()
                        and not _startup_blocked())
        except OSError:
            return False

    def set_startup(self, enabled):
        if not self._enabled or sys.platform != 'win32':
            raise OSError('当前运行环境不支持登录自启。')
        import winreg
        if enabled:
            cmd = _startup_command()
            if not cmd:
                raise OSError('请先安装 Revon 桌面版，再启用登录自启。')
            if len(cmd.encode('utf-16-le')) // 2 > 260:
                raise OSError('安装路径超过 Windows 登录启动命令的长度上限。')
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as handle:
                winreg.SetValueEx(handle, 'Revon', 0, winreg.REG_SZ, cmd)
            # Keep the entry visible in Windows Startup Apps if the OS is blocking it.
            # Only the user can reverse that decision there.
            if _startup_blocked():
                raise OSError('请在 Windows 设置的「应用 → 启动」中允许 Revon。')
            if _read_value(winreg.HKEY_CURRENT_USER, _RUN_KEY, 'Revon') != cmd:
                raise OSError('Windows 未保留 Revon 的登录启动设置。')
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as handle:
                    winreg.DeleteValue(handle, 'Revon')
            except FileNotFoundError:
                pass

    def wake_available(self):
        return self._enabled and sys.platform == 'win32'

    def set_awake(self, enabled):
        if not enabled:
            if self._wake is not None:
                self._wake.release()
            return True
        if not self.wake_available():
            return False
        if self._wake is None:
            self._wake = _WakeRequest()
        return self._wake.acquire()

    def notifications_available(self):
        return (self._enabled and isinstance(QGuiApplication.instance(), QApplication)
                and QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages())

    def notify(self, title, message, *, failed=False):
        if not self.notifications_available():
            return False
        if self._tray is None:
            icon = QGuiApplication.windowIcon()
            if icon.isNull():
                from PySide6.QtGui import QIcon
                icon = QIcon(str(Path(__file__).resolve().parents[1] / 'assets' / 'revon-logo-104.png'))
            self._tray = QSystemTrayIcon(icon, self)
            self._tray.setToolTip('Revon')
        self._tray.show()
        kind = QSystemTrayIcon.MessageIcon.Warning if failed else QSystemTrayIcon.MessageIcon.Information
        self._tray.showMessage(title, message, kind)
        return True

    def clear_notifications(self):
        if self._tray is not None:
            self._tray.hide()

    def shutdown(self):
        self._enabled = False
        self.set_awake(False)
        self.clear_notifications()

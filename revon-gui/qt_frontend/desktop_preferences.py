"""Desktop-only user preferences shared by windows using the same Revon home."""
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, Property, QSettings, Signal, Slot


_DEFAULTS = {"showToolCalls": True, "attachPastedPaths": True, "notifications": False,
             "continueUnanswered": False, "keepAwake": False}


class DesktopPreferences(QObject):
    changed = Signal()

    def __init__(self, home, parent=None, *, system=None):
        super().__init__(parent)
        directory = Path(home) / "gui" / "qt" / "preferences"
        directory.mkdir(parents=True, exist_ok=True)
        self._store = QSettings(str(directory / "desktop.ini"), QSettings.Format.IniFormat)
        self._system = system
        self._values = {}
        self._startup = False
        self._error = ""
        self._wake_requested = False
        self._watch = QFileSystemWatcher([str(directory)], self)
        self._watch.directoryChanged.connect(self.reload)
        self.reload()

    @Slot()
    def reload(self):
        self._store.sync()
        values = {key: self._store.value(key, default, type=bool) for key, default in _DEFAULTS.items()}
        startup = bool(self._system and self._system.startup_enabled())
        if self._values != values or self._startup != startup:
            if self._values.get("notifications") and not values["notifications"] and self._system:
                self._system.clear_notifications()
            self._values, self._startup = values, startup
            self.changed.emit()

    showToolCalls = Property(bool, lambda s: s._values["showToolCalls"], notify=changed)
    attachPastedPaths = Property(bool, lambda s: s._values["attachPastedPaths"], notify=changed)
    continueUnanswered = Property(bool, lambda s: s._values["continueUnanswered"], notify=changed)
    notifications = Property(bool, lambda s: s._values["notifications"], notify=changed)
    keepAwake = Property(bool, lambda s: s._values["keepAwake"], notify=changed)
    startAtLogin = Property(bool, lambda s: s._startup, notify=changed)
    error = Property(str, lambda s: s._error, notify=changed)

    @Slot(str, result=bool)
    def available(self, key):
        if key == "startAtLogin":
            return bool(self._system and self._system.startup_available())
        if key == "notifications":
            return bool(self._system and self._system.notifications_available())
        if key == "keepAwake":
            return bool(self._system and self._system.wake_available())
        return key in _DEFAULTS

    @Slot(str, bool)
    def setOption(self, key, enabled):
        self._error = ""
        try:
            if key not in (*_DEFAULTS, "startAtLogin") or (enabled and not self.available(key)):
                raise OSError("当前环境不支持此设置。")
            if key == "startAtLogin":
                if self._system is None:
                    raise OSError("请使用已安装的 Revon 设置登录启动。")
                self._system.set_startup(enabled)
            else:
                self._store.setValue(key, enabled)
                self._store.sync()
                if self._store.status() != QSettings.Status.NoError:
                    raise OSError("无法保存桌面偏好。")
        except OSError as exc:
            self._error = str(exc)
        self.reload()
        self.changed.emit()

    def update_wake(self, active):
        requested = bool(self.keepAwake and active and self.available("keepAwake"))
        if requested != self._wake_requested:
            self._wake_requested = requested
            if not self._system.set_awake(requested) and requested:
                self._error = "系统未接受保持唤醒请求。"
                self.changed.emit()

    def notify_result(self, mode, failed):
        if self.notifications and self.available("notifications"):
            # Keep prompts, filenames and model output off the lock screen.
            self._system.notify("Revon", f"{mode} 任务{'失败' if failed else '已结束'}，可在 Revon 查看结果。", failed=failed)

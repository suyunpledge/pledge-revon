"""Role-scoped directory browser. Browsing never downloads or executes code."""
import threading
from PySide6.QtCore import QObject, Property, Signal, Slot

from revon.agent_templates import science_role
from revon.scienceclaw.universe import registry, runtime
from revon.scienceclaw.universe.release import VERSION, COUNT, ENABLED
from revon.http_transport import RequestCancelled


class UniverseSettings(QObject):
    changed = Signal()
    _finished = Signal(str)

    def __init__(self, settings):
        super().__init__(settings)
        self.settings = settings
        self._busy, self._note, self._cancel = False, '', None
        self._finished.connect(self._complete)
        settings.destroyed.connect(self.cancel)

    def _visible(self):
        owner = self.settings.owner
        return (not self.settings._project_view and owner.conversationMode == 'work'
                and science_role(owner.templates.active()))

    def _allowed(self, action):
        if not self._visible() or registry.LIBRARY not in self.settings.scienceSources:
            return False
        enabled, allowed = self.settings.snapshot()
        return enabled and allowed('keystone_science_' + action)

    busy = Property(bool, lambda self:self._busy, notify=changed)
    note = Property(str, lambda self:self._note, notify=changed)
    installed = Property(bool, lambda self:runtime.ready(), notify=changed)
    version = Property(str, lambda self:VERSION, constant=True)
    total = Property(int, lambda self:COUNT, constant=True)
    capacity = Property(int, lambda self:ENABLED, constant=True)

    @Slot(str, int, result='QVariantMap')
    def search(self, query, offset):
        if not self._allowed('search'):
            return {'tools': [], 'notice': '请启用 ToolUniverse 和「查找科研工具」。'}
        try:
            return registry.search(query[:100], self.settings.scienceSources, 6, max(0,offset))
        except (OSError, ValueError):
            return {'tools': [], 'notice': '本机目录读取失败，请检查安装文件。'}

    @Slot(str, result='QVariantMap')
    def inspectTool(self, tool):
        if not self._allowed('info'):
            return {'error': '请先启用「查看科研参数」。'}
        try:
            spec = registry.info(tool, self.settings.scienceSources)
            schema = spec['arguments']
            required = schema.get('required',[])
            items = []
            for key, rule in schema['properties'].items():
                kind = rule.get('type', 'value')
                if isinstance(kind, list):
                    kind = ' / '.join(str(t) for t in kind if t != 'null')
                items.append({'key':key,'kind':str(kind),'description':str(rule.get('description',''))[:280],
                              'required':key in required})
            return {'title':tool[3:], 'mode':spec['mode'], 'description':spec['description'],
                    'fields':sorted(items,key=lambda item:not item['required'])}
        except (OSError, ValueError, KeyError):
            return {'error':'此工具当前不可用，请检查来源配置。'}

    @Slot(str, result=bool)
    def useTool(self, tool):
        if not self._allowed('run') or self.settings.owner.busy:
            return False
        try:
            registry.config_for(tool, self.settings.scienceSources)
        except (OSError, ValueError):
            return False
        owner = self.settings.owner
        hint = '使用 ToolUniverse 的 ' + tool + '，先核对参数。'
        owner.draft = owner.draft.rstrip() + ('\n' if owner.draft.strip() else '') + hint
        owner.focusComposer.emit()
        return True

    @Slot(str)
    def progress(self, message):
        self._note = message if self._busy else ''
        self.changed.emit()

    @Slot()
    def prepare(self):
        if self._busy or not self._allowed('run') or self.settings.owner.busy:
            return
        if self.settings.owner.demo:
            self.progress('')
            self._complete('预览模式不安装运行库。')
            return
        self._cancel = cancel = threading.Event()
        self._busy, self._note = True, '正在准备…'
        self.changed.emit()
        def run():
            try:
                runtime.prepare(cancel, status=self.settings.universeProgress.emit)
                message = '运行库已就绪'
            except RequestCancelled:
                message = '已取消'
            except (ValueError, OSError) as exc:
                message = str(exc)[:80] if isinstance(exc, ValueError) else '安装失败，请检查网络和磁盘空间。'
            except Exception:
                message = '下载中断，请重试。'
            try:
                self._finished.emit(message)
            except RuntimeError:
                pass
        threading.Thread(target=run, daemon=True, name='Revon-TU-prepare').start()

    @Slot()
    def cancel(self):
        # QObject destruction can be delivered after Python cleared the
        # attributes of a cycle. Keep a single reference across cancellation.
        pending = getattr(self, '_cancel', None)
        if pending is not None:
            pending.set()

    @Slot(str)
    def _complete(self, message):
        self._busy, self._note, self._cancel = False, message, None
        self.changed.emit()

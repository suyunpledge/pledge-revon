"""Role templates (角色模板) for the Qt app: pick, switch, duplicate and customise.

The data and the safety rules live in ``revon.agent_templates``; this is only
the QObject the QML binds to. The active choice is a desktop preference
(``gui/qt/role-template.json``); user copies are written to ``<home>/agents``
exactly as the CLI's ``revon templates duplicate`` does, so both front ends
see the same library.
"""
import tempfile
from pathlib import Path

from PySide6.QtCore import QObject, Property, Signal, Slot
from . import role_router

from revon.agent_templates import (TemplateError, delete_template, duplicate_template, load_templates,
                                      save_template)


class RoleTemplates(QObject):
    changed = Signal()

    def __init__(self, owner, home):
        super().__init__(owner)
        self.owner = owner
        # The preview never writes into the real home.
        self._scratch = tempfile.TemporaryDirectory(prefix='revon-roles-preview-',
                                                    ignore_cleanup_errors=True) if owner.demo else None
        self.home = Path(self._scratch.name) if self._scratch else Path(home)
        self.path = owner.store.folder / 'role-template.json'
        stored = {} if owner.demo else owner.store.read(self.path, {})
        self._active_id = stored.get('active', '') if isinstance(stored, dict) else ''
        self._error = ''
        self._templates, self._problems = [], []
        self._reload()
        if owner.demo and not self._active_id:
            self._active_id = 'fullstack'
        self._mode = owner.conversationMode
        self.routing_enabled = False
        self._session_role = None
        owner.changed.connect(self._mode_changed)

    def _mode_changed(self):
        selected = self.owner._session_role
        if self._mode != self.owner.conversationMode or selected!=self._session_role:
            self._mode = self.owner.conversationMode
            self._session_role = selected
            self.changed.emit()
            self.owner._tool_settings._publish()

    def visible_templates(self):
        if self.owner.conversationMode == 'work':
            return self._templates
        builtins = {t.id:t for t in self._templates if t.builtin}
        return [builtins[key] for key in role_router.CHAT_ROLES if key in builtins]

    # -- data -------------------------------------------------------------
    def _reload(self):
        try:
            self._templates, self._problems = load_templates(self.home)
        except TemplateError as exc:  # a broken built-in is a packaging bug; keep the app usable
            self._templates, self._problems = [], [str(exc)]
        if self._active_id and not any(t.id == self._active_id for t in self._templates):
            self._active_id = ''

    def active(self):
        """The active ``AgentTemplate`` or None (general assistant)."""
        chosen=self.owner._session_role
        if chosen is None:chosen=self._active_id
        return next((t for t in self.visible_templates() if t.id == chosen), None)

    def choices(self):
        if not self.routing_enabled or self.active() is not None:return []
        return role_router.catalog(self._templates,self.owner.conversationMode)

    def routing_targets(self):
        if not self.routing_enabled:return ()
        return role_router.options(self._templates,self.owner.conversationMode,self.activeId)

    specialties=Property('QVariantList',lambda self:self.choices(),notify=changed)

    def _description(self, template):
        if self.owner.conversationMode == 'chat':
            if not template:
                return '可以直接提问、比较方案，或让我把数据做成可交互的图表。'
            if template.id == 'office':
                return '根据对话生成 Word、Excel、PPT 新附件。编辑工作区已有文件前会先申请进入 Work。'
        return template.description if template else '日常任务直接处理。需要专业工具时，模型会推荐助手，等你同意后再转入。'

    def _starters(self, template):
        if not template:return []
        if self.owner.conversationMode == 'chat' and template.id == 'office':
            return ['根据以下数据制作一份 Excel 附件', '把这份会议纪要整理为 Word 文档',
                    '根据这份大纲制作六页 PPT', '核算这组预算，列出超支项目']
        return list(template.starters)

    def _row(self, template):
        row = template.summary()
        row['description'] = self._description(template)
        row['starters'] = self._starters(template)
        if self.owner.conversationMode=='chat' and template.id=='office':
            row['guidance']=role_router.CHAT_OFFICE
        row['active'] = template.id == self.activeId
        row['permission'] = {'read-only': '只读', 'plan': '只规划', 'default': '写入前询问',
                             'acceptEdits': '工作区内直写', 'auto': '自动'}.get(row['mode'], row['mode'])
        return row

    rows = Property('QVariantList', lambda self: [self._row(t) for t in self.visible_templates()], notify=changed)
    activeId = Property(str, lambda self: self.active().id if self.active() else '', notify=changed)
    activeName = Property(str, lambda self: self.active().name if self.active() else '通用助手', notify=changed)
    activeIcon = Property(str, lambda self: self.active().icon if self.active() else 'bot', notify=changed)
    activeDescription = Property(str, lambda self: self._description(self.active()), notify=changed)
    activeStarters = Property('QStringList', lambda self:self._starters(self.active()), notify=changed)
    error = Property(str, lambda self: self._error or ('；'.join(self._problems[:2])), notify=changed)

    # -- actions ----------------------------------------------------------
    def _persist(self):
        if self.owner.demo:
            return
        try:
            self.owner.store.atomic(self.path, {'active': self._active_id})
        except OSError:
            self._error = '无法保存角色选择。'

    def _blocked(self):
        if self.owner.busy:
            self._error = '正在生成，完成后再切换角色。'
            self.changed.emit()
            return True
        return False

    @Slot(str)
    def select(self, template_id):
        if self._blocked() or (template_id == self._active_id and self.owner._session_role is None):
            return
        if template_id and not any(t.id == template_id for t in self.visible_templates()):
            return
        routed=self.owner._session_role is not None
        self.owner._session_role=None
        self._session_role=None
        self._active_id, self._error = template_id, ''
        self._persist()
        if routed:self.owner._persist()
        self.changed.emit()
        self.owner._tool_settings._publish()  # the catalog shows which tools this role exposes
        self.owner.changed.emit()

    @Slot(str, result=str)
    def duplicate(self, template_id):
        if self.owner.conversationMode == 'chat':return ''
        try:
            copy = duplicate_template(self.home, template_id)
        except (TemplateError, OSError) as exc:
            self._error = str(exc)
            self.changed.emit()
            return ''
        self._error = ''
        self._reload()
        self.changed.emit()
        return copy.id

    @Slot(str, str, str, str, str, result=bool)
    def save(self, template_id, name, description, guidance, starters):
        current = next((t for t in self._templates if t.id == template_id), None)
        if current is None or current.builtin:
            self._error = '内置模板不能直接修改，请先复制。'
            self.changed.emit()
            return False
        raw = current.to_raw()
        raw.update(name=name.strip(), description=description.strip(), guidance=guidance.strip(),
                   starters=[line.strip() for line in starters.splitlines() if line.strip()][:8])
        try:
            save_template(self.home, raw)
        except (TemplateError, OSError) as exc:
            self._error = str(exc)
            self.changed.emit()
            return False
        self._error = ''
        self._reload()
        self.changed.emit()
        self.owner.changed.emit()
        return True

    @Slot(str)
    def remove(self, template_id):
        if self._blocked():
            return
        try:
            delete_template(self.home, template_id)
        except (TemplateError, OSError) as exc:
            self._error = str(exc)
        else:
            self._error = ''
            if template_id == self._active_id:
                self._active_id = ''
                self._persist()
        self._reload()
        self.changed.emit()
        self.owner.changed.emit()

    @Slot()
    def refresh(self):
        self._error = ''
        self._reload()
        self.changed.emit()

    @Slot(str)
    def useStarter(self, text):
        """Put a starter prompt in the composer (the user still presses send)."""
        self.owner.draft = text
        self.owner.focusComposer.emit()

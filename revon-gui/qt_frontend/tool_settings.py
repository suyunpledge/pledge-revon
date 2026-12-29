"""Work tool catalog and persistent per-tool choices."""
import threading

from PySide6.QtCore import QObject, Property, Signal, Slot

from revon.agent_templates import SCIENCE_TOOLS, science_role, TUTOR_TOOLS, tutor_role
from revon.agent_templates import WRITER_TOOLS, writer_role, role_owns
from . import role_router
from revon.policy import Policy
from . import science_tools, tutor_lessons
from .universe_settings import UniverseSettings
from .conversation import tool_label, tool_schemas
from . import card_protocol, writer_tools


_GROUPS = {
    '专业助手': ('request_role',),
    '对话卡片': ('show_card',),
    '写作助手': WRITER_TOOLS,
    'AI 课堂': TUTOR_TOOLS,
    '科研助手': SCIENCE_TOOLS,
    '后台 Code': ('code_task','review_to_code','project_skills'),
    '3D 建模': ('model3d_blender', 'model3d_visfunc', 'model3d_trace_layers', 'model3d_build', 'model3d_inspect'),
    'Sagix 浏览器': ('browser_connect', 'browser_tabs', 'browser_observe', 'browser_verify', 'browser_controls', 'browser_click', 'browser_type', 'browser_scroll', 'browser_switch_tab', 'browser_disconnect'),
    '计算': ('calculator', 'unit_convert', 'datetime', 'evaluate_math', 'summarize_numbers'),
    '办公助手': ('plot_chart', 'create_document', 'create_spreadsheet', 'create_slides',
                 'office_list', 'office_read', 'office_create', 'office_apply', 'office_export', 'office_render'),
    '附件阅读': ('read_pdf', 'read_attachment'),
    '文本': ('text_transform',),
    '搜索': ('public_search', 'web_search', 'fetch_url'),
    '媒体': ('generate_image', 'generate_video', 'comfyui_run', 'view_image', 'inspect_image_layout', 'inspect_image_space', 'verify_selection_pixels', 'remove_extra_image_object', 'restore_selection_pixel'),
    '文件与代码': ('read_file', 'read_range', 'file_outline', 'file_fingerprint', 'list_dir', 'grep', 'find_files', 'write_file',
                  'edit_file', 'edit_config', 'apply_patch', 'delete_file', 'file_stats', 'file_export',
                  'run_check', '7zip_extract', 'review_changes', 'git_status', 'git_log', 'git_add', 'git_commit'),
}
_CATEGORIES = {name: group for group, names in _GROUPS.items() for name in names}


class WorkToolSettings(QObject):
    changed = Signal()
    _loaded = Signal(str, object, str)
    universeProgress = Signal(str)

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.path = owner.store.folder / 'work-tools.json'
        stored = owner.store.read(self.path, {}) if not owner.demo else {}
        if not isinstance(stored, dict):
            stored = {}
        self._enabled = stored.get('enabled') is not False
        self._default = stored.get('default_enabled') is not False
        raw = stored.get('exceptions')
        self._exceptions = {name for name in raw if isinstance(name, str)} if isinstance(raw, list) else set()
        self._science_path = owner.store.folder / 'science-sources.json'
        sources = owner.store.read(self._science_path, None) if not owner.demo else None
        self._sources = [s for s in science_tools.SOURCES if not isinstance(sources, list) or s in sources]
        self._loading, self._error, self._save_error = False, '', ''
        self._gateway, self._local, self._rows = [], {}, []
        self._catalog_mode = owner.conversationMode
        self.project_catalog, self._project_view = None, False
        self._loaded.connect(self._receive)
        self._universe = UniverseSettings(self)
        self.universeProgress.connect(self._universe.progress)

    universe = Property(QObject, lambda self: self._universe, constant=True)

    enabled = Property(bool, lambda self: self._enabled, notify=changed)
    loading = Property(bool, lambda self: self._loading, notify=changed)
    error = Property(str, lambda self: self._save_error or self._error, notify=changed)
    rows = Property('QVariantList', lambda self: self._rows, notify=changed)

    scienceSources = Property('QStringList', lambda self: list(self._sources), notify=changed)
    scienceOptions = Property('QStringList', lambda self: list(science_tools.SOURCES), constant=True)

    @Slot(str, bool)
    def setScienceSource(self, name, enabled):
        if (self.owner.busy or self._project_view or not science_role(self.owner.templates.active())
                or name not in science_tools.SOURCES):
            return
        sources = [s for s in science_tools.SOURCES if (enabled if s == name else s in self._sources)]
        try:
            if not self.owner.demo:
                self.owner.store.atomic(self._science_path, sources)
        except OSError:
            self._save_error = '无法保存学术来源。'
            self.changed.emit()
            return
        self._sources, self._save_error = sources, ''
        self._publish()

    def _role(self):
        """Tools the active role template exposes (always narrows, never widens)."""
        templates = getattr(self.owner, '_templates', None)
        role = templates.active() if templates is not None else None
        if role is None:
            return lambda name: role_owns(None,name)
        if (templates.routing_enabled and self.owner.conversationMode=='chat'
                and role.builtin and role.id in role_router.CHAT_ROLES):
            # The host can ask to leave Chat. This confers no tool or workspace access.
            def allowed(name):
                if name==role_router.NAME:return not Policy._matches(role.deny,'request_role')
                if name.removeprefix('keystone_').startswith('office_'):return False
                return role.tool_allowed(name)
            return allowed
        if science_role(role) and not self._sources:
            return lambda name: (name.removeprefix('keystone_') not in ('science_run', 'science_info')
                                 and role.tool_allowed(name))
        return role.tool_allowed

    def snapshot(self):
        default, exceptions = self._default, frozenset(self._exceptions)
        profile = self.owner.tool_filter() if self.owner.tool_filter else lambda _: True
        role = self._role()

        def allowed(name):
            return profile(name) and role(name) and (default != (name.removeprefix('keystone_') in exceptions))

        return self._enabled and (default or bool(exceptions)), allowed

    def _save(self, enabled, default, exceptions):
        if self.owner.busy:
            return
        try:
            if not self.owner.demo:
                self.owner.store.atomic(self.path, {'enabled': enabled, 'default_enabled': default,
                                                     'exceptions': sorted(exceptions)})
        except OSError:
            self._save_error = '无法保存工具设置。'
            self.changed.emit()
            return
        self._save_error = ''
        self._enabled, self._default, self._exceptions = enabled, default, exceptions
        self._publish()

    @Slot(bool)
    def setEnabled(self, enabled):
        self._save(enabled, self._default, self._exceptions)

    @Slot(bool)
    def setAll(self, enabled):
        self._save(self._enabled, enabled, set())

    @Slot(str, bool)
    def setTool(self, name, enabled):
        if not any(row['id'] == name and row['available'] for row in self._rows):
            return
        key = name.removeprefix('keystone_')
        exceptions = self._exceptions.copy()
        if enabled == self._default:
            exceptions.discard(key)
        else:
            exceptions.add(key)
        self._save(self._enabled, self._default, exceptions)

    @Slot()
    def refreshProject(self):
        self._project_view = True
        self._loading = False
        self._gateway, self._error = [], ''
        try:
            self._local = self.project_catalog() if self.project_catalog else {}
        except (OSError,ValueError,RuntimeError) as exc:
            self._local, self._error = {}, str(exc)[:180]
        self._publish()

    @Slot()
    def refresh(self):
        self._project_view = False
        self._catalog_mode = self.owner.conversationMode
        if self.owner.conversationMode == 'chat':
            self._local = self.owner.chat_mcp_tools()[0] if self.owner.chat_mcp_tools else {}
            self._receive('', [], '')
            return
        if self._loading:
            return
        self._local = self.owner.mcp_tools()[0] if self.owner.mcp_tools else {}
        if not self.owner.connected or self.owner.demo:
            self._receive('', [], '网关未连接，仅显示本机工具。')
            return
        endpoint, factory = self.owner.gateway, self.owner.factory
        self._loading, self._error = True, ''
        self.changed.emit()

        def worker():
            try:
                rows = factory(endpoint).list_tools(timeout=5)
            except (RuntimeError, ValueError):
                self._loaded.emit(endpoint, [], '暂时无法读取网关工具。')
            else:
                self._loaded.emit(endpoint, rows, '')

        threading.Thread(target=worker, daemon=True, name='revon-tool-catalog').start()

    @Slot(str, object, str)
    def _receive(self, endpoint, rows, error):
        if self.owner._closed or self._project_view:
            return
        self._loading = False
        if endpoint and self.owner.conversationMode == 'chat':
            return
        if endpoint and endpoint != self.owner.gateway:
            self.refresh()
            return
        self._gateway, self._error = rows, error
        self._publish()

    def _publish(self):
        # Never project a cached Work catalog into Chat when the mode changes.
        if not self._project_view and self._catalog_mode!=self.owner.conversationMode:
            self._catalog_mode=self.owner.conversationMode
            self._gateway,self._local,self._error=[],{},''
        base, role = (self.owner.tool_filter() if self.owner.tool_filter else lambda _: True), self._role()

        def profile(name):
            return base(name) and (self._project_view or role(name))
        rows = []
        from . import attachment_text
        from . import work_code
        # A role may change while the asynchronous gateway list is loading.
        local = {name: item for name, item in self._local.items()
                 if name.removeprefix('keystone_') not in SCIENCE_TOOLS | TUTOR_TOOLS | WRITER_TOOLS}
        template = self.owner.templates.active()
        if not self._project_view and getattr(getattr(self.owner,'cards',None),'registered',False):
            local[card_protocol.NAME]=(card_protocol.SCHEMA,('card_host',))
        if not self._project_view and tutor_role(template):
            local.update(tutor_lessons.catalog())
        if not self._project_view and writer_role(template):
            local.update(writer_tools.catalog())
        if not self._project_view and self.owner.conversationMode == 'work' and science_role(template):
            local.update(science_tools.catalog(self._sources))
        if not self._project_view and template and template.builtin and self.owner.conversationMode=='work' and self.owner.background_code:
            for tool_name, owner_id in work_code.NAMES.items():
                if template.id==owner_id:
                    local[tool_name] = (work_code.schema(tool_name),('work_code',tool_name))
        if not self._project_view and (any(a.get('document_ref') for a in getattr(self.owner, '_attachments', ())) or
                attachment_text.allowed_refs(getattr(self.owner, '_history', ()))):
            local = {**local, attachment_text.NAME: (attachment_text.TOOL, attachment_text.TARGET)}
        for schema in tool_schemas(self._gateway, local):
            function = schema['function']
            name = function['name']
            if not self._project_view and self.owner.conversationMode=='chat' and name.removeprefix('keystone_').startswith('office_'):
                continue
            if not self._project_view and not role_owns(template,name):
                continue
            key = name.removeprefix('keystone_')
            category = _CATEGORIES.get(key, '连接器' if name.startswith(('mcp_', 'connector_')) else '项目插件' if name.startswith('project_plugin_') else '其他')
            hint = science_tools.TOOL_HINTS.get(key) or str(function.get('description') or '')[:500]
            if name == card_protocol.NAME:
                hint = '由模型自动选择表单、清单、图表或小应用，直接显示在对话里。'
            rows.append({'id': name, 'label': tool_label(name), 'category': category,
                         'description': hint,
                         'available': profile(name), 'enabled': self._default != (key in self._exceptions)})
        if not self._project_view and getattr(self.owner.templates,'routing_enabled',False) and self.owner.templates.routing_targets():
            chat = self.owner.conversationMode=='chat'
            rows.append({'id':role_router.NAME,'label':'建议转到 Work' if template else '专业助手推荐',
                         'category':'转到 Work' if template else '专业助手',
                         'description':('超出 Chat 范围时，模型会申请转到 Work。仅在你确认后切换，关闭后留在 Chat。'
                                        if chat else '模型按任务推荐人设，由你决定是否转入。只影响当前会话。'),
                         'available':profile(role_router.NAME),'enabled':self._default!=('request_role' in self._exceptions)})
        order = {'keystone_' + name: i for i, name in enumerate(science_tools.CATALOG)}
        self._rows = sorted(rows, key=lambda row: (not row['available'], row['id'] != card_protocol.NAME, row['category'],
                                                  order.get(row['id'], 0), row['label']))
        self.changed.emit()

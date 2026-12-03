"""Desktop skill selection, sharing the core capability library and marketplace grants."""
import hashlib
import json
from pathlib import Path
import tempfile

from PySide6.QtCore import QObject, Property, QUrl, Signal, Slot

from plugin_capabilities import CapabilityRuntime, MAX_SKILL_BODY_BYTES, SKILL_TARGET
from plugin_market import MANIFEST_NAME, Marketplace, workspace_key
from revon.capability import BUNDLED_ROOT, CapabilityLibrary, FRONTMATTER, _parse_frontmatter, default_roots
from revon.secrets import redact
from .store import SessionStore


def _selection_file(home, workspace):
    key = hashlib.sha256(workspace_key(workspace).encode()).hexdigest()
    return Path(home) / 'gui' / 'qt' / 'skill-selection' / (key + '.json')


def selected_skill(home, workspace):
    selected = SessionStore.read(_selection_file(home, workspace), '')
    return selected if isinstance(selected, str) else ''


def _library(home):
    # Use trusted product and profile roots. A project cannot install instructions by opening a folder.
    if home is None:
        library = CapabilityLibrary([BUNDLED_ROOT])
    else:
        library = CapabilityLibrary(default_roots(home), state_path=Path(home) / 'capabilities.state.json')
    for cap in library.scan():
        # The core also supports legacy product roots. Here only the actual product root is implicit.
        if not cap.path.resolve().is_relative_to(BUNDLED_ROOT.resolve()):
            cap.trusted = library.state.get('trusted', {}).get(cap.name) is True
            cap.provenance = 'profile'
    return library


def _plugins(home, workspace):
    market = Marketplace(home)
    runtime = CapabilityRuntime(market, workspace, '', dispatch=None)
    catalog = market.catalog()
    runtime.reload(plugins=catalog)
    return runtime, catalog


def skill_text(home, workspace, key):
    if not key:
        return ''
    source, _, name = key.partition(':')
    if source == 'cap':
        cap = _library(home).get(name)
        if not cap or cap.kind != 'skill' or not cap.executable:
            raise ValueError('所选技能已停用或尚未获得信任。请重新选择。')
        file = cap.path / 'SKILL.md'
        if file.is_file() and (not file.resolve().is_relative_to(cap.path.resolve()) or
                               file.stat().st_size > MAX_SKILL_BODY_BYTES):
            raise ValueError('技能正文超出目录或大小限制。')
        body = cap.instructions()
    elif source == 'plugin' and home is not None:
        plugin_id, _, name = name.partition('/')
        runtime, _ = _plugins(home, workspace)
        meta = runtime.tools.get(name, {})
        if meta.get('plugin_id') != plugin_id or meta.get('target') != SKILL_TARGET:
            raise ValueError('插件技能已更改。请检查插件状态后重新选择。')
        result = runtime.call(name, {})
        if not result.get('ok'):
            raise ValueError(result.get('error') or '插件技能尚未获得当前工作区授权。')
        body = FRONTMATTER.sub('', result['content'], count=1).strip()
    else:
        raise ValueError('未知技能。请重新选择。')
    if not body.strip():
        raise ValueError('技能正文为空。')
    return str(redact(body))


def task_skill(home, workspace, key):
    if not key:
        return ''
    body = skill_text(home, workspace, key)
    return ('用户为本任务选择的技能说明。请结合具体任务使用，所有操作遵循当前工具权限与审批。\n'
            + json.dumps({'skill': key, 'instructions': body}, ensure_ascii=False))


def skill_rows(home, workspace):
    rows = [dict(id='cap:' + c.name, name=c.name, summary=c.description,
                 source='内置' if c.provenance == 'bundled' else '个人能力库', available=c.executable)
            for c in _library(home).list() if c.kind == 'skill']
    if home is None or not Marketplace(home).plugins_dir.is_dir():
        return rows
    runtime, catalog = _plugins(home, workspace)
    available = set(runtime.names(catalog=catalog))
    for plugin in catalog:
        if not plugin.installed:
            continue
        for declaration in plugin.contributions.get('skills', []):
            name = declaration.get('name')
            if not isinstance(name, str) or not name:
                continue
            meta = runtime.tools.get(name, {})
            label = plugin.name if len(plugin.contributions['skills']) == 1 else name
            rows.append(dict(id=f'plugin:{plugin.id}/{name}', name=label, source=plugin.name,
                             summary=declaration.get('description') or plugin.summary,
                             available=name in available and meta.get('target') == SKILL_TARGET
                             and meta.get('plugin_id') == plugin.id))
    return rows


def import_skill_file(home, file):
    """Import only the explicitly chosen Markdown as a declarative skill.read plugin."""
    path = Path(file)
    if path.name.lower() != 'skill.md' or not path.is_file():
        raise ValueError('请选择技能目录中的 SKILL.md。')
    with path.open('rb') as stream:
        raw = stream.read(MAX_SKILL_BODY_BYTES + 1)
    if len(raw) > MAX_SKILL_BODY_BYTES:
        raise ValueError('技能文件超过 128 KiB。')
    text = raw.decode('utf-8-sig')
    fields = _parse_frontmatter(text)
    body = FRONTMATTER.sub('', text, count=1).strip()
    if not body:
        raise ValueError('技能正文为空。')
    digest = hashlib.sha256(raw).hexdigest()[:20]
    pid, name = 'local-skill-' + digest, 'skill_' + digest
    title = str(fields.get('name') or path.parent.name)[:120]
    summary = str(fields.get('description') or title)[:500]
    market = Marketplace(home)
    existing = market.find(pid)
    if existing and existing.installed:
        return
    with tempfile.TemporaryDirectory(prefix='revon-skill-') as folder:
        root = Path(folder)
        (root / 'SKILL.md').write_text(text, encoding='utf-8')
        manifest = {'id': pid, 'name': title, 'summary': summary, 'kind': 'tool',
                    'capabilities': ['skill.read'],
                    'contributions': {'skills': [{'name': name, 'description': summary, 'file': 'SKILL.md'}]}}
        (root / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
        market.install_from_dir(root)


class DesktopSkills(QObject):
    changed = Signal()

    def __init__(self, owner, home):
        super().__init__(owner)
        self.owner = owner
        self.home = None if owner.demo else Path(home)
        self._rows, self._current, self._body, self._notice = [], '', '', ''

    def workspace(self):
        return (self.owner.workspace_path() if self.owner.workspace_path else None) or self.home

    rows = Property('QVariantList', lambda self: self._rows, notify=changed)
    activeId = Property(str, lambda self: self._current, notify=changed)
    body = Property(str, lambda self: self._body, notify=changed)
    notice = Property(str, lambda self: self._notice, notify=changed)

    @Slot()
    def refresh(self):
        self._body, self._notice = '', ''
        try:
            self._rows = skill_rows(self.home, self.workspace())
            self._current = '' if self.owner.demo else selected_skill(self.home, self.workspace())
        except (OSError, ValueError, TypeError, TimeoutError) as exc:
            self._rows, self._current, self._notice = [], '', str(redact(str(exc)))
        self.changed.emit()

    @Slot(str)
    def preview(self, key):
        self._body, self._notice = '', ''
        try:
            self._body = skill_text(self.home, self.workspace(), key)
        except (OSError, ValueError, TimeoutError) as exc:
            self._notice = str(redact(str(exc)))
        self.changed.emit()

    @Slot(str, result=bool)
    def select(self, key):
        try:
            if self.owner.demo:
                raise ValueError('预览模式无法保存技能选择。')
            if key:
                skill_text(self.home, self.workspace(), key)
            SessionStore.atomic(_selection_file(self.home, self.workspace()), key)
        except (OSError, ValueError, TimeoutError) as exc:
            self._notice = str(redact(str(exc)))
            self.changed.emit()
            return False
        self._notice, self._current = '', key
        self.changed.emit()
        return True

    @Slot(QUrl)
    def importFile(self, url):
        try:
            if self.owner.demo or not url.isLocalFile():
                raise ValueError('请在桌面版选择本地 SKILL.md。')
            import_skill_file(self.home, url.toLocalFile())
            self.refresh()
            self._notice = '技能已导入。到插件市场确认、启用并授权本工作区后即可选择。'
        except (OSError, ValueError, TimeoutError) as exc:
            self._notice = str(redact(str(exc)))
        self.changed.emit()

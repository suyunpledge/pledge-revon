"""UI-independent Coding session, used by the Qt service process."""
import json
from functools import partial
from pathlib import Path
import sys
import threading
import time
import uuid

from revon.development.models import ModelSettingsSource
from revon.development.runtime import DevelopmentRuntime
from revon.development.state import ModeState
from revon.decision_tools import code_decision, install as install_decision_tool
from revon.decisions import decision_mode
from revon.secrets import redact
from .terminal_service import coding_output
from .coding_project import ProjectContext, install_project_tool


class CodingService:
    def __init__(self, host):
        self.host = host
        self.terminal = host.terminal
        self.state = ModeState(host.home / 'gui/qt/coding')
        self.state.switch('development')
        self.runtime = None
        self.catalog = []
        self.model_choices = {}
        self.selected_model_id = ''
        self.draft, self.version = '', 0
        self.role, self.model, self.simple = 'default', '继承配置', True
        self.contexts, self.events, self.queue = [], [], []
        self.turn_usage = {}
        self.last_prompt, self.status = '', ''
        self.interrupted_request = None
        self._project_context = self._last_project = None
        self.cancel = threading.Event()
        self._initialize_lock = threading.Lock()

    def initialize(self):
        with self._initialize_lock:
            if self.runtime and self.runtime.ready:
                return
            root = self.host.home.parent / ('.revon-development' if self.host.home.name == '.revon'
                                            else self.host.home.name + '-development')
            runtime = DevelopmentRuntime(self.state, emit=self.event, runtime_home=root,
                                         model_router_factory=ModelSettingsSource(self.host.home))
            result = runtime.initialize(self.host.workspace)
            from phase_client import apply_planning_key
            runtime.bridge.agent.prepare_planning_route = partial(apply_planning_key, self.host.home)
            runtime.bridge.agent.action_executor.approver = self.host.approve
            runtime.bridge.agent.interactive_checks = True
            install_project_tool(runtime.bridge.agent, lambda: self._project_context)
            install_decision_tool(runtime.bridge.agent)
            runtime.bridge.agent.extra_system += (
                '\nIn the Coding IDE, use ide_context for the active file, selected lines or unsaved text. '
                'Project-relative file tools also work on unopened files. If a draft is unsaved this turn is read-only.')
            self.runtime = runtime
            self.set_catalog(result['models'])
        self.publish()

    def set_catalog(self, rows):
        from provider_catalog import model_choice_labels
        self.catalog = rows
        router = self.runtime.bridge.router
        pairs = {r['label']: self.runtime.catalog[r['id']] for r in rows}
        choices = model_choice_labels({pair: router.providers[pair[0]].base_url for pair in pairs.values()})
        self.model_choices = {key: choices[pair] for key, pair in pairs.items()}

    def event(self, event):
        data = event.get('data', event)
        if data.get('type') == 'model_request_usage':
            from .turn_usage import add_request
            self.turn_usage = add_request(self.turn_usage, data.get('usage'), model=data.get('model') or '',
                                          window=data.get('context_window'), executor=data.get('executor', True))
            self.publish()
            return
        kind = data.get('type')
        if kind == 'development_task_finished' and data.get('phase') in ('completed', 'failed'):
            self.host.emit('task_finished', failed=data['phase'] == 'failed')
        if kind in ('tool_started', 'tool_completed') and data.get('action_id'):
            from .conversation import preview_receipt
            receipt = preview_receipt(str(data.get('tool') or ''), {
                'ok': data.get('ok'), 'content': data.get('result'),
                'meta': {**(data.get('meta') or {}), 'execution_state': data.get('execution_state')}})
            if kind == 'tool_started':
                receipt['outcome'] = '执行中'
            self.host.emit('coding_receipt', receipt={**receipt, 'id': data['action_id']})
        if kind == 'tool_completed':
            changed = (data.get('meta') or {}).get('file_changes', ())
            paths = [c['path'] for c in changed if isinstance(c, dict) and isinstance(c.get('path'), str)]
            if paths:
                self.host.pages.refresh_documents(paths)
        output = coding_output(data)
        if output:
            self.terminal.publish(str(redact(output)), reveal=data.get('type') == 'test_started')
        self.events.append(json.dumps(redact(data), ensure_ascii=False))
        self.events = self.events[-100:]
        # Progress can arrive per token; coalesce at the service boundary.
        now = time.monotonic()
        if (data.get('type') == 'task_plan' or data.get('tool') == 'update_todos'
                or now - getattr(self, '_last_event', 0) > .12):
            self._last_event = now
            self.publish()

    @staticmethod
    def identifiers(record):
        return list(dict.fromkeys(i for a in record.actions.values()
            for i in (a.get('meta') or {}).get('change_ids', []) if isinstance(i, str)))

    def publish(self):
        rt = self.runtime
        changes = []
        for key, task in list(rt.tasks.items())[-50:] if rt else []:
            record = task['evidence']
            ids = self.identifiers(record)
            if record.changes or record.diffs:
                restored = bool(ids) and set(ids).issubset(record.reverted_change_ids)
                changes.append(dict(id=key, count=len(record.changes), restored=restored,
                    backups=record.deletion_backups,
                    canRevert=bool(ids) and not restored and not any((a.get('meta') or {}).get('change_review_incomplete') for a in record.actions.values()),
                    files=[Path(c['path']).name for c in list(record.changes.values())[:4]]))
        labels = {rt.catalog[r['id']]: r['label'] for r in self.catalog} if rt else {}
        roles = self.state.value('roles')
        inherited = roles.get(self.role) or roles.get('default') or (rt.bridge.router.primary if rt else None)
        active_model_id = self.selected_model_id or (inherited[1] if inherited else '')
        active_key = self.model if self.selected_model_id else labels.get(tuple(inherited or ()))
        active_choice = self.model_choices.get(active_key, {})
        self.host.emit('coding_state', state=dict(ready=bool(rt and rt.ready), status=self.status, turnUsage=self.turn_usage,
            project=self.host.workspace.name, locked='', busy=self.host.running, loading=False,
            queue=len(self.queue), planning=self.state.value('planning'), planningPolicy=self.state.value('planningPolicy'), model=self.model,
            role=self.role, simple=self.simple, models=['继承配置', *labels.values()],
            modelChoices=self.model_choices, activeModelId=active_model_id,
            activeModelProvider=active_choice.get('provider', ''), activeModelIcon=active_choice.get('providerIcon', ''),
            roleModels={r: labels.get(tuple(p or ()), '继承配置') for r, p in roles.items()},
            contexts=[Path(p).name for p in self.contexts], hasDocument=bool(self.host.pages.active_document),
            tasks='\n'.join(self.events[-10:])[-12000:], events='\n'.join(self.events)[-12000:],
            todos=rt.evidence.todos if rt else [], canResume=bool(self.interrupted_request),
            taskRunning=bool(rt and rt.busy and self._project_context is not None),
            agents=[{'name': a.get('agent', a.get('name', 'Agent')), 'status': a.get('status', ''), 'output': str(a.get('output', ''))[:4000]}
                    for a in list(rt.evidence.agents.values())[-32:]] if rt else [], changes=changes))

    def message(self, role, body):
        self.host.emit('coding_message', message=dict(role=role, body=str(redact(body)), stamp=time.strftime('%H:%M')))

    def command(self, row):
        action, value = row.get('action'), row.get('value', '')
        if action == 'draft':
            version = row.get('version', 0)
            if isinstance(version, int) and version >= self.version:
                self.draft, self.version = value, version
            return
        if action == 'cancel':
            self.cancel.set()
            self.host.cancel.set()
            self.queue.clear()
            if self.runtime:
                self.runtime.cancel()
            return
        if action == 'resume':
            if self.host.running or not self.interrupted_request:
                return
            request, task_id = self.interrupted_request
            self.host.work(lambda: self.run(request, resume_task=task_id))
        elif action in {'send', 'delegate', 'retry'}:
            prompt = self.last_prompt if action == 'retry' else self.draft.strip()
            if not prompt:
                return
            if len(self.queue) >= 3:
                raise ValueError('最多排队三个任务。')
            from config_model import load_user_layer
            from phase_client import planning_selection
            settings = load_user_layer(self.host.home)
            _, planner = planning_selection(settings)
            planning = self.state.take_planning(prompt)
            project = self._last_project if action == 'retry' else None
            if project is None:
                project = ProjectContext.capture(self.host.pages, self.contexts, row.get('focus'))
            from .desktop_skills import selected_skill
            request = (prompt, action == 'delegate', self.model, self.role, planning, project, planner,
                       decision_mode(settings), selected_skill(self.host.home, self.host.workspace))
            if self.host.running:
                self.queue.append(request)
            else:
                self.host.work(lambda: self.run(request))
            self.draft = ''
            self.host.emit('coding_draft', text='', version=self.version)
        elif action == 'planning':
            self.state.configure_planning(value)
        elif action == 'planningPolicy':
            self.state.configure_planning_policy(value)
        elif action == 'role' and value in self.state.ROLES:
            self.role = value
        elif action == 'model':
            selected = self.pair(value)
            self.selected_model_id = selected[1] if selected else ''
            self.model = value
        elif action == 'roleModel':
            role, _, label = value.partition('\n')
            self.state.configure_role(role, self.pair(label))
        elif action == 'density':
            self.simple = not self.simple
        elif action == 'template':
            prompts = ['检查当前项目，说明结构和需要优先修复的问题。', '实现以下功能，先阅读相关代码，再做小范围修改并验证：\n', '审查当前修改，列出真实缺陷及验证结果。']
            self.draft = prompts[int(value)]
            self.host.emit('coding_draft', text=self.draft, version=self.version)
        elif action == 'attach':
            path = self.host.pages.active_document
            if path and path not in self.contexts:
                if len(self.contexts) >= 4:
                    raise ValueError('每次最多附加四个文档。')
                self.contexts.append(path)
        elif action == 'attachPaths':
            from revon.development.editor import Document
            from revon.vscode_bridge import MAX_CONTEXT
            paths = json.loads(value)
            if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
                raise ValueError('附件须为项目内的文件。')
            pages = self.host.pages
            pins = list(dict.fromkeys([*self.contexts, *(str(pages.boundary.path(p)) for p in paths)]))
            if len(pins) > 4:
                raise ValueError('每次最多附加四个文档。')
            documents = {p: pages.documents.get(p) or Document.open(pages.boundary, p) for p in pins}
            if sum(len(doc.text.encode('utf-8')) for doc in documents.values()) > MAX_CONTEXT:
                raise ValueError('项目附件超过上下文上限，请减少附加的文档。')
            pages.documents.update(documents)
            self.contexts = pins
            pages.publish('development')
        elif action == 'removeContext':
            self.contexts.pop(int(value))
        elif action == 'setup':
            self.host.emit('model_setup')
        elif action == 'approvals':
            self.host.emit('permissions')
        elif action == 'openFile':
            self.host.pages.action('development', 'open', {'path': value})
        elif action in {'new', 'history', 'restore', 'review', 'tests', 'diff', 'revert'}:
            self.host.work(lambda: self.operation(action, value))
        self.publish()

    def pair(self, label):
        if label == '继承配置':
            return None
        row = next((r for r in self.catalog if r['label'] == label), None)
        if row is None:
            raise ValueError('所选模型已移除，请重新选择。')
        return self.runtime.catalog[row['id']]

    def run(self, request, *, resume_task=None):
        if self.host.demo:
            raise ValueError('预览模式不发送模型请求。')
        self.initialize()
        self.cancel = self.host.cancel
        while request and not self.cancel.is_set():
            prompt, delegate, label, role, planning, contexts, planner, *modes = request
            project = contexts if isinstance(contexts, ProjectContext) else ProjectContext.capture(self.host.pages, contexts)
            if project.boundary.root != self.host.workspace:
                raise ValueError('Coding 工作区已切换，请在新项目中重新发送任务。')
            project.read_only |= self.host.pages.unsaved
            read_only = project.read_only
            self.interrupted_request = None
            if not resume_task:
                self.turn_usage = {}
            starting_usage = self.turn_usage
            self.last_prompt = prompt
            self._last_project = project
            self.message('user', '继续未完成的任务' if resume_task else prompt)
            self.runtime.bridge.agent.action_executor.trusted_native = not read_only and self.host.profile != 'sandbox'
            self.status = '正在只读分析未保存的项目…' if read_only else '正在处理…'
            self.publish()
            self._project_context = project
            agent = self.runtime.bridge.agent
            agent.decision_handler = partial(code_decision, agent, mode=modes[0] if modes else 'auto', task=prompt,
                                             planner=planner, ask_user=self.host.ask_question)
            try:
                from .desktop_skills import task_skill
                skill_context = task_skill(self.host.home, self.host.workspace, modes[1]) if len(modes) > 1 else ''
                result = self.runtime.run(prompt, explicit_model=self.pair(label), role=role,
                    permission='read-only' if read_only else self.host.permission_mode, planning=planning, planning_model=planner,
                    contexts=project.attachments(), delegate=delegate, cancellation=self.cancel, resume_task=resume_task,
                    **({'skill_context': skill_context} if skill_context else {}))
            finally:
                agent.decision_handler = None
                self._project_context = None
                self.host.pages.refresh_documents()
            if self.turn_usage is starting_usage and result.get('usage'):
                from .turn_usage import add_report
                self.turn_usage = add_report(starting_usage, result['usage'])
            if result.get('can_resume'):
                self.interrupted_request = (request, self.runtime.last_task_id)
            resume_task = None
            self.message('assistant', result.get('text') or result.get('output') or json.dumps(result, ensure_ascii=False, indent=2))
            self.status = '已停止' if self.cancel.is_set() else '任务结束'
            if result.get('stopped') == 'error' and self.interrupted_request:
                self.status = '模型连接中断，可继续'
            with self.host.lock:
                request = self.queue.pop(0) if self.queue and not self.cancel.is_set() else None
        self.publish()

    def operation(self, action, value):
        self.initialize()
        rt = self.runtime
        if self.host.pages.unsaved and action in {'revert', 'restore', 'new'}:
            raise ValueError('请先保存或放弃编辑器修改。')
        if action == 'new':
            self.interrupted_request = None
            self.last_prompt, self._last_project = '', None
            from revon.session import Session
            from revon.development.evidence import TaskEvidence
            old = rt.bridge.agent.session
            fresh = Session(old.path.parent / (uuid.uuid4().hex + '.jsonl'), meta={'cwd': str(self.host.workspace)})
            with fresh:
                fresh.sync()
            old.close()
            rt.bridge.agent.session, rt.bridge.history, rt.bridge.last_result = fresh, [], None
            rt.evidence, rt.last_task_id, rt.last_snapshot, rt._resume_evidence = TaskEvidence(), '', None, None
            rt.tasks.clear()
            self.state.remember_session(fresh.path)
            self.host.emit('coding_message', message=None)
            self.events.clear()
            self.turn_usage = {}
        elif action == 'history':
            self.host.pages.show_history(rt.home / 'sessions')
        elif action == 'restore':
            result = rt.restore_history(value)
            self.turn_usage = {}
            self.interrupted_request = None
            self.last_prompt, self._last_project = '', None
            self.host.emit('coding_message', message=None)
            self.message('assistant', json.dumps(result, ensure_ascii=False, indent=2))
        elif action == 'review':
            self.message('assistant', json.dumps(rt.review(), ensure_ascii=False, indent=2))
        elif action == 'tests':
            if self.host.profile == 'sandbox':
                raise PermissionError('执行项目代码需要手动批准或完全访问权限。')
            directory = self.host.pages.boundary.path(value or 'tests')
            argv = [sys.executable, '-m', 'unittest', 'discover', '-s', str(directory), '-v']
            if self.host.approve('执行项目测试', {'command': argv, 'workspace': str(self.host.workspace)}):
                self.host.pages.output('development', rt.execute_tests(argv, trusted=True))
        elif action in {'diff', 'revert'}:
            record = rt.tasks[value]['evidence']
            ids = self.identifiers(record)
            if not ids:
                self.host.pages.output('development', list(record.changes.values()) or record.diffs)
                return
            result = rt.review_recorded_changes(ids)
            self.host.pages.output('development', result)
            if action == 'revert' and result['canRevert'] and self.host.approve('回退本次代码修改', result):
                result = rt.review_recorded_changes(ids, revert=True, permission=self.host.permission_mode)
                record.reverted_change_ids.update(ids)
                self.host.pages.output('development', result)
                self.host.pages.refresh_documents()
        self.publish()

    def close(self):
        self.cancel.set()
        if self.runtime:
            self.runtime.cancel()
            if not self.runtime.busy:
                self.runtime.close()

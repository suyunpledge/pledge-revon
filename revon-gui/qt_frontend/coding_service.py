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
from . import coding_team


class CodingService:
    def __init__(self, host, *, background=None):
        self.host = host
        self.background = background
        self.last_result = None
        self.connector_scope = ''
        self.connector_tools = []
        self.terminal = host.terminal
        self.state = host.coding.state.worker_view() if background else ModeState(host.home / 'gui/qt/coding')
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
        self._hint_id = ''
        self._hint_cancel = threading.Event()
        self.team = None
        self.shared_contract = ''

    def connector_call(self,name,args,cancel):
        return self.host.code_connectors.call(self,name,args,cancel)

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
            if self.background:
                runtime.guard_factory = self.background.single_guard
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
        executor=self.state.value('fullstack').get('executor')
        if executor:
            self.model=next((name for name,pair in pairs.items() if pair==tuple(executor)), '已失效 · '+executor[1])
            self.selected_model_id=executor[1]

    def event(self, event):
        if self.background:
            self.background.event(event)
            return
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
            if data.get('lane'):
                receipt['name'] = data['lane'] + ' · ' + str(receipt.get('name') or data.get('tool') or '')
            self.host.emit('coding_receipt', receipt={**receipt, 'id': data['action_id']})
        if kind == 'tool_completed':
            changed = (data.get('meta') or {}).get('file_changes', ())
            paths = [c['path'] for c in changed if isinstance(c, dict) and isinstance(c.get('path'), str)]
            if paths and not data.get('lane'):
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
        if self.background:
            return
        rt = self.runtime
        changes = []
        for key, task in list(rt.tasks.items())[-50:] if rt else []:
            record = task['evidence']
            ids = self.identifiers(record)
            if record.changes or record.diffs:
                restored = bool(ids) and set(ids).issubset(record.reverted_change_ids)
                paths = [Path(c['path']) for c in record.changes.values()]
                lane = task.get('lane', '')
                files = [(p.relative_to(self.host.workspace).as_posix() if lane and
                          p.is_relative_to(self.host.workspace) else p.name) for p in paths]
                stale = bool(self.team and self.team.board.id == task.get('team_id') and
                             {p.casefold() for p in files}.intersection(p.casefold() for p in self.team.stale))
                changes.append(dict(id=key, count=len(record.changes), restored=restored, lane=lane, stale=stale,
                    backups=record.deletion_backups,
                    canRevert=bool(ids) and not restored and not stale and not any((a.get('meta') or {}).get('change_review_incomplete') for a in record.actions.values()),
                    files=files[:4]))
        labels = {rt.catalog[r['id']]: r['label'] for r in self.catalog} if rt else {}
        roles = self.state.value('roles')
        inherited = roles.get(self.role) or roles.get('default') or (coding_team.default_route(rt.bridge.router) if rt else None)
        active_model_id = self.selected_model_id or (inherited[1] if inherited else '')
        active_key = self.model if self.selected_model_id else labels.get(tuple(inherited or ()))
        active_choice = self.model_choices.get(active_key, {})
        self.host.emit('coding_state', state=dict(ready=bool(rt and rt.ready), status=self.status, turnUsage=self.turn_usage,
            project=self.host.workspace.name, locked='', busy=self.host.running, loading=False,
            queue=len(self.queue), planning=self.state.value('planning'), planningPolicy=self.state.value('planningPolicy'), model=self.model,
            role=self.role, simple=self.simple, models=['继承配置', *labels.values()],
            fullstack=coding_team.stack_info(self, labels), team=self.team.state() if self.team else {},
            sharedContract=self.shared_contract,
            modelChoices=self.model_choices, activeModelId=active_model_id,
            activeModelProvider=active_choice.get('provider', ''), activeModelIcon=active_choice.get('providerIcon', ''),
            roleModels={r: labels.get(tuple(p or ()), '继承配置') for r, p in roles.items()},
            contexts=[Path(p).name for p in self.contexts], hasDocument=bool(self.host.pages.active_document),
            tasks='\n'.join(self.events[-10:])[-12000:], events='\n'.join(self.events)[-12000:],
            todos=rt.evidence.todos if rt else [], canResume=bool(self.interrupted_request),
            taskRunning=bool(self._project_context is not None and (rt and rt.busy or self.team and self.team.busy)),
            agents=[{'name': a.get('agent', a.get('name', 'Agent')), 'status': a.get('status', ''), 'output': str(a.get('output', ''))[:4000]}
                    for a in list(rt.evidence.agents.values())[-32:]] if rt else [], changes=changes))

    def message(self, role, body):
        if self.background:
            return
        self.host.emit('coding_message', message=dict(role=role, body=str(redact(body)), stamp=time.strftime('%H:%M')))

    def command(self, row):
        action, value = row.get('action'), row.get('value', '')
        if action == 'dismissSuggestion':
            if value == self._hint_id:
                self._hint_cancel.set()
                self._hint_id = ''
            return
        if action in ('send','delegate','retry','resume','cancel','new','restore','model','role','attach','attachPaths'):
            self._hint_cancel.set()
            self._hint_id = row.get('suggestion', '')
        if action == 'draft':
            version = row.get('version', 0)
            if isinstance(version, int) and version >= self.version:
                self.draft, self.version = value, version
            return
        if action == 'cancel':
            self.cancel.set()
            # A stop in the foreground IDE must not cancel a Work-owned call.
            if not self.host.active_call:
                self.host.cancel.set()
            self.queue.clear()
            if self.runtime:
                self.runtime.cancel()
            return
        if action == 'fullstack':
            if self.host.running or self.queue:
                raise ValueError('运行中的分工已锁定，任务结束后可以切换。')
            payload = json.loads(value)
            contract = payload.get('contract', self.shared_contract) if isinstance(payload,dict) else ''
            if not isinstance(contract,str) or len(contract)>3200:
                raise ValueError('共享约定最多 3,200 字符。')
            if not isinstance(payload,dict):
                raise ValueError('请选择开发模式。')
            single_label = payload.get('executor')
            if single_label is not None:
                selected = self.pair(single_label)
            coding_team.configure(self,value)
            if single_label is not None:
                self.selected_model_id = selected[1] if selected else ''
                self.model = single_label
            self.shared_contract = str(redact(contract.strip()))
            self.publish()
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
            if self.queue and self.team and self.interrupted_request:
                raise ValueError('请先继续中断的前后端任务，或停止并清空队列。')
            choice = coding_team.snapshot(self,self.shared_contract)
            if self.team and self.team.busy and action == 'retry':
                raise ValueError('双端任务仍在运行，请勿重复提交。')
            if choice.mode == 'split' and action == 'delegate':
                raise ValueError('前后端模式会直接运行两个开发师，请直接发送任务。')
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
                       decision_mode(settings), selected_skill(self.host.home, self.host.workspace), self._hint_id, choice)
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
            saved=self.state.value('fullstack')
            self.state.configure_fullstack(saved['mode'], saved.get('frontend'),saved.get('backend'),executor=selected)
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
            choice = modes[3] if len(modes)>3 else coding_team.Choice('standard')
            self.interrupted_request = None
            if not resume_task:
                previous = self.team
                self._forget_team()
                if choice.mode == 'split':
                    self.team = coding_team.CodeTeam(self,choice.assignment,project,prompt,previous)
                self.turn_usage = {}
            starting_usage = self.turn_usage
            self.last_prompt = prompt
            self._last_project = project
            self.message('user', '继续未完成的任务' if resume_task else prompt)
            self.runtime.bridge.agent.action_executor.trusted_native = not read_only and self.host.profile != 'sandbox'
            self.status = ('正在只读分析未保存的项目…' if read_only else
                           '前端与后端并行开发中…' if choice.mode == 'split' else '正在处理…')
            self.publish()
            self._project_context = project
            agent = self.runtime.bridge.agent
            agent.decision_handler = partial(code_decision, agent, mode=modes[0] if modes else 'auto', task=prompt,
                                             planner=planner, ask_user=self.host.ask_question)
            try:
                from .desktop_skills import task_skill
                from .project_extensions import code_scope
                self.host.code_connectors.open(self, read_only)
                skill_context = task_skill(self.host.home, self.host.workspace, modes[1]) if len(modes) > 1 else ''
                if choice.mode == 'split':
                    if not self.team or (resume_task and self.team.board.id != resume_task):
                        raise ValueError('协作会话已变化，无法沿用之前的执行现场。')
                    result = self.team.run(planning=planning, planner=planner, decisions=modes[0],
                                           skill=skill_context, resume=bool(resume_task))
                else:
                    with coding_team.single_role(agent, choice.mode == 'single'), code_scope(agent,self,read_only):
                        result = self.runtime.run(prompt, explicit_model=choice.model or self.pair(label), role=role,
                            permission='read-only' if read_only else self.host.permission_mode,
                            planning=planning, planning_model=planner, contexts=project.attachments(),
                            delegate=delegate, cancellation=self.cancel, resume_task=resume_task,
                            **({'skill_context': skill_context} if skill_context else {}))
            finally:
                self.host.code_connectors.release(self)
                agent.decision_handler = None
                self._project_context = None
                self.host.pages.refresh_documents()
            self.last_result = result
            if self.turn_usage is starting_usage and result.get('usage'):
                from .turn_usage import add_report
                self.turn_usage = add_report(starting_usage, result['usage'])
            if result.get('can_resume'):
                self.interrupted_request = (request, self.team.board.id if self.team else self.runtime.last_task_id)
            resume_task = None
            reply = result.get('text') or result.get('output')
            self.message('assistant', reply or json.dumps(result, ensure_ascii=False, indent=2))
            self.status = '已停止' if self.cancel.is_set() else '任务结束'
            if self.team and not result.get('ok') and not self.cancel.is_set():
                self.status = '协作结果待核对'
            if result.get('stopped') == 'error' and self.interrupted_request:
                self.status = '模型连接中断，可继续'
            with self.host.lock:
                paused = self.team and self.interrupted_request
                request = self.queue.pop(0) if self.queue and not paused and not self.cancel.is_set() else None
                if (not self.team and not request and len(modes) > 2 and modes[2] and modes[2] == self._hint_id
                        and not self.draft and result.get('ok') and isinstance(reply, str) and not self.cancel.is_set()):
                    self._suggest(modes[2], prompt, reply)
        self.publish()

    def _suggest(self, ticket, prompt, reply):
        from .prompt_suggestions import inputs, launch, output_options
        from revon.phase_models import phase_router
        task = self.runtime.tasks.get(self.runtime.last_task_id, {})
        router = task.get('router')
        if not router:
            return
        cancel = self._hint_cancel = threading.Event()
        def ask():
            data = inputs(prompt, reply)
            if not data or cancel.is_set():
                return None
            selected = phase_router(router, router.primary, None)
            selected.retries_per_provider = 0
            return selected.complete(data, **output_options(router.primary[1]), cancel_event=cancel)
        def done(text, usage):
            from .turn_usage import add_request
            from dataclasses import asdict, is_dataclass
            with self.host.lock:
                if ticket != self._hint_id or cancel.is_set():
                    return
                counts = asdict(usage) if is_dataclass(usage) else usage
                if isinstance(counts, dict):
                    self.turn_usage = add_request(self.turn_usage, counts, model=router.primary[1], executor=False)
                self.host.emit('coding_suggestion', id=ticket, text=text, usage=self.turn_usage)
        launch(cancel, ask, done)

    def operation(self, action, value):
        self.initialize()
        rt = self.runtime
        if self.host.pages.unsaved and action in {'revert', 'restore', 'new'}:
            raise ValueError('请先保存或放弃编辑器修改。')
        if action in ('new', 'restore'):
            self._forget_team()
            self.shared_contract = ''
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
            if self.team:
                self.status = self.team.recheck()
                self.message('assistant', self.status)
            else:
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
                if self.team:
                    self.status=self.team.reverted(record)
                self.host.pages.output('development', result)
                self.host.pages.refresh_documents()
        self.publish()

    def _forget_team(self):
        if self.team:
            self.team.close()
            self.team = None

    def close(self):
        self._hint_cancel.set()
        self.cancel.set()
        if self.team and not self.team.busy:
            self._forget_team()
        if self.runtime:
            self.runtime.cancel()
            if not self.runtime.busy:
                self.runtime.close()

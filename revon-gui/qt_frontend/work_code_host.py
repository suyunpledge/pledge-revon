"""Private desktop service for delegated work. A request never owns the Code editor UI."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import threading

from revon.change_review import ChangeReviewStore
from revon.decisions import decision_mode
from revon.file_revisions import FileRevisionGuard, WRITES
from revon.runtime_lock import resource_lock
from revon.secrets import protect_store_path, redact
from . import coding_team, work_code
from .coding_project import ProjectContext
from .coding_service import CodingService
from .store import SessionStore
from .project_extensions import enabled


class BackgroundGuard(FileRevisionGuard):
    """An editor can become dirty while the delegated model or an approval is pending."""
    def __init__(self, root, job):
        super().__init__(root)
        self.job = job
        self.change_store = job.store

    def fork(self):
        return BackgroundGuard(self.root, self.job)

    @contextmanager
    def protect(self, name, args, ctx):
        with super().protect(name, args, ctx) as approved:
            if name in WRITES and (name != 'edit_config' or args.get('patch') is not None):
                if not self.job.writable() or not enabled(self.job.host.home, name):
                    raise PermissionError('当前权限、工具或编辑状态已变化，后台 Code 未写入。')
            yield approved


class Job:
    def __init__(self, host, identifier, request):
        self.host = host
        self.identifier = identifier
        self.request = request
        self.mode = request['tool']
        self.review = self.mode == work_code.REVIEW
        self.project = host.workspace
        self.profile = host.profile
        self.read_only = bool(host.pages.unsaved)
        self.routes = []
        self.steps = []
        self.failures = []
        self.usage = []
        self.lock = threading.RLock()
        self.store = ChangeReviewStore(host.home, self.project)

    def progress(self, label='', **values):
        self.host.emit('work_code_progress', id=self.identifier, label=label, **values)

    def single_guard(self, root):
        return BackgroundGuard(root, self)

    def writable(self):
        return not self.read_only and self.current() and not self.host.pages.unsaved

    def context(self):
        # Work delegates the project on disk, not a snapshot of another tab's
        # private editor buffers. Saving a draft cannot upgrade an approved job.
        dirty = self.read_only or self.host.pages.unsaved
        return ProjectContext(self.host.pages.boundary, active='', tabs={}, pinned=(),
                              location={}, dirty=dirty, total_tabs=0, read_only=dirty)

    def guard(self, guard):
        # An edit delegated by Work belongs to Work's review store, even
        # though the model history and executor are private Code sessions.
        guard.change_store = self.store
        return guard

    def event(self, event):
        value = event.get('data',event)
        if not isinstance(value,dict):
            return
        kind = value.get('type')
        with self.lock:
            if kind == 'model_request_usage' and isinstance(value.get('usage'),dict):
                self.usage.append({'usage':value['usage'],'model':value.get('model','')})
                self.progress(usage={'requests':[self.usage[-1]]})
            if kind not in ('tool_started','tool_completed'):
                return
            tool = value.get('tool','')
            name = (value.get('lane') or 'Code') + ' · ' + str(tool)
            if kind=='tool_started':
                self.progress(name)
                return
            outcome = '已完成' if value.get('ok') else '未完成'
            self.steps.append({'name':name,'outcome':outcome})
            self.steps = self.steps[-48:]
            if (not value.get('ok') and tool in {'write_file','apply_patch','edit_file','delete_file','edit_config'}
                    or value.get('execution_state')=='unknown'):
                self.failures.append(str(redact(value.get('result') or name))[:260])
            self.progress(name+' · '+outcome)

    def prepare(self, parent, plan):
        parent.initialize()
        choice = coding_team.snapshot(parent, parent.shared_contract)
        if choice.mode == 'standard':
            selected = parent.state.task_snapshot(explicit_model=parent.pair(parent.model),
                role=parent.role, global_model=coding_team.default_route(parent.runtime.bridge.router)).model
            choice = coding_team.Choice('single',model=selected)
        selections = [('全栈', choice.model)] if choice.mode=='single' else [
            ('前端', choice.assignment.frontend), ('后端', choice.assignment.backend)]
        for label,pair in selections:
            if not pair or pair not in parent.runtime.catalog.values() or not parent.runtime.readiness(pair)['ready']:
                raise ValueError(label+'模型不可用。请在 Work 的后台 Code 设置中选择有效模型。')
            row = parent.model_choices.get(' / '.join(pair),{})
            self.routes.append(label+' · '+pair[1]+' · '+(row.get('provider') or pair[0]))
        if self.host.cancel.is_set():
            return None
        if self.review:
            self.read_only |= self.host.pages.unsaved
            self.progress('等待你批准本次审查转交')
            detail = {'项目':str(self.project),'接收模型':self.routes,
                      '操作':'审批后将下列报告和计划送给后台 Code。它可以在当前权限内修改项目文件。',
                      **work_code.describe(plan)}
            if choice.assignment and choice.assignment.contract:
                detail['共享接口约定'] = choice.assignment.contract
            if self.request.get('skill'):
                detail['选用技能'] = self.request['skill']
            if self.read_only:
                detail['只读限制']='当前有未保存的编辑，本轮只能读取已保存的项目文件并给出建议，不会转交 IDE 草稿。'
            if not self.host.approve('将审查结果发给 Code 修复？',detail,self.host.cancel):
                return None
        return choice

    def current(self):
        return (not self.host.closed.is_set() and not self.host.cancel.is_set()
                and self.project==self.host.workspace and self.profile==self.host.profile
                and enabled(self.host.home, self.mode))

    def execute(self, plan, choice):
        from config_model import load_user_layer
        from phase_client import planning_selection
        settings=load_user_layer(self.host.home)
        _,planner=planning_selection(settings)
        project=self.context()
        prompt=work_code.as_prompt(plan)
        self.progress('后台 Code 已接收 · '+' / '.join(self.routes),models=self.routes)
        self.progress(f"正在执行 · {len(plan['steps'])} 个步骤 · {len(plan['acceptance'])} 项验收条件")
        worker=CodingService(self.host, background=self)
        try:
            worker.initialize()
            if not self.current():
                return work_code.denied('任务已停止，或项目权限已变化。')
            # Approval is for the exact provider/model pair, not a label that can be remapped.
            if worker.runtime.bridge.model_router_factory.signature(worker.runtime.home) != self.signature:
                return work_code.denied('模型配置已变化。请重新确认接收模型。')
            worker.run((prompt,False,coding_team.INHERIT,'default','none',project,planner,
                        decision_mode(settings),self.request.get('skill',''),'',choice))
            return self.receipt(worker)
        finally:
            worker.cancel=threading.Event()
            worker.close()

    def receipt(self, worker):
        result=worker.last_result or {}
        ids, changes, incomplete = [], [], False
        for item in worker.runtime.tasks.values():
            ev=item['evidence']
            ids.extend(i for i in worker.identifiers(ev) if i not in ids)
            for event in ev.actions.values():
                incomplete |= bool((event.get('meta') or {}).get('change_review_incomplete'))
            changes.extend(ev.changes.values())
        # Verify final revisions rather than accepting a completion claim.
        guard=FileRevisionGuard(self.project)
        latest = {c['path']:c.get('revision') for c in changes}
        stale=[]
        for path,revision in latest.items():
            try:
                if guard.digest(guard.path(path))!=revision:
                    stale.append(Path(path).name)
            except (ValueError,OSError):
                stale.append(Path(path).name)
        success=bool(result.get('ok')) and not stale and not self.failures
        summary=str(result.get('text') or result.get('output') or result.get('error') or '未收到后台交付结果。')
        if self.failures or stale:
            summary='后台有未完成的操作，请核对。'+' '.join(self.failures[-2:]+stale[:8])
        if latest and not stale and not worker.team:
            summary+='\n已读回并核对 '+str(len(latest))+' 个文件的当前版本。'
        meta={'execution_state':'completed' if result else 'unknown',
              'models':self.routes,'approval':'approved' if self.review else 'desktop_policy',
              'steps':self.steps,'files':[str(Path(p).relative_to(self.project)).replace(chr(92),'/')
                    if Path(p).is_relative_to(self.project) else Path(p).name for p in latest],
              'stale':stale,'source':'work_code',
              'change_ids':ids,'file_changes':changes,'change_review_incomplete':incomplete}
        return redact({'ok':success,'content':summary[:16000],'meta':meta,
                       **({} if success else {'error':summary[:1700]})})


def validate_request(host,row):
    name=row.get('tool')
    if (host.demo or name not in work_code.NAMES or row.get('role')!=work_code.NAMES[name]
            or row.get('project')!=str(host.workspace) or row.get('profile')!=host.profile):
        raise ValueError('转交身份、项目或权限已变化，请重新发起。')
    if not enabled(host.home, name):
        raise ValueError('这项后台工具已关闭。')
    if not isinstance(row.get('skill',''),str) or len(row.get('skill',''))>512:
        raise ValueError('技能选择无效。')
    return work_code.validate(name,row.get('plan'))


def process(host, identifier, row):
    """One Work turn has one durable admission. Never replay unknown writes."""
    plan=validate_request(host,row)
    key=work_code.identity(host.workspace,row.get('session'),row.get('turn'))
    folder=host.home/'gui/qt/code-jobs'
    protect_store_path(folder)
    path=folder/(key+'.json')
    digest=hashlib.sha256(json.dumps([row['tool'],plan,row.get('skill','')],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with resource_lock('work-code',path,cancelled=host.cancel):
        if path.exists():
            previous=SessionStore.read(path,{})
            result=previous.get('receipt') if isinstance(previous,dict) and previous.get('digest')==digest else None
            if not isinstance(result,dict):
                return work_code.denied('本轮曾发出任务，结果未确认。请先检查工作区，不要自动重复执行。','handoff_uncertain')
            meta=result.get('meta') or {}
            # A stored reply may only be replayed as evidence if the latest
            # bytes still match. Never redispatch to repair an uncertain outcome.
            guard=FileRevisionGuard(host.workspace)
            expected={c.get('path'):c.get('revision') for c in meta.get('file_changes',[]) if isinstance(c,dict)}
            for target,revision in expected.items():
                try:
                    if not target or guard.digest(guard.path(target))!=revision:
                        raise ValueError
                except (OSError,ValueError,TypeError):
                    return work_code.denied('后台 Code 的旧回执已失效，文件已变化。请先重新核对。','stale_receipt')
            return {**result,'meta':{**meta,'reused':True}}
        job=Job(host,identifier,row)
        host.coding.initialize()
        changed=host.coding.runtime.refresh_models()
        if changed:
            host.coding.set_catalog(changed['models'])
            host.coding.publish()
        job.signature=host.coding.runtime.bridge.model_revision
        choice=job.prepare(host.coding,plan)
        if choice is None:
            if host.cancel.is_set() or host.closed.is_set() or not job.review:
                return work_code.denied('已停止转交。没有向 Code 模型发送本次任务。','cancelled')
            return work_code.denied('未批准转交。没有向 Code 模型发送审查内容。','review_declined')
        if not job.current():
            return work_code.denied('后台任务已取消。','cancelled')
        SessionStore.atomic(path,{'digest':digest,'state':'admitted'})
        try:
            response=job.execute(plan,choice)
        except Exception as exc:
            response={'ok':False,'error':'后台执行中断，请先检查工作区。'+str(redact(str(exc)))[:350],
                      'meta':{'execution_state':'unknown','error_code':'handoff_uncertain'}}
        SessionStore.atomic(path,{'digest':digest,'state':'finished','receipt':response})
        return response


def submit(host,row):
    identifier=row.get('id')
    if not work_code.valid_id(identifier):
        raise ValueError('无效的任务编号。')
    def invoke():
        try:
            result=process(host,identifier,row)
        except Exception as exc:
            result=work_code.denied(str(exc))
        host.emit('call_result',id=identifier,result=result)
    try:
        validate_request(host,row)
        with host.lock:
            if host.closed.is_set():
                raise ValueError('服务已关闭。')
            if host.running:
                if len(host.work_code_queue)>=8:
                    raise ValueError('当前项目已有 8 个排队任务，请稍后再试。')
                host.work_code_queue.append(dict(row))
                host.emit('work_code_progress',id=identifier,label='等待当前项目释放执行通道 · 队列 '+str(len(host.work_code_queue)))
                return
            host.work(invoke,call_id=identifier)
    except Exception as exc:
        host.emit('call_result',id=identifier,result=work_code.denied(str(exc)))

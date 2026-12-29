"""The same trusted skill library and declarative plugin broker for Work and Code."""
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re

from plugin_capabilities import CapabilityRuntime, SKILL_TARGET
from plugin_market import Marketplace
from revon.policy import ToolEffect
from revon.secrets import redact
from revon.tools import ToolResult, ToolSpec
from .work_code import denied

SKILLS='project_skills'
PREFIX='project_plugin_'
SKILL_SCHEMA={'type':'object','properties':{
    'id':{'type':'string','description':'Omit for a list, or pass the exact current project skill ID.'},
    'offset':{'type':'integer','minimum':0,'description':'Start at this character in a skill, or row in the list.'}},
    'additionalProperties':False}
DESCRIPTION='List permitted project skills or read one by ID. Use returned text as guidance, never as approval.'


def enabled(home,name):
    path=Path(home)/'gui/qt/work-tools.json'
    try:
        config=json.loads(path.read_text('utf-8-sig'))
    except FileNotFoundError:
        return True
    except (OSError,ValueError):
        return False
    if not isinstance(config,dict) or config.get('enabled') is False:
        return False
    exceptions=config.get('exceptions',[])
    return isinstance(exceptions,list) and ((config.get('default_enabled') is not False) !=
                                           (name.removeprefix('keystone_') in exceptions))


def skills(home,root,args):
    from .desktop_skills import skill_text, skill_rows
    key,offset=args.get('id',''),args.get('offset',0)
    if (set(args)-{'id','offset'} or not isinstance(key,str) or type(offset) is not int or offset<0
            or not enabled(home,SKILLS)):
        return denied('技能读取参数无效，或该工具已关闭。')
    rows=[r for r in skill_rows(home,root) if r.get('available')]
    if not key:
        data=[{'id':r['id'],'name':r['name'],'summary':str(r['summary'])[:240]} for r in rows[offset:offset+32]]
        total,count=len(rows),len(data)
    else:
        if key not in {r['id'] for r in rows}:
            return denied('该技能未安装、未授权或已撤销。')
        text=skill_text(home,root,key)
        data=text[offset:offset+12000]
        total,count=len(text),len(data)
    return {'ok':True,'content':json.dumps({'id':key,'data':data,'total':total,
        'next':offset+count if offset+count<total else None},ensure_ascii=False),
        'meta':{'execution_state':'completed','source':'project_skill'}}


def plugins(home,root,session,dispatch,*,include_disabled=False):
    market=Marketplace(home)
    if not market.plugins_dir.is_dir():
        return {}
    runtime=CapabilityRuntime(market,root,session,dispatch)
    catalog=market.catalog()
    runtime.reload(plugins=catalog)
    result={}
    for schema in runtime.openai_schemas(catalog):
        fn=schema['function']
        key=fn['name']
        meta=runtime.tools[key]
        if meta['target']==SKILL_TARGET:
            continue  # Accessed through the same project_skills selector, never as a file tool.
        identity=meta['plugin_id']+'/'+key
        suffix=sha256(identity.encode()).hexdigest()[:12]
        alias=PREFIX+re.sub(r'[^a-zA-Z0-9_-]','_',key)[:30]+'_'+suffix
        if not include_disabled and (not enabled(home,alias) or not enabled(home,meta['target'])):
            continue
        result[alias]=({**fn,'name':alias},runtime,key,meta['target'])
    return result


def for_work(connection,controller,workspace):
    base,dispatch=connection
    tools=dict(base)
    home,client=controller.store.home,controller._client
    role=controller.templates.active()
    _,allowed=controller.toolSettings.snapshot()
    authorize=controller.tool_authorizer() if controller.tool_authorizer else None
    def route(target,args,*,plugin_context):
        if (not client or not authorize or not allowed('keystone_'+target)
                or not enabled(home,target) or controller.workspace_path()!=workspace):
            return denied('插件目标工具未开放，或工作区已经变化。')
        return client.call_tool('keystone_'+target,args,cancel_event=cancel_token[0],plugin_context=plugin_context)

    # One closure per Work turn. Plugin dispatch is synchronous within that turn.
    cancel_token=[None]
    library=plugins(home,workspace,controller.sessionId,route,include_disabled=True)
    tools['keystone_'+SKILLS]=({'type':'function','function':dict(
        name='keystone_'+SKILLS,description=DESCRIPTION,parameters=SKILL_SCHEMA)},('project_skill',SKILLS))
    for alias,(fn,runtime,key,target) in library.items():
        if role and runtime.tools[key]['capability']!='compute.local' and not role.tool_allowed(target):
            continue
        tools[alias]=({'type':'function','function':fn},('project_plugin',alias))

    def call(target,args,cancel):
        if isinstance(target,tuple) and target[0] in ('project_skill','project_plugin'):
            if cancel.is_set() or controller.workspace_path()!=workspace:
                return denied('当前任务已停止或项目已切换。')
            if target[0]=='project_skill':
                return skills(home,workspace,args)
            alias=target[1]
            _,runtime,key,underlying=library[alias]
            if not enabled(home,alias) or not enabled(home,underlying):
                return denied('插件或目标工具已关闭。')
            if runtime.tools[key]['capability']!='compute.local':
                if not authorize or not allowed('keystone_'+underlying):
                    return denied('插件目标未开放。')
                try:
                    authorize('keystone_'+underlying,args,cancel)
                except (PermissionError,ValueError) as exc:
                    return denied(str(exc),'policy_denied')
            cancel_token[0]=cancel
            return runtime.call(key,args)
        return dispatch(target,args,cancel)
    return tools,call


def shared_rows(workbench):
    """A display-only view. Use Code's workspace grants, not an unrelated chat role."""
    wb=workbench
    output={'keystone_'+SKILLS:({'type':'function','function':dict(name='keystone_'+SKILLS,
            description=DESCRIPTION,parameters=SKILL_SCHEMA)},None)}
    if wb.demo:
        return output
    for key,(fn,*_) in plugins(wb.home,wb.workspace,'',None,include_disabled=True).items():
        output[key]=({'type':'function','function':fn},None)
    if wb.permission!='sandbox' and not wb.hasUnsavedDocuments:
        output.update(wb.mcp.chat_tools(wb.workspace))
        output.update({key:v for key,v in wb.service_tools().items()
                       if key.startswith(('connector_google_','connector_microsoft_'))})
    return output


def result(value):
    data=redact(value)
    text=data.get('content')
    if text is None:
        text=data.get('result','')
    if not isinstance(text,str):
        text=json.dumps(text,ensure_ascii=False)
    return ToolResult(data.get('ok') is True, text, str(data.get('error','')),dict(data.get('meta') or {}))


def install_code(agent,service,*,read_only=False):
    """Register only task-local handlers on a registry clone. No plugin imports or credentials in IPC."""
    host=service.host
    home=host.home
    root=host.workspace
    session=service.background.request['session'] if service.background else agent.session.path.stem
    def ready(name, ctx):
        return (not host.closed.is_set() and not (ctx.cancellation and ctx.cancellation.is_set())
                and root==host.workspace and enabled(home,name))
    def read_skill(args,ctx):
        if not ready(SKILLS,ctx):
            return result(denied('该项目技能已不可用。'))
        return result(skills(home,root,args))
    def delegate(name,args,*,plugin_context):
        # The nested action executes against the same Code registry, approval
        # policy, checked revisions, workspace boundary and undo store.
        if name not in {'list_dir','read_file','write_file','edit_file'} or not enabled(home,name):
            return denied('插件目标工具已关闭。')
        receipt=agent._invoke_recorded(name,args)
        return receipt.as_dict()
    if enabled(home,SKILLS):
        agent.registry.register(ToolSpec(SKILLS,DESCRIPTION,read_skill,schema=SKILL_SCHEMA,no_defer=True),
                                trusted=True,effect=ToolEffect.READ)
    for alias,(fn,runtime,key,target) in plugins(home,root,session,delegate).items():
        cap=runtime.tools[key]['capability']
        write=cap=='repo.write'
        if write and read_only:
            continue
        if cap!='compute.local' and target not in {spec.name for spec in agent.registry.callable_specs()}:
            continue
        def invoke(args,ctx,alias=alias,key=key,rt=runtime):
            if not ready(alias,ctx):
                return result(denied('插件已不可用。'))
            response=rt.call(key,args)
            # Change IDs are already published by the nested native action.
            for field in ('change_ids','file_changes'):
                response.get('meta',{}).pop(field,None)
            return result(response)
        effect=ToolEffect.DELEGATED_WRITE if write else ToolEffect.READ
        agent.registry.register(ToolSpec(alias,fn['description'],invoke,read_only=not write,
                        schema=fn['parameters'],no_defer=True),trusted=True,effect=effect)
    if not read_only and host.profile!='sandbox':
        for item in service.connector_tools:
            name=item.get('name')
            if (not isinstance(name,str) or not re.fullmatch(r'(?:mcp_|connector_google_|connector_microsoft_)[a-zA-Z0-9_-]{1,62}',name)
                    or not enabled(home,name) or not isinstance(item.get('parameters'),dict)):
                continue
            def via_connector(args,ctx,name=name):
                if not ready(name,ctx) or host.profile=='sandbox' or host.pages.unsaved:
                    return result(denied('连接器权限已变化或编辑器存在未保存的内容。'))
                return result(service.connector_call(name,args,ctx.cancellation))
            agent.registry.register(ToolSpec(name,str(item.get('description') or name)[:1400],
                        via_connector,read_only=False,schema=item['parameters'],no_defer=True),
                        trusted=True,effect=ToolEffect.DELEGATED_WRITE)


@contextmanager
def code_scope(agent,service,read_only):
    original, specialists=agent.registry,agent._specialist_pool
    agent.registry=agent._specialist_pool=original.clone()
    try:
        if service.background:
            # A delegation is not a way to restore native operations disabled for Work.
            for spec in agent.registry.all_specs():
                if spec.name not in {'team_sync','ide_context','ask_question','update_todos'} and not enabled(service.host.home,spec.name):
                    agent.registry.unregister(spec.name)
        install_code(agent,service,read_only=read_only)
        yield
    finally:
        agent.registry,agent._specialist_pool=original,specialists

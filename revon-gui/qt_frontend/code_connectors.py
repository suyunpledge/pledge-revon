"""Project-scoped MCP bridge. Only schemas and call data cross the desktop's private stdio."""
from copy import deepcopy
import json
import re
import threading
import time
from uuid import uuid4

from revon.secrets import redact
from .project_extensions import enabled
from .work_code import denied, valid_id


def _schema(fn):
    if (not isinstance(fn,dict) or not isinstance(fn.get('name'),str)
            or not re.fullmatch(r'(?:mcp_|connector_google_|connector_microsoft_)[a-zA-Z0-9_-]+',fn['name'])
            or len(fn['name'])>64 or not isinstance(fn.get('parameters'),dict)):
        return None
    result = dict(name=fn['name'],description=str(fn.get('description') or '')[:1400],
                  parameters=fn['parameters'])
    return redact(result) if len(json.dumps(result).encode())<=32768 else None


class ConnectorClient:
    """Owned by the service host. Never block its input loop waiting for the UI."""
    def __init__(self, host):
        self.host=host
        self.connected=False
        self._waiters={}
        self._lock=threading.Lock()

    def receive(self,row):
        if row.get('command')=='code_connector_ready':
            self.connected=True
            return
        with self._lock:
            waiter=self._waiters.get(row.get('id'))
            if waiter and not waiter['ready'].is_set():
                waiter['value']=row.get('value')
                waiter['ready'].set()

    def _request(self,method,scope,cancel,**data):
        if not self.connected or self.host.closed.is_set() or cancel.is_set():
            return None
        ident=uuid4().hex
        waiter={'ready':threading.Event()}
        with self._lock:
            self._waiters[ident]=waiter
        try:
            self.host.emit('code_connector',method=method,scope=scope,id=ident,project=str(self.host.workspace),
                           profile=self.host.profile,**data)
            deadline=time.monotonic()+(10 if method=='list' else 180)
            while not waiter['ready'].wait(.08):
                if self.host.closed.is_set() or cancel.is_set() or time.monotonic()>=deadline:
                    self.host.emit('code_connector',method='cancel',scope=scope,id=ident)
                    return None
            return waiter.get('value')
        finally:
            with self._lock:
                self._waiters.pop(ident,None)

    def open(self,service,read_only):
        service.connector_scope=''
        service.connector_tools=[]
        if self.host.profile=='sandbox' or read_only or self.host.closed.is_set():
            return
        service.connector_scope=uuid4().hex
        items=self._request('list',service.connector_scope,service.cancel)
        if isinstance(items,list):
            service.connector_tools=[row for f in items[:64] if (row:=_schema(f))]
        for schema in self.host.pages.connectors.schemas():
            row=_schema(schema.get('function'))
            if row and enabled(self.host.home,row['name']):
                service.connector_tools.append(row)

    def call(self,service,name,args,cancel):
        if (not service.connector_scope or not any(fn['name']==name for fn in service.connector_tools)
                or cancel.is_set() or self.host.profile=='sandbox' or self.host.pages.unsaved
                or not enabled(self.host.home,name)):
            return denied('此连接器未开放。','policy_denied')
        if name.startswith('connector_'):
            return self.host.pages.connectors.invoke(name,args,self.host.policy(),
                    approve=self.host.approve,cancel_event=cancel,agent=True)
        if len(json.dumps(args,allow_nan=False).encode())>65536:
            return denied('MCP 参数过长。')
        data=self._request('call',service.connector_scope,cancel,name=name,arguments=args)
        if not isinstance(data,dict) or type(data.get('ok')) is not bool:
            return {'ok':False,'error':'MCP 未返回有效回执，请先核对，不能重复执行。',
                    'meta':{'execution_state':'unknown'}}
        return data

    def release(self,service):
        if service.connector_scope and self.connected:
            self.host.emit('code_connector',method='release',scope=service.connector_scope)
        service.connector_scope=''
        service.connector_tools=[]


class DesktopConnectorBridge:
    """Credentials, OAuth handles and local server descriptors remain in the Qt process."""
    def __init__(self,workbench):
        self.wb=workbench
        self.scopes={}
        self.pending={}

    def clear(self):
        for _,cancel in tuple(self.pending.values()):
            cancel.set()
        self.pending.clear()
        self.scopes.clear()

    def receive(self,row):
        wb=self.wb
        scope,identifier=row.get('scope'),row.get('id')
        op=row.get('method')
        if not valid_id(scope):
            return
        if op=='release':
            self.scopes.pop(scope,None)
            for active,event in tuple(self.pending.values()):
                if active==scope:
                    event.set()
            return
        if not valid_id(identifier):
            return
        if op=='cancel':
            pair=self.pending.get(identifier)
            if pair and pair[0]==scope:
                pair[1].set()
            return
        def reply(value):
            wb._serviceCommand.emit({'command':'code_connector_result','id':identifier,'value':redact(value)})
        if (wb._closing or wb.permission=='sandbox' or row.get('profile')!=wb.permission
                or row.get('project')!=wb.workspace or wb.hasUnsavedDocuments):
            reply(denied('连接器不可用。','policy_denied'))
            return
        if op=='list':
            if len(self.scopes)>=16 or scope in self.scopes:
                reply([])
                return
            tools=wb.mcp.chat_tools(wb.workspace)
            bound={}
            declarations=[]
            for name,(schema,target) in tools.items():
                fn=_schema(schema.get('function'))
                if not fn or not name.startswith('mcp_') or not enabled(wb.home,name):
                    continue
                bound[name]=deepcopy(target)
                declarations.append(fn)
            self.scopes[scope]=(wb.workspace,wb.permission,bound)
            reply(declarations)
            return
        binding=self.scopes.get(scope)
        name=row.get('name')
        if (op!='call' or not binding or binding[:2]!=(wb.workspace,wb.permission)
                or name not in binding[2] or identifier in self.pending or not enabled(wb.home,name)):
            reply(denied('连接器会话已过期。'))
            return
        cancel=threading.Event()
        self.pending[identifier]=(scope,cancel)
        def run():
            try:
                # call_chat_tool validates live membership, connector configuration, tool and revocation again.
                value=wb.mcp.call_chat_tool(binding[2][name],row.get('arguments'),cancel)
            except Exception as exc:
                value={'ok':False,'error':str(redact(str(exc)))[:400],'meta':{'execution_state':'unknown'}}
            finally:
                self.pending.pop(identifier,None)
            if not wb._closing:
                reply(value)
        threading.Thread(target=run,daemon=True,name='revon-code-mcp').start()
